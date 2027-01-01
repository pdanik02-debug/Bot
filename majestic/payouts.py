"""Standalone payments and capture-rate plans, shared by both clients."""
from decimal import Decimal, localcontext
from hashlib import sha256
import json
from pathlib import Path
import re
import time

from .finance_admin import FinanceAdministration
from .capt_results import TXT_HEADER, capt_payment, reason_text, whole


def fingerprint(value):
    return sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def decimal_input(value, maximum):
    raw = str(value).strip().replace(" ","").replace("\u00a0","").replace(",",".")
    if not re.fullmatch(r"[0-9]{1,15}(?:\.[0-9]{1,6})?",raw) or Decimal(raw)>maximum:
        raise ValueError(f"Введите число от 0 до {maximum} (до 6 знаков после запятой).")
    return Decimal(raw)


class Payouts:
    def migrate_payouts(self):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("PRAGMA user_version").fetchone()[0]==19:
                return
            path=Path(self.path)
            if db.execute("SELECT 1 FROM events UNION ALL SELECT 1 FROM settings LIMIT 1").fetchone():
                self.backup(path.with_name(f"{path.name}.pre-rc6-{time.time_ns()}.sqlite3"))
            if "individual" not in {row[1] for row in db.execute("PRAGMA table_info(capt_results)")}:
                db.execute("ALTER TABLE capt_results ADD COLUMN individual INTEGER NOT NULL DEFAULT 0")
                db.execute("""UPDATE capt_results SET individual=1 WHERE EXISTS(SELECT 1 FROM capt_changes a
                              WHERE a.event=capt_results.event AND a.action='Ставка капта изменена')""")
            db.execute("""CREATE TABLE IF NOT EXISTS manual_payouts(
                id INTEGER PRIMARY KEY,guild INTEGER NOT NULL,actor INTEGER NOT NULL,stamp INTEGER NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('draft','approved','exported','paid','cancelled')),
                operation TEXT NOT NULL, parameters TEXT NOT NULL, digest TEXT NOT NULL, snapshot TEXT NOT NULL,
                UNIQUE(guild,actor,operation))""")
            db.execute("""CREATE INDEX IF NOT EXISTS manual_payout_history ON manual_payouts(guild,id DESC)""")
            db.execute("PRAGMA user_version=19")

    def finance_history(self, guild, page=0, *, due=False):
        if type(due) is not bool:
            raise ValueError("Проверьте фильтр ведомостей.")
        if type(page) is not int or not 0 <= page <= 10000:
            raise ValueError("Некорректная страница истории выплат.")
        from .finance_admin import LEDGER
        scope = """ AND EXISTS(SELECT 1 FROM (""" + LEDGER + """) pending
            WHERE pending.source=h.source AND pending.number=h.number
            AND pending.state IN ('approved','exported'))""" if due else ""
        with self.db() as db:
            rows = db.execute("""SELECT * FROM (
                SELECT 'bonus' source, e.id number, e.title title, b.stamp stamp, b.actor actor,
                       'TXT' state, b.revision revision, json_extract(b.data,'$.total') amount
                  FROM bonus_exports b JOIN events e ON e.id=b.event WHERE e.guild=:guild
                UNION ALL
                SELECT 'contract',e.id,e.title,c.stamp,c.actor,'TXT',0,NULL
                  FROM contract_payouts c JOIN events e ON e.id=c.event WHERE e.guild=:guild
                UNION ALL
                SELECT 'event',id,json_extract(snapshot,'$.title'),stamp,actor,state,0,json_extract(snapshot,'$.total') FROM rc4_settlements WHERE guild=:guild
                UNION ALL
                SELECT 'capt',id,day,stamp,actor,state,0,json_extract(snapshot,'$.total') FROM capt_sheets WHERE guild=:guild
                UNION ALL
                SELECT 'calculator',id,COALESCE(json_extract(parameters,'$.comment'),'Расчёт'),
                       stamp,actor,state,0,json_extract(snapshot,'$.total') FROM manual_payouts WHERE guild=:guild
                ) h WHERE NOT EXISTS(SELECT 1 FROM rc4_test_finance_archive x
                    WHERE x.guild=:guild AND x.source=h.source AND x.number=h.number)
                AND NOT EXISTS(SELECT 1 FROM rc7_finance_hidden x WHERE x.guild=:guild
                    AND x.source=h.source AND x.number=h.number)
                """ + scope + """
                ORDER BY stamp DESC, source, number DESC, revision DESC LIMIT 13 OFFSET :offset""",
                {"guild":guild,"offset":page*12}).fetchall()
        return [dict(row) for row in rows]

    def legacy_finance_file(self,guild,source,number,revision):
        with self.db() as db:
            if self._finance_hidden(db,guild,source,number):
                raise ValueError("Файл недоступен.")
            if source=="bonus":
                row=db.execute("""SELECT json_extract(b.data,'$.text') FROM bonus_exports b JOIN events e ON e.id=b.event
                                  WHERE e.guild=? AND b.event=? AND b.revision=?""",(guild,number,revision)).fetchone()
            elif source=="contract":
                row=db.execute("""SELECT c.file_text FROM contract_payouts c JOIN events e ON e.id=c.event
                                  WHERE e.guild=? AND c.event=?""",(guild,number)).fetchone()
            else:
                raise ValueError("Неизвестный источник выплаты.")
        if not row or row[0] is None:
            raise ValueError("Сохранённый TXT недоступен.")
        return row[0]

    @staticmethod
    def _pay_players(db,guild):
        return db.execute("""SELECT p.member,p.nickname,COALESCE(o.static_id,p.static_id) static_id,p.avatar,p.server_nickname FROM discord_profiles p
            LEFT JOIN profile_overrides o USING(guild,member)
            JOIN directory_members d USING(guild,member) JOIN settings s ON s.guild=p.guild
            WHERE p.guild=? AND d.family=1
              AND NOT EXISTS(SELECT 1 FROM recruitment_departed x WHERE x.guild=p.guild AND x.member=p.member)
              AND EXISTS(SELECT 1 FROM json_each(s.data,'$.family_roles') a
                 JOIN json_each(p.roles) b ON CAST(b.key AS INTEGER)=a.value WHERE a.value<>p.guild)
            ORDER BY p.nickname COLLATE NOCASE,p.member""",(guild,)).fetchall()

    def _pay_preview(self,db,guild,amount,percent,comment,members):
        amount,percent=decimal_input(amount,10**15),decimal_input(percent,100)
        reason_text(comment)
        if any(c in comment for c in ";\r\n\0"):
            raise ValueError("Причина должна быть одной строкой без точки с запятой.")
        if not members or any(type(x) is not int for x in members):
            raise ValueError("Выберите получателей из состава семьи.")
        intended=set(members)
        rows=[dict(p) for p in self._pay_players(db,guild) if p["member"] in intended]
        if len(rows)!=len(intended):
            raise ValueError("Состав изменился. Проверьте получателей.")
        with localcontext() as context:
            context.prec=48
            fund=amount*percent/100
            total=int(fund)
            each,extra=divmod(total,len(rows))
        identities=set()
        problems=[]
        from .discord_profiles import parse_nickname
        for row in rows:
            identity=row["static_id"]
            live=parse_nickname(row["server_nickname"])[1]
            if live and identity and live.lstrip("0")!=identity.lstrip("0"):
                problems.append(f"{row['nickname']}: конфликт Static ID с Discord-ником.")
            if not identity.isascii() or not identity.isdecimal() or not identity.lstrip("0"):
                problems.append(f"{row['nickname']}: отсутствует Static ID.")
            elif identity.lstrip("0") in identities:
                problems.append(f"Static ID {identity} принадлежит нескольким получателям.")
            identities.add(identity.lstrip("0"))
        if each<=0:
            problems.append("Сумма на получателя должна быть больше нуля.")
        data=dict(amount=str(amount),percent=str(percent),comment=comment,fund=str(fund),each=each,total=total,
                  fund_remainder=str(fund-total),remainder=str(amount-total),
                  recipients=rows,problems=problems)
        data["digest"]=fingerprint([guild,str(amount),str(percent),comment,
                                    [(p["member"],p["static_id"]) for p in sorted(rows,key=lambda p:p["member"])]])
        data["text"]="" if problems else TXT_HEADER+"".join(f"{p['static_id']};{each+(index<extra)};{comment}\r\n" for index,p in enumerate(rows))
        return data

    def payout_preview(self,guild,amount,percent,comment,members):
        with self.db() as db:
            return self._pay_preview(db,guild,amount,percent,comment,members)

    @staticmethod
    def _manual_saved(db,guild,number):
        row=db.execute("SELECT * FROM manual_payouts WHERE guild=? AND id=?",(guild,number)).fetchone()
        if not row or FinanceAdministration._finance_hidden(db,guild,"calculator",number):
            raise ValueError("Операция недоступна на этом сервере.")
        return dict(row)|{"snapshot":json.loads(row["snapshot"])}

    def payout_record(self,guild,number):
        with self.db() as db:
            return self._manual_saved(db,guild,number)

    def payout_history(self,guild,offset=0):
        with self.db() as db:
            return db.execute("""SELECT id,actor,stamp,state,json_extract(snapshot,'$.comment') comment,
                             json_extract(snapshot,'$.total') total FROM manual_payouts
                             WHERE guild=? AND NOT EXISTS(SELECT 1 FROM rc7_finance_hidden h
                               WHERE h.guild=manual_payouts.guild AND h.source='calculator' AND h.number=manual_payouts.id)
                             ORDER BY id DESC LIMIT 26 OFFSET ?""",(guild,max(0,offset))).fetchall()

    def payout_action(self,guild,actor,action,*,number=None,operation=None,digest=None,reason="",parameters=None):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if action in ("draft","quick_export"):
                if not isinstance(operation,str) or not re.fullmatch("[0-9a-f]{32}",operation):
                    raise ValueError("Обновите форму выплаты.")
                previous=db.execute("SELECT id,digest FROM manual_payouts WHERE guild=? AND actor=? AND operation=?",
                                    (guild,actor,operation)).fetchone()
                if previous:
                    if previous["digest"]!=digest:
                        raise ValueError("Этот запрос уже использован для другого расчёта.")
                    return self._manual_saved(db,guild,previous["id"])
                preview=self._pay_preview(db,guild,**parameters)
                if preview["digest"]!=digest or preview["problems"]:
                    raise ValueError("Получатели или расчёт изменились. Повторите предпросмотр.")
                number=db.execute("""INSERT INTO manual_payouts(guild,actor,stamp,state,operation,parameters,digest,snapshot)
                    VALUES(?,?,?,'draft',?,?,?,?)""",(guild,actor,int(time.time()),operation,json.dumps(parameters),
                    digest,json.dumps(preview,ensure_ascii=False))).lastrowid
                if action=="quick_export":
                    db.execute("UPDATE manual_payouts SET state='exported' WHERE id=?",(number,))
                self._log(db,guild,None,actor,"Сформирован TXT самостоятельной выплаты" if action=="quick_export"
                          else f"Самостоятельная выплата №{number}: черновик")
                return self._manual_saved(db,guild,number)
            saved=self._manual_saved(db,guild,number)
            state=saved["state"]
            if action=="approve" and state=="draft":
                current=self._pay_preview(db,guild,**json.loads(saved["parameters"]))
                if current["problems"] or current["digest"]!=saved["digest"]:
                    raise ValueError("Данные изменились. Создайте новый черновик.")
                target="approved"
            elif action=="export" and state in ("approved","exported","paid"):
                if state!="approved":
                    return saved|{"repeated":True}
                target="exported"
            elif action=="pay" and state=="exported":
                reason=reason_text(reason or "Подтверждён фактический перевод")
                target="paid"
            elif action=="cancel" and state in ("draft","approved","exported"):
                reason=reason_text(reason or "Отмена подтверждена")
                target="cancelled"
            else:
                raise ValueError("Действие недоступно в текущем состоянии выплаты.")
            db.execute("UPDATE manual_payouts SET state=? WHERE id=?",(target,number))
            self._log(db,guild,None,actor,f"Самостоятельная выплата №{number}: {state} → {target} · {reason}")
            return self._manual_saved(db,guild,number)|{"repeated":False}

    def _rate_plan(self,db,guild,rate,overrides,damage_rate=None):
        rate=whole(rate,10**9,"Укажите целую ставку от 0 до 1 000 000 000.")
        old=self._capt_rate(db,guild)
        old_damage=self._damage_rate(db,guild)
        damage_rate=old_damage if damage_rate is None else whole(damage_rate,1_000_000_000,"Некорректная ставка за урон.")
        events=[]
        excluded=[]
        for row in db.execute("""SELECT e.*,r.rate,r.individual,r.outcome,r.approved,r.revision FROM capt_results r
            JOIN rc6_visible_events e ON e.id=r.event WHERE e.guild=? AND e.state IN ('active','completed')
            AND NOT EXISTS (SELECT 1 FROM hidden_events h WHERE h.event=e.id)
            AND NOT EXISTS (SELECT 1 FROM rc7_finance_hidden h WHERE h.guild=e.guild AND h.source='capt_due' AND h.number=e.id)
            AND NOT EXISTS (SELECT 1 FROM purged_events p WHERE p.event=e.id)
            ORDER BY e.starts,e.id""",(guild,)):
            details=self._capt_details(db,row)
            if details["legacy_paid"] or details["sheet_state"]=="paid":
                exclusion="Оплачено"
            elif details["sheet_id"]:
                exclusion={"approved":"В утверждённой ведомости","exported":"В экспортированном TXT"}.get(
                    details["sheet_state"],"Зарезервировано")
            elif row["individual"] and not overrides:
                exclusion="Индивидуальная ставка"
            elif row["state"]=="completed" and row["outcome"]!="win":
                exclusion="Поражение" if row["outcome"]=="loss" else "Нет результата"
            else:
                exclusion=None
            identity=dict(event=row["id"],title=row["title"],starts=row["starts"],revision=row["revision"],
                          outcome=row["outcome"],state=row["state"],individual=bool(row["individual"]),
                          rate=row["rate"],damage_old=details["damage_rate"])
            if exclusion:
                excluded.append(identity | {"reason":exclusion})
                continue
            damage_target=damage_rate if details["damage_rate"] is not None else None
            if (row["rate"],row["individual"],details["damage_rate"]) == (rate,0,damage_target):
                continue
            players=[]
            for player in details["players"]:
                before=player["amount"] if row["approved"] else 0
                after=capt_payment(row["outcome"],player["kills"],player["damage"],rate,damage_target)[0]
                players.append(dict(member=player["member"],name=player["name"],kills=player["kills"] or 0,
                                    damage=player["damage"] or 0,before=before,after=after if row["approved"] else 0))
            events.append(identity | dict(players=players,damage_target=damage_target,pending=not row["approved"],
                kills=sum(p["kills"] for p in players),damage=sum(p["damage"] for p in players),
                before=sum(p["before"] for p in players),after=sum(p["after"] for p in players)))
        before=sum(e["before"] for e in events)
        after=sum(e["after"] for e in events)
        return dict(old=old,rate=rate,old_damage=old_damage,damage_rate=damage_rate,events=events,
                    exclusions=excluded,before=before,after=after,delta=after-before,
                    digest=fingerprint([guild,old,rate,old_damage,damage_rate,overrides,events,excluded]))

    def capt_rate_preview(self,guild,rate,overrides=False,damage_rate=None):
        with self.db() as db:
            db.execute("BEGIN")
            return self._rate_plan(db,guild,rate,overrides,damage_rate)

    def _cancel_capt_sheet(self,db,guild,actor,sheet,reason):
        saved=self._capt_get_sheet(db,guild,sheet)
        if saved["state"] not in ("approved","exported"):
            raise ValueError("Состояние ведомости изменилось. Повторите операцию.")
        db.execute("UPDATE capt_sheets SET state='cancelled' WHERE id=?",(sheet,))
        db.execute("UPDATE capt_sheet_events SET reserved=0 WHERE sheet=?",(sheet,))
        self._log(db,guild,None,actor,f"Ведомость №{sheet} отменена. Прежний TXT недействителен. {reason}")

    def capt_rate_apply(self,guild,actor,rate,*,digest,reason,overrides=False,cancel_sheets=False,roles=None,damage_rate=None):
        reason=reason_text(reason)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            plan=self._rate_plan(db,guild,rate,overrides,damage_rate)
            if plan["digest"]!=digest:
                raise ValueError("Ставки или ведомости изменились. Откройте свежий предпросмотр.")
            row=db.execute("SELECT data FROM settings WHERE guild=?",(guild,)).fetchone()
            settings=json.loads(row[0]) if row else {}
            if (not plan["events"] and (rate,plan["damage_rate"])==(plan["old"],plan["old_damage"])
                    and (roles is None or roles==settings.get("capt_review_roles",[]))):
                return plan
            settings["capt_rate"]=rate
            settings["capt_damage_rate"]=plan["damage_rate"]
            if roles is not None:
                settings["capt_review_roles"]=roles
            db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)",(guild,json.dumps(settings)))
            for item in plan["events"]:
                db.execute("UPDATE capt_results SET rate=?,individual=0,revision=revision+1,needs_sync=1 WHERE event=?",
                           (rate,item["event"]))
                if item["damage_target"] is not None:
                    db.execute("UPDATE rc3_capt_policy SET damage_rate=? WHERE event=?",(item["damage_target"],item["event"]))
                self._capt_log(db,guild,item["event"],actor,"Применена глобальная ставка",
                               old=[item["rate"],item["damage_old"]],new=[rate,item["damage_target"]],reason=reason)
            self._log(db,guild,None,actor,f"Глобальные ставки каптов: {plan['old']} → {rate} за килл; {plan['old_damage']} → {plan['damage_rate']} за урон · {reason}")
            return plan
