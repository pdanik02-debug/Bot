"""Persistent finance and recruitment data, isolated by Discord guild."""
import json
from .capt_results import TXT_HEADER
import time
from decimal import Decimal, InvalidOperation

QUESTIONS_PER_STEP = 5
RECRUITMENT_EDITABLE_STATUSES = ("pending", "interview", "accepted")

QUESTIONS = [
    {"id": key, "label": label, "required": required, "type": kind, "hint": ""}
    for key, label, required, kind in (
        ("nick", "Игровой никнейм", True, "text"), ("static", "Static ID", True, "number"),
        ("age", "Реальный возраст", True, "number"), ("experience", "Опыт игры на Majestic RP", True, "long"),
        ("families", "Предыдущие семьи", False, "long"), ("reason", "Причина вступления в Cramer", True, "long"),
        ("online", "Средний ежедневный онлайн", True, "text"), ("capts", "Опыт участия в каптах", False, "long"),
    )
]


def calc_bonus(profit, percent, count):
    try:
        percent = Decimal(str(percent))
        profit = int(str(profit))
        if not percent.is_finite() or not 0 <= percent <= 100 or not 0 <= profit <= 10**15:
            raise ValueError()
    except (InvalidOperation, ValueError):
        raise ValueError("Введите целую прибыль от 0 до 10¹⁵ и процент от 0 до 100.") from None
    if not count:
        raise ValueError("Выберите хотя бы одного получателя.")
    fund = Decimal(profit)*percent/100
    each = int(fund/count)
    return {"profit":profit,"percent":str(percent),"fund":str(fund),"each":each,"total":each*count,"rest":profit-each*count}


def recruitment_questions(items):
    return [item for item in items if item.get("id") != "photo" and item.get("type") != "image"]


def validate_questions(items):
    if not isinstance(items,list) or not 2 <= len(items) <= 25:
        raise ValueError("Укажите от 2 до 25 текстовых вопросов.")
    seen = set()
    for item in items:
        if not isinstance(item,dict):
            raise ValueError("Каждый вопрос должен быть объектом.")
        key = item.get("id","")
        label, hint = item.get("label"), item.get("hint","")
        if not isinstance(key,str) or not key.isidentifier() or len(key)>30 or key in seen or key=="photo":
            raise ValueError("ID вопросов должны быть уникальными и содержать до 30 символов.")
        seen.add(key)
        if not isinstance(label,str) or not 1<=len(label.strip())<=45 or not isinstance(hint,str) or len(hint)>100:
            raise ValueError("Название — до 45 символов, подсказка — до 100.")
        if item.get("type") not in ("text","number","long") or not isinstance(item.get("required"),bool):
            raise ValueError("Укажите тип text, number или long и обязательность true/false.")
        if key in ("nick","static") and (not item["required"] or item["type"] != ("number" if key=="static" else "text")):
            raise ValueError("Ник и Static ID должны оставаться обязательными.")
    if not {"nick","static"} <= seen:
        raise ValueError("Сохраните обязательные вопросы nick и static.")
    return items


class FamilyFeatures:
    def service_panel(self, guild, kind, channel=None, message=None):
        with self.db() as db:
            if channel is not None:
                db.execute("INSERT OR REPLACE INTO service_panels VALUES(?,?,?,?)",(guild,kind,channel,message))
            row = db.execute("SELECT * FROM service_panels WHERE guild=? AND kind=?",(guild,kind)).fetchone()
            return dict(row) if row else None

    def freeze_finance(self, db, event):
        db.execute("""INSERT OR IGNORE INTO finance_lineup
            SELECT e.id,f.member,COALESCE(p.nickname,m.name,CAST(f.member AS TEXT)),
                COALESCE(p.static_id,''),COALESCE(s.role_ids,'[]'),COALESCE(s.id,f.member)
            FROM completed_lineup f JOIN events e ON e.id=f.event
            LEFT JOIN signups s USING(event,member)
            LEFT JOIN discord_profiles p ON p.guild=e.guild AND p.member=f.member
            LEFT JOIN members m ON m.guild=e.guild AND m.member=f.member WHERE e.id=?""",(event,))

    def save_service_options(self, guild, kind, options, actor, *, expected=None):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT data FROM settings WHERE guild=?", (guild,)).fetchone()
            data = json.loads(row[0]) if row else {}
            if expected is not None and data.get(kind, {}) != expected:
                raise ValueError("Настройки изменились. Откройте форму заново и повторите сохранение.")
            data[kind] = options
            db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (guild, json.dumps(data)))
            self._log(db, guild, None, actor, f"Обновлены настройки {kind}")

    def payout_candidates(self, guild):
        with self.db() as db:
            return db.execute("""SELECT p.member,p.nickname,p.static_id,p.roles,p.server_nickname,p.avatar
                FROM discord_profiles p
                JOIN directory_members d USING(guild,member)
                JOIN settings s ON s.guild=p.guild
                WHERE p.guild=? AND d.family=1
                  AND NOT EXISTS (SELECT 1 FROM recruitment_departed x WHERE x.guild=p.guild AND x.member=p.member)
                  AND EXISTS (SELECT 1 FROM json_each(s.data,'$.family_roles') family
                              JOIN json_each(p.roles) actual ON CAST(actual.key AS INTEGER)=family.value
                              WHERE family.value<>p.guild)
                ORDER BY p.nickname COLLATE NOCASE,p.member""", (guild,)).fetchall()

    def finance_events(self, guild, search="", *, kind=None, page=0):
        with self.db() as db:
            rows = db.execute("""SELECT e.*,COALESCE(p.nickname,m.name,CAST(e.organizer AS TEXT)) organizer_name,
                (SELECT count(*) FROM finance_lineup f WHERE f.event=e.id) players,
                EXISTS(SELECT 1 FROM bonus_exports b WHERE b.event=e.id) paid,
                EXISTS(SELECT 1 FROM finalized_rosters f WHERE f.event=e.id) frozen
                FROM rc6_visible_events e LEFT JOIN discord_profiles p ON p.guild=e.guild AND p.member=e.organizer
                LEFT JOIN members m ON m.guild=e.guild AND m.member=e.organizer
                WHERE e.guild=? AND e.state='completed'
                AND NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=e.id)
                AND NOT EXISTS(SELECT 1 FROM rc7_finance_hidden x WHERE x.guild=e.guild AND x.number=e.id
                    AND x.source IN ('event_due','bonus','contract'))
                AND (e.event_type='regular' OR EXISTS(SELECT 1 FROM bonus_exports b WHERE b.event=e.id))
                ORDER BY COALESCE(e.completed_at,e.starts) DESC,e.id DESC""",(guild,)).fetchall()
            matches = [row for row in rows if (kind is None or row["event_type"] == kind)
                       and search.strip().casefold() in f"{row['title']} {row['id']}".casefold()]
            return matches[page*25:(page+1)*25], max(1, (len(matches)+24)//25)

    @staticmethod
    def _finance_rows(db,guild,event,*,protected=False):
        row=db.execute("""SELECT title,EXISTS(SELECT 1 FROM finalized_rosters f WHERE f.event=events.id) frozen FROM events WHERE guild=? AND id=? AND state='completed'
              AND (? OR NOT EXISTS(SELECT 1 FROM rc6_archived_events WHERE guild=events.guild AND event=events.id))
              AND (? OR NOT EXISTS(SELECT 1 FROM hidden_events WHERE event=events.id))""",(guild,event,protected,protected)).fetchone()
        if not row:
            raise ValueError("Выберите завершённое мероприятие этого сервера.")
        if not row["frozen"]:
            raise ValueError("В этой версии базы не сохранён достоверный итоговый состав мероприятия.")
        return row["title"],db.execute("SELECT * FROM finance_lineup WHERE event=? ORDER BY position,member",(event,)).fetchall()

    def finance_lineup(self,guild,event):
        with self.db() as db:
            return self._finance_rows(db,guild,event)

    def bonus_revision(self, guild, event):
        with self.db() as db:
            self._finance_rows(db, guild, event)
            return db.execute("SELECT COALESCE(MAX(revision),0) FROM bonus_exports WHERE event=?", (event,)).fetchone()[0]

    def finance_defaults(self, guild, event, *, kind="bonus"):
        title, players = self.finance_lineup(guild, event)
        config = self.settings(guild).get("finance", {})
        ids = set(config.get("exclude_users", []))
        roles = set(config.get("exclude_roles", []))
        excluded = [player["member"] for player in players
                    if player["member"] in ids or roles.intersection(json.loads(player["roles"]))]
        with self.db() as db:
            players = self._current_static(db, guild, event, players, kind=kind)
        return title, players, excluded

    @staticmethod
    def _current_static(db, guild, event, players, accepted=None, *, kind="bonus"):
        current = dict(db.execute("""SELECT member,static_id FROM discord_profiles p WHERE p.guild=?
            AND NOT EXISTS(SELECT 1 FROM recruitment_departed x WHERE x.guild=p.guild AND x.member=p.member)""", (guild,)))
        sql = "SELECT 1 FROM contract_payouts WHERE event=?" if kind == "contract" else "SELECT 1 FROM bonus_exports WHERE event=?"
        paid = db.execute(sql, (event,)).fetchone()
        output = []
        for player in players:
            item = dict(player)
            live = current.get(item["member"]) or ""
            snapshot = item["static_id"] or ""
            valid = live.isascii() and live.isdecimal()
            item["suggested_static"] = live if valid and not snapshot and not paid else ""
            item["static_conflict"] = live if valid and snapshot and live != snapshot else ""
            if accepted and item["member"] in accepted:
                if not item["suggested_static"] or accepted[item["member"]] != item["suggested_static"]:
                    raise ValueError("Профиль Discord изменился или выплата уже оформлена. Откройте расчёт заново.")
                item["static_id"] = item["suggested_static"]
            output.append(item)
        if accepted and not accepted.keys() <= {item["member"] for item in output}:
            raise ValueError("Дополнение Static ID разрешено только для итогового состава.")
        return output

    def bonus_preview(self, guild, event, profit, percent, excluded=None, *, static_ids=None):
        self._require_regular_premium(self.event(event, guild))
        if excluded is None:
            title, players, excluded = self.finance_defaults(guild, event)
        else:
            title, players = self.finance_lineup(guild, event)
        with self.db() as db:
            players = self._current_static(db, guild, event, players, static_ids)
        return self._bonus(title, players, profit, percent, excluded)

    @staticmethod
    def _bonus(title, players, profit, percent, excluded):
        excluded=set(excluded)
        if not excluded <= {p["member"] for p in players}:
            raise ValueError("Исключения должны принадлежать итоговому составу.")
        recipients=[p for p in players if p["member"] not in excluded]
        result=calc_bonus(profit,percent,len(recipients))
        missing=[p["nickname"] for p in recipients if not p["static_id"].isascii() or not p["static_id"].isdecimal()]
        if missing:
            raise ValueError("Некорректный или отсутствующий Static ID: "+", ".join(missing[:12]))
        if len({p["static_id"].lstrip("0") or "0" for p in recipients}) != len(recipients):
            raise ValueError("В списке получателей есть повторяющиеся Static ID.")
        if any(c in title for c in ";\r\n"):
            raise ValueError("Название несовместимо с форматом TXT.")
        result.update(title=title,players=len(players),recipients=[p["member"] for p in recipients],
                      excluded=sorted(excluded),text=TXT_HEADER+"".join(f"{p['static_id']};{result['each']};{title}\r\n" for p in recipients))
        return result

    @staticmethod
    def _require_regular_premium(row):
        if row and row["event_type"] == "capt":
            raise ValueError("Премия каптов рассчитывается отдельно по подтверждённым киллам.")

    def bonus_export(self,guild,event,actor,profit=None,percent=None,excluded=(),*,correct=False,expected=None,static_ids=None):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM rc4_settlements WHERE event=? AND state IN ('exported','paid')",(event,)).fetchone():
                raise ValueError("Для мероприятия уже сформирована ведомость.")
            if self._finance_hidden(db,guild,"bonus",event) or self._finance_hidden(db,guild,"event_due",event):
                raise ValueError("Финансовая запись недоступна.")
            title,players=self._finance_rows(db,guild,event)
            previous=db.execute("SELECT data,revision FROM bonus_exports WHERE event=? ORDER BY revision DESC LIMIT 1",(event,)).fetchone()
            if previous and not correct:
                return json.loads(previous[0]),False
            if not previous and db.execute("SELECT 1 FROM contract_payouts WHERE event=?",(event,)).fetchone():
                raise ValueError("Для мероприятия уже сохранён контрактный TXT.")
            self._require_regular_premium(db.execute("SELECT event_type FROM events WHERE id=? AND guild=?", (event,guild)).fetchone())
            if profit is None or percent is None:
                raise ValueError("Сначала сформируйте TXT для этого мероприятия.")
            if correct and (not previous or expected is not None and expected != previous["revision"]):
                raise ValueError("Расчёт изменился. Откройте исправление заново.")
            players = self._current_static(db, guild, event, players, static_ids)
            data=self._bonus(title,players,profit,percent,excluded)
            db.execute("""INSERT INTO bonus_exports SELECT ?,COALESCE(MAX(revision),0)+1,?,?,?
                          FROM bonus_exports WHERE event=?""",(event,actor,int(time.time()),json.dumps(data),event))
            self._log(db,guild,event,actor,"Премия исправлена, TXT сформирован" if previous else "Сформирован TXT премии")
            return data,True

    @staticmethod
    def _check_draft_version(row, expected):
        if expected is not None and (not row or (row["draft_key"], row["revision"]) != expected):
            raise ValueError("Черновик уже изменился. Откройте анкету заново.")

    def recruitment_draft(self, guild, member, questions=None, answers=None, *, expected=None, versioned=False):
        with self.db() as db:
            if questions is not None or answers is not None:
                db.execute("BEGIN IMMEDIATE")
            if questions is not None:
                questions=recruitment_questions(questions)
                db.execute("""INSERT OR IGNORE INTO recruitment_drafts(guild,member,questions,answers,draft_key)
                    VALUES(?,?,?,'{}',lower(hex(randomblob(16))))""", (guild, member, json.dumps(questions)))
            row = db.execute("SELECT * FROM recruitment_drafts WHERE guild=? AND member=?", (guild, member)).fetchone()
            self._check_draft_version(row, expected)
            if not row:
                return None
            data = json.loads(row["answers"])
            revision = row["revision"]
            if answers is not None:
                data.update(answers)
                revision += 1
                db.execute("UPDATE recruitment_drafts SET answers=?,revision=? WHERE guild=? AND member=?",
                           (json.dumps(data), revision, guild, member))
            result = recruitment_questions(json.loads(row["questions"])), data
            return (*result, (row["draft_key"], revision)) if versioned else result

    @staticmethod
    def _finish_recruitment_draft(db, row):
        # Old draft attachments have an ON DELETE CASCADE constraint.
        db.execute("""INSERT OR IGNORE INTO rc8_legacy_draft_attachments
            SELECT guild, member, ?, photo, filename FROM rc3_recruitment_photo
            WHERE guild=? AND member=?""", (row["draft_key"],row["guild"],row["member"]))
        db.execute("DELETE FROM recruitment_drafts WHERE guild=? AND member=?", (row["guild"],row["member"]))

    def cancel_recruitment_draft(self,guild,member,expected):
        if expected is None:
            raise ValueError("Откройте текущий черновик.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT * FROM recruitment_drafts WHERE guild=? AND member=?",(guild,member)).fetchone()
            self._check_draft_version(row,expected)
            self._finish_recruitment_draft(db,row)
            self._log(db,guild,None,member,"Кандидат отменил черновик анкеты")

    def recruitment_submit(self, guild, member, *, expected=None):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT * FROM recruitment_drafts WHERE guild=? AND member=?",(guild,member)).fetchone()
            self._check_draft_version(row, expected)
            if not row:
                raise ValueError("Сначала заполните анкету.")
            answers=json.loads(row["answers"])
            questions=recruitment_questions(json.loads(row["questions"]))
            if any(q["id"] not in answers for q in questions):
                raise ValueError("Сначала пройдите все шаги анкеты.")
            if any(q["required"] and not answers.get(q["id"]) for q in questions):
                raise ValueError("Заполните все обязательные вопросы.")
            for question in questions:
                value = answers.get(question["id"], "")
                if not isinstance(value, str) or value and question["type"] == "number" and (
                        not value.isascii() or not value.isdecimal()):
                    raise ValueError("В числовых ответах допустимы только цифры.")
            if any(character in answers["nick"] for character in "|\r\n") or len(f"{answers['nick']} | {answers['static']}") > 32:
                raise ValueError("Ник и Static ID вместе должны помещаться в 32 символа.")
            static=answers["static"].lstrip("0") or "0"
            self._require_available_recruitment_static(db,guild,member,static)
            number=db.execute("""INSERT INTO recruitment(guild,member,static,nick,questions,answers,status,created)
                VALUES(?,?,?,?,?,?,'pending',?) RETURNING id""",(guild,member,static,answers["nick"],
                json.dumps(questions),json.dumps({q["id"]:answers[q["id"]] for q in questions}),int(time.time()))).fetchone()[0]
            self._finish_recruitment_draft(db,row)
            self._log(db,guild,None,member,f"Подана заявка №{number}")
            return number

    @staticmethod
    def _require_available_recruitment_static(db,guild,member,static,*,editing=False):
        if not editing and db.execute("""SELECT 1 FROM rc6_visible_recruitment
                WHERE guild=? AND member=? AND status IN ('pending','interview','processing')""",
                (guild,member)).fetchone():
            raise ValueError("У вас уже есть активная заявка.")
        if db.execute("""SELECT 1 FROM discord_profiles p WHERE guild=? AND member<>? AND static_id<>''
                         AND COALESCE(NULLIF(ltrim(static_id,'0'),''),'0')=?
                         AND NOT EXISTS(SELECT 1 FROM recruitment_departed d WHERE d.guild=p.guild AND d.member=p.member)""",
                      (guild, member, static)).fetchone():
            raise ValueError("Этот Static ID уже используется другим участником.")
        if db.execute("""SELECT 1 FROM rc6_visible_recruitment r WHERE r.guild=? AND r.member<>?
                AND COALESCE(NULLIF(ltrim(r.static,'0'),''),'0')=? AND (
                r.status IN ('pending','interview','processing') OR
                r.status='accepted' AND EXISTS(
                    SELECT 1 FROM discord_profiles p JOIN settings s USING(guild)
                    JOIN json_each(p.roles) actual JOIN json_each(s.data,'$.family_roles') family
                    WHERE p.guild=r.guild AND p.member=r.member AND CAST(actual.key AS INTEGER)=family.value
                    AND NOT EXISTS(SELECT 1 FROM recruitment_departed d WHERE d.guild=p.guild AND d.member=p.member)))""",
                      (guild,member,static)).fetchone():
            raise ValueError("Этот Static ID уже указан в заявке другого участника.")

    def edit_recruitment_static(self,guild,number,actor,value,expected):
        self.edit_recruitment_identity(guild,number,actor,None,value,expected)

    def edit_recruitment_identity(self,guild,number,actor,nickname,value,expected,*,expected_nick=None,self_edit=False):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("""SELECT r.member,r.nick,r.static,r.answers,r.status FROM rc6_visible_recruitment r
                LEFT JOIN application_lifecycle l ON l.application=r.id
                WHERE r.guild=? AND r.id=? AND COALESCE(l.deleted,0)=0""",(guild,number)).fetchone()
            if not row or (self_edit and row["member"]!=actor):
                raise ValueError("Заявка недоступна.")
            if row["status"] not in RECRUITMENT_EDITABLE_STATUSES:
                raise ValueError("Редактирование недоступно для текущего статуса заявки.")
            if row["static"]!=expected or (expected_nick is not None and row["nick"]!=expected_nick):
                raise ValueError("Заявка изменилась. Откройте её заново.")
            if not isinstance(value,str) or (nickname is not None and not isinstance(nickname,str)):
                raise ValueError("Введите игровой ник и числовой Static ID.")
            nickname=row["nick"] if nickname is None else nickname.strip()
            if not nickname or any(character in nickname for character in "|\r\n"):
                raise ValueError("Введите игровой ник без разделителя |.")
            value=value.strip()
            if not value.isascii() or not value.isdecimal() or len(f"{nickname} | {value}")>32:
                raise ValueError("Введите Static ID цифрами. Ник и Static ID вместе — до 32 символов.")
            static=value.lstrip("0") or "0"
            self._require_available_recruitment_static(db,guild,row["member"],static,editing=True)
            if (nickname,static)==(row["nick"],row["static"]):
                return
            answers=json.loads(row["answers"])
            answers.update(nick=nickname,static=static)
            db.execute("""UPDATE recruitment SET nick=?,static=?,answers=?,
                needs_sync=CASE WHEN status<>'accepted' OR (channel AND message) THEN 1 ELSE needs_sync END
                WHERE guild=? AND id=?""",(nickname,static,json.dumps(answers,ensure_ascii=False),guild,number))
            action=(f"Static ID {expected} → {static}" if static!=expected else "Изменён игровой ник")
            self._log(db,guild,None,actor,f"Заявка №{number} · {action}")

    def recruitment_row(self,guild,number):
        with self.db() as db:
            row=db.execute("""SELECT r.*,l.interview_finished,COALESCE(l.archived,0) archived,x.voice,x.decision,
                COALESCE(x.roles,'[]') decision_roles,x.invited_by,x.invited_at
                FROM rc6_visible_recruitment r LEFT JOIN application_lifecycle l ON l.application=r.id
                LEFT JOIN rc7_application_state x ON x.application=r.id
                WHERE r.guild=? AND r.id=? AND COALESCE(l.deleted,0)=0""",(guild,number)).fetchone()
            return dict(row)|{"decision_roles":json.loads(row["decision_roles"])} if row else None

    def recruitment_by_message(self, guild, channel, message):
        with self.db() as db:
            row = db.execute("SELECT * FROM rc6_visible_recruitment WHERE guild=? AND channel=? AND message=?",
                             (guild, channel, message)).fetchone()
            return dict(row) if row else None

    def recruitment_rows(self,guild):
        with self.db() as db:
            return db.execute("""SELECT r.id,r.member,r.nick,r.static,r.status,r.actor,r.created,r.decided,r.reason,r.interviewer,r.interview_at,r.answers,
                                 l.interview_finished,COALESCE(l.archived,0) archived FROM rc6_visible_recruitment r
                                 LEFT JOIN application_lifecycle l ON l.application=r.id
                                 WHERE r.guild=? AND COALESCE(l.deleted,0)=0 ORDER BY r.id DESC""",(guild,)).fetchall()

    def accept_recruitment_by_membership(self,guild,members):
        if not members:
            return []
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            saved = db.execute("""UPDATE recruitment SET status='accepted',decided=?,needs_sync=1
                WHERE guild=? AND status IN ('pending','interview')
                AND member IN (SELECT value FROM json_each(?)) RETURNING id""",
                (int(time.time()),guild,json.dumps(sorted(set(members))))).fetchall()
            for (number,) in saved:
                self._record_recruitment_decision(db,guild,number,"accepted")
                self._log(db,guild,None,None,f"Рекрутинг · ручное принятие по роли · {number}")
            return [row[0] for row in saved]

    def recruitment_pending_messages(self):
        with self.db() as db:
            return [(row[0],row[1]) for row in db.execute(
                "SELECT guild,id FROM rc6_visible_recruitment WHERE needs_sync=1 ORDER BY id LIMIT 20")]

    def queue_text_recruitment_cards(self,guild):
        with self.db() as db:
            db.execute("""UPDATE recruitment SET needs_sync=1 WHERE id IN (
                SELECT r.id FROM rc6_visible_recruitment r LEFT JOIN application_lifecycle l ON l.application=r.id
                WHERE r.guild=? AND r.message IS NOT NULL AND r.channel IS NOT NULL
                  AND length(r.photo)>0 AND COALESCE(l.deleted,0)=0)""",(guild,))

    def recruitment_message(self,guild,number,channel,message):
        with self.db() as db:
            db.execute("UPDATE recruitment SET channel=?,message=?,needs_sync=0 WHERE guild=? AND id=?",(channel,message,guild,number))
            if db.execute("SELECT 1 FROM rc6_archived_applications WHERE guild=? AND application=?",(guild,number)).fetchone():
                self._queue_reset_sync(db,guild,"application",channel,message)

    def recruitment_lifecycle(self, guild, number, actor, action):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT r.status,l.interview_finished,COALESCE(l.archived,0) archived
                FROM rc6_visible_recruitment r LEFT JOIN application_lifecycle l ON l.application=r.id
                WHERE r.guild=? AND r.id=? AND COALESCE(l.deleted,0)=0""", (guild, number)).fetchone()
            if not row:
                raise ValueError("Заявка недоступна.")
            db.execute("INSERT OR IGNORE INTO application_lifecycle(application) VALUES(?)", (number,))
            if action == "finish_interview" and row["status"] == "interview" and not row["interview_finished"]:
                db.execute("UPDATE application_lifecycle SET interview_finished=? WHERE application=?", (int(time.time()), number))
                caption = "собеседование завершено"
            elif action in ("archive", "delete") and row["status"] in ("accepted", "rejected"):
                if action == "archive" and row["archived"]:
                    raise ValueError("Заявка уже в архиве.")
                column = "archived" if action == "archive" else "deleted"
                db.execute(f"UPDATE application_lifecycle SET {column}=1 WHERE application=?", (number,))
                caption = "архивирована" if action == "archive" else "удалена из списка"
            else:
                raise ValueError("Действие недоступно для текущего состояния заявки.")
            if action != "delete":
                db.execute("UPDATE recruitment SET needs_sync=1 WHERE guild=? AND id=?", (guild, number))
            else:
                db.execute("UPDATE recruitment SET needs_sync=0 WHERE guild=? AND id=?", (guild, number))
            self._log(db, guild, None, actor, f"Рекрутинг · заявка №{number} · {caption}")

    def recruitment_action(self,guild,number,actor,action,reason="", *, recover=False, roles=()):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT * FROM rc6_visible_recruitment WHERE guild=? AND id=?",(guild,number)).fetchone()
            if not row or row["status"] not in ("pending","interview","processing"):
                raise ValueError("Заявка уже рассмотрена или отсутствует.")
            now=int(time.time())
            if action=="claim":
                if row["status"]=="processing" and row["actor"]!=actor:
                    if not recover:
                        raise ValueError("Принятие уже начал другой рекрутер. Владелец может завершить восстановление.")
                    self._log(db, guild, None, actor, f"Владелец возобновил принятие заявки №{number}")
                db.execute("UPDATE recruitment SET status='processing',actor=?,needs_sync=1 WHERE id=?",(actor,number))
            elif action=="accepted":
                if row["status"]!="processing" or row["actor"]!=actor:
                    raise ValueError("Сначала начните принятие заявки.")
                db.execute("UPDATE recruitment SET status='accepted',decided=?,needs_sync=1 WHERE id=?",(now,number))
                self._record_recruitment_decision(db,guild,number,"accepted",roles)
            elif action in ("rejected","cancelled","expired") and row["status"]!="processing" and reason.strip():
                if action=="cancelled" and actor!=row["member"] or action=="expired" and actor is not None:
                    raise ValueError("Нет разрешения закрыть эту заявку.")
                db.execute("UPDATE recruitment SET status='rejected',actor=?,decided=?,reason=?,needs_sync=1 WHERE id=?",(actor,now,reason[:1000],number))
                self._record_recruitment_decision(db,guild,number,action)
            elif action=="interview" and row["status"]=="pending":
                db.execute("UPDATE recruitment SET status='interview',interviewer=COALESCE(interviewer,?),interview_at=COALESCE(interview_at,?),needs_sync=1 WHERE id=?",(actor,now,number))
                db.execute("""INSERT INTO rc7_application_state(application,invited_by,invited_at) VALUES(?,?,?)
                    ON CONFLICT(application) DO UPDATE SET invited_by=excluded.invited_by,invited_at=excluded.invited_at,
                    voice=NULL""",(number,actor,now))
            elif action == "pending" and row["status"] == "interview" and not db.execute(
                    "SELECT 1 FROM application_lifecycle WHERE application=? AND interview_finished IS NOT NULL", (number,)).fetchone():
                db.execute("UPDATE recruitment SET status='pending',needs_sync=1 WHERE id=?", (number,))
            else:
                raise ValueError("Действие недоступно для текущего состояния заявки.")
            self._log(db,guild,None,actor,f"Рекрутинг · заявка №{number} · { {'claim':'начато принятие','accepted':'принята','rejected':'отклонена','cancelled':'отменена','expired':'закрыта','interview':'собеседование','pending':'возвращена на рассмотрение'}[action]}")

    def recruitment_report(self, guild, start, end, *, monthly=False):
        from .recruitment_stats import summarize

        settings = self.settings(guild)
        with self.db() as db:
            db.execute("BEGIN")
            rows = db.execute("""SELECT r.id,r.member,r.nick,r.static,r.status,r.actor,r.created,r.decided,r.reason,r.interviewer,
                                 r.interview_at,l.interview_finished,x.decision FROM rc6_visible_recruitment r LEFT JOIN application_lifecycle l
                                 ON l.application=r.id LEFT JOIN rc7_application_state x ON x.application=r.id WHERE r.guild=? ORDER BY r.id DESC""", (guild,)).fetchall()
            exclusions={(row["category"],row["subject"],row["member"]) for row in db.execute(
                """SELECT category,subject,member FROM rc5_stat_exclusions WHERE guild=?
                   AND category IN ('recruiters','recruiter_interview','recruiter_created','recruiter_started','recruiter_finished')""",(guild,))}
            reports=[]
            for item in rows:
                row=dict(item)
                number=row["id"]
                if row["decision"] in ("cancelled","expired"):
                    row["decided"]=None
                if ("recruiter_created",number,0) in exclusions:
                    row["cohort_hidden"]=True
                if ("recruiter_started",number,0) in exclusions:
                    row["interview_at"]=None
                if ("recruiter_finished",number,0) in exclusions:
                    row["interview_finished"]=None
                if ("recruiters",number,0) in exclusions:
                    row["decided"]=None
                    row["statistics_hidden"]=True
                elif ("recruiters",number,row["actor"]) in exclusions:
                    row["actor"]=None
                if ("recruiter_interview",number,0) in exclusions:
                    row["interview_at"]=row["interview_finished"]=None
                elif ("recruiter_interview",number,row["interviewer"]) in exclusions:
                    row["interviewer"]=None
                reports.append(row)
            profiles = {row["member"]: dict(name=row["nickname"], static=row["static_id"],
                                           avatar=row["avatar"], rank=row["rank"] or next(
                                               (role[0] for role in json.loads(row["roles"]).values()), None))
                        for row in db.execute("""SELECT p.member,
                         COALESCE(o.nickname, NULLIF(p.nickname,''),d.name) nickname,
                         COALESCE(o.static_id,p.static_id) static_id,p.avatar,d.rank,p.roles
                         FROM discord_profiles p LEFT JOIN directory_members d USING(guild,member)
                         LEFT JOIN profile_overrides o USING(guild,member) WHERE p.guild=?""", (guild,))}
            observed = set(profiles)
            for legacy in db.execute("""SELECT member,nickname,static_id FROM profiles WHERE guild=?
                                         AND nickname<>''""", (guild,)):
                if not profiles.get(legacy["member"], {}).get("name"):
                    profiles[legacy["member"]] = dict(name=legacy["nickname"], static=legacy["static_id"])
            active = {row[0] for row in db.execute("""SELECT DISTINCT p.member FROM discord_profiles p
                JOIN settings s ON s.guild=p.guild JOIN json_each(p.roles) actual
                JOIN json_each(s.data,'$.recruitment.recruiter_roles') wanted
                LEFT JOIN recruitment_departed x ON x.guild=p.guild AND x.member=p.member
                WHERE p.guild=? AND x.member IS NULL AND CAST(actual.key AS INTEGER)=wanted.value""", (guild,))}
            reset = db.execute("SELECT MAX(stamp) FROM action_log WHERE guild=? AND action=?",
                               (guild, f"Рекрутинг · сброс статистики · {start}")).fetchone()[0]
            membership = {}
            if set(settings.get("family_roles", ())) - {guild}:
                membership = dict.fromkeys(observed, "left")
                membership.update((row[0], "left") for row in db.execute(
                    "SELECT member FROM recruitment_departed WHERE guild=?", (guild,)))
                membership.update((row[0], "retained") for row in db.execute(
                    "SELECT member FROM directory_members WHERE guild=? AND family=1", (guild,)))
        return summarize(reports, profiles, active, membership, start, end, settings["zone"],
                         decision_start=max(start, reset + 1) if reset is not None else start, monthly=monthly)

    def recruiter_stats(self, guild, start, end):
        return [{key: row[key] for key in ("member", "name", "accepted", "rejected", "interviews", "retained")}
                for row in self.recruitment_report(guild, start, end)["people"]]
