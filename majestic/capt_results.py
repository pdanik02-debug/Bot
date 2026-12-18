"""Transactional capture results and immutable payout statements."""
from datetime import date, datetime, time as clock, timedelta
from hashlib import sha256
import json
import time
from pathlib import Path
from zoneinfo import ZoneInfo

from .finance_admin import FinanceAdministration
from .attendance_scope import scope_totals

DEFAULT_RATE = 20_000
DEFAULT_DAMAGE_RATE = 5_000
OUTCOMES = {"win": "Победа", "loss": "Поражение"}
TXT_HEADER = "staticId;amount;comment\r\n"

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS capt_results(
       event INTEGER PRIMARY KEY REFERENCES events ON DELETE CASCADE,
       outcome TEXT CHECK(outcome IN ('win','loss')), rate INTEGER NOT NULL CHECK(rate BETWEEN 0 AND 1000000000),
       approved INTEGER, revision INTEGER NOT NULL DEFAULT 0, needs_sync INTEGER NOT NULL DEFAULT 0, CHECK(approved IS NULL OR outcome IS NOT NULL))""",
    """CREATE TABLE IF NOT EXISTS capt_kills(event INTEGER REFERENCES capt_results ON DELETE CASCADE,
       member INTEGER NOT NULL, kills INTEGER NOT NULL CHECK(kills BETWEEN 0 AND 1000000),
       locked INTEGER NOT NULL CHECK(locked IN (0,1)), revision INTEGER NOT NULL DEFAULT 1,
       PRIMARY KEY(event,member))""",
    """CREATE TABLE IF NOT EXISTS capt_changes(id INTEGER PRIMARY KEY, guild INTEGER NOT NULL, event INTEGER NOT NULL,
       member INTEGER, actor INTEGER, stamp INTEGER NOT NULL, action TEXT NOT NULL,
       before_value TEXT, after_value TEXT, reason TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS capt_sheets(id INTEGER PRIMARY KEY, guild INTEGER NOT NULL, day TEXT NOT NULL,
       zone TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('draft','approved','exported','paid','cancelled')),
       actor INTEGER NOT NULL, stamp INTEGER NOT NULL, selection TEXT NOT NULL, snapshot TEXT NOT NULL,
       digest TEXT NOT NULL, file_text TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS capt_sheet_events(sheet INTEGER NOT NULL REFERENCES capt_sheets,
       event INTEGER NOT NULL, reserved INTEGER NOT NULL CHECK(reserved IN (0,1)), PRIMARY KEY(sheet,event))""",
    """CREATE UNIQUE INDEX IF NOT EXISTS capt_event_once ON capt_sheet_events(event) WHERE reserved=1""",
    """CREATE INDEX IF NOT EXISTS capt_sheet_guild_day ON capt_sheets(guild,day)""",
)


def whole(value, maximum, message):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError(message)
    return value


def combat_number(value, maximum=1_000_000_000):
    if isinstance(value,str):
        value=value.strip()
        if not value:
            return 0
        if not value.isascii() or not value.isdecimal() or len(value)>10:
            raise ValueError("Введите целое неотрицательное число или оставьте поле пустым.")
        value=int(value)
    return whole(value,maximum,"Показатель выходит за допустимые границы.")


def capt_payment(outcome,kills,damage,rate,damage_rate):
    if outcome != "win":
        return 0,"loss" if outcome=="loss" else "pending"
    if kills:
        return kills*rate,"kills"
    if damage is not None and damage_rate is not None and damage//500:
        return damage//500*damage_rate,"damage"
    return 0,"none"


def reason_text(reason):
    reason = reason.strip() if isinstance(reason, str) else ""
    if not reason or len(reason) > 500:
        raise ValueError("Укажите причину (до 500 символов).")
    return reason


class CaptResults:
    def migrate_capt(self):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("PRAGMA user_version").fetchone()[0] >= 18:
                return
            path = Path(self.path)
            if db.execute("SELECT 1 FROM events UNION ALL SELECT 1 FROM settings LIMIT 1").fetchone():
                self.backup(path.with_name(f"{path.name}.pre-rc5-{time.time_ns()}.sqlite3"))
            for statement in SCHEMA:
                db.execute(statement)
            db.execute("PRAGMA user_version=18")

    @staticmethod
    def _capt_rate(db, guild):
        row = db.execute("SELECT data FROM settings WHERE guild=?", (guild,)).fetchone()
        return int(json.loads(row[0]).get("capt_rate", DEFAULT_RATE)) if row else DEFAULT_RATE

    @staticmethod
    def _damage_rate(db,guild):
        row=db.execute("SELECT data FROM settings WHERE guild=?",(guild,)).fetchone()
        return json.loads(row[0]).get("capt_damage_rate",DEFAULT_DAMAGE_RATE) if row else DEFAULT_DAMAGE_RATE

    def capt_finish_preview(self,guild,event,outcome,entries=None):
        with self.db() as db:
            db.execute("BEGIN")
            return self._finish_preview(db,guild,event,outcome,entries or {})

    def _finish_preview(self,db,guild,event,outcome,entries):
        if outcome not in OUTCOMES:
            raise ValueError("Выберите победу или поражение.")
        if not isinstance(entries,dict) or len(entries)>500:
            raise ValueError("Некорректный состав ведомости.")
        row=self._capt_event(db,guild,event)
        if row["state"]!="active":
            raise ValueError("Капт уже закрыт. Обновите карточку.")
        data=db.execute("SELECT rate,revision FROM capt_results WHERE event=?",(event,)).fetchone()
        rate=data["rate"] if data else self._capt_rate(db,guild)
        policy=db.execute("SELECT damage_rate FROM rc3_capt_policy WHERE event=?",(event,)).fetchone()
        damage_rate=policy[0] if policy else self._damage_rate(db,guild)
        marks=scope_totals(db,event)[2]
        people=[]
        for player in db.execute("""SELECT s.member,COALESCE(p.nickname,m.name,CAST(s.member AS TEXT)) AS name,
                COALESCE(p.static_id,'') AS static_id FROM signups s
                LEFT JOIN discord_profiles p ON p.guild=? AND p.member=s.member
                LEFT JOIN members m ON m.guild=? AND m.member=s.member
                WHERE s.event=? AND s.reserved=0 ORDER BY s.id""",(guild,guild,event)):
            member=player["member"]
            if member not in marks:
                continue
            values=entries.get(member,entries.get(str(member),(0,0)))
            if not isinstance(values,(list,tuple)) or len(values)!=2:
                raise ValueError("Укажите киллы и урон для выбранного игрока.")
            kills,damage=values
            kills,damage=combat_number(kills,1_000_000),combat_number(damage)
            amount,basis=capt_payment(outcome,kills,damage,rate,damage_rate)
            people.append(dict(player)|dict(kills=kills,damage=damage,amount=amount,basis=basis))
        if set(map(str,entries))-set(str(p["member"]) for p in people):
            raise ValueError("Состав отметившихся изменился. Откройте свежий предпросмотр.")
        digest=sha256(json.dumps([event,outcome,rate,damage_rate,data["revision"] if data else 0,people],
                                 sort_keys=True).encode()).hexdigest()
        return {"players":people,"outcome":outcome,"rate":rate,"damage_rate":damage_rate,"digest":digest,
                "total":sum(p["amount"] for p in people)}

    def complete_capt_results(self,guild,event,actor,outcome,entries,*,digest):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            result=self._finish_preview(db,guild,event,outcome,entries)
            if result["digest"]!=digest:
                raise ValueError("Состав или ставки изменились. Повторите предпросмотр.")
            self._transition(db,event,"completed",outcome=outcome)
            db.execute("INSERT OR IGNORE INTO rc3_capt_policy VALUES(?,?)",(event,result["damage_rate"]))
            for p in result["players"]:
                db.execute("INSERT INTO capt_kills(event,member,kills,locked) VALUES(?,?,?,1)",(event,p["member"],p["kills"]))
                db.execute("INSERT INTO rc3_capt_damage VALUES(?,?,?)",(event,p["member"],p["damage"]))
            db.execute("UPDATE capt_results SET approved=? WHERE event=?",(int(time.time()),event))
            self._capt_log(db,guild,event,actor,"Капт завершён с результатами",new=result)
            return result

    @staticmethod
    def _capt_event(db, guild, event, *, archived=False):
        row = db.execute("""SELECT e.* FROM events e WHERE id=? AND guild=? AND event_type='capt'
            AND NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=e.id)
            AND NOT EXISTS(SELECT 1 FROM purged_events p WHERE p.event=e.id)
            AND (? OR NOT EXISTS(SELECT 1 FROM rc6_archived_events a WHERE a.guild=e.guild AND a.event=e.id))
            AND NOT EXISTS(SELECT 1 FROM guild_registry g WHERE g.guild=e.guild AND g.disabled=1)""",
                         (event, guild, archived)).fetchone()
        if not row:
            raise ValueError("Капт недоступен на этом сервере.")
        return row

    @staticmethod
    def _capt_legacy_paid(db, event):
        return db.execute("""SELECT 1 FROM bonus_exports WHERE event=? UNION ALL
                             SELECT 1 FROM contract_payouts WHERE event=? LIMIT 1""",
                          (event, event)).fetchone() is not None

    @staticmethod
    def _capt_sheet_state(db, event):
        row = db.execute("""SELECT s.state FROM capt_sheet_events i JOIN capt_sheets s ON s.id=i.sheet
                           WHERE i.event=? AND i.reserved=1""", (event,)).fetchone()
        return row[0] if row else None

    def _capt_log(self, db, guild, event, actor, action, *, member=None, old=None, new=None, reason=""):
        db.execute("""INSERT INTO capt_changes(guild,event,member,actor,stamp,action,before_value,after_value,reason)
                      VALUES(?,?,?,?,?,?,?,?,?)""",
                   (guild, event, member, actor, int(time.time()), action, json.dumps(old), json.dumps(new), reason))
        self._log(db, guild, event, actor, action)

    def finish_capt(self, guild, event, actor, outcome, *, historical=False, reason=""):
        if outcome not in OUTCOMES:
            raise ValueError("Выберите победу или поражение.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._capt_event(db, guild, event)
            result = db.execute("SELECT * FROM capt_results WHERE event=?", (event,)).fetchone()
            if row["state"] == "active" and not historical:
                self._transition(db, event, "completed", outcome=outcome)
            elif row["state"] == "completed" and historical and (not result or not result["outcome"]):
                if self._capt_legacy_paid(db, event):
                    raise ValueError("У капта уже есть прежняя выплата. Повторные начисления заблокированы.")
                reason = reason_text(reason)
                db.execute("""INSERT INTO capt_results(event,outcome,rate,revision,needs_sync) VALUES(?,?,?,1,1)
                              ON CONFLICT(event) DO UPDATE SET outcome=excluded.outcome,revision=revision+1,needs_sync=1""",
                           (event, outcome, self._capt_rate(db, guild)))
            else:
                raise ValueError("Состояние капта изменилось. Обновите карточку.")
            options=self._registration_options(db,event)
            if options.get("rc4_finish_minutes") in (5,10):
                if outcome=="loss" and options.get("rc5_event"):
                    db.execute("INSERT OR IGNORE INTO rc4_capt_review(event,closed) VALUES(?,?)",
                               (event,int(time.time())))
                    for member in scope_totals(db,event)[2]:
                        db.execute("INSERT OR IGNORE INTO capt_kills(event,member,kills,locked) VALUES(?,?,0,0)",
                                   (event,member))
                        db.execute("INSERT OR IGNORE INTO rc3_capt_damage VALUES(?,?,0)",(event,member))
                else:
                    db.execute("INSERT OR IGNORE INTO rc4_capt_review(event) VALUES(?)",(event,))
            self._capt_log(db, guild, event, actor, "Зафиксирован исход капта", new=outcome, reason=reason)

    def _capt_details(self, db, row):
        event, guild = row["id"], row["guild"]
        result = db.execute("SELECT * FROM capt_results WHERE event=?", (event,)).fetchone()
        state = dict(result) if result else dict(outcome=None, rate=None, approved=None, revision=0, individual=0)
        if row["state"] == "completed":
            eligible = scope_totals(db, event)[2]
        else:
            eligible = set()
        policy=db.execute("SELECT damage_rate FROM rc3_capt_policy WHERE event=?",(event,)).fetchone()
        state["damage_rate"]=policy[0] if policy else None
        review=db.execute("SELECT closed FROM rc4_capt_review WHERE event=?",(event,)).fetchone()
        state.update(rc4_review=review is not None, intake_closed=review[0] if review else None,
                     rc5_event=bool(self._registration_options(db,event).get("rc5_event")))
        players = []
        for player in db.execute("""SELECT f.member,COALESCE(b.nickname,m.name,CAST(f.member AS TEXT)) name,
                   COALESCE(b.static_id,'') historic_static,COALESCE(p.static_id,'') live_static,k.kills,d.damage,k.locked,COALESCE(k.revision,0) AS entry_revision
            FROM completed_lineup f JOIN events e ON e.id=f.event
            LEFT JOIN members m ON m.guild=e.guild AND m.member=f.member
            LEFT JOIN finance_lineup b USING(event,member)
            LEFT JOIN discord_profiles p ON p.guild=e.guild AND p.member=f.member AND NOT EXISTS(
               SELECT 1 FROM recruitment_departed d WHERE d.guild=p.guild AND d.member=p.member)
            LEFT JOIN capt_kills k USING(event,member) LEFT JOIN rc3_capt_damage d USING(event,member) WHERE f.event=? ORDER BY COALESCE(b.position,9999),f.member""",
                                 (event,)):
            if player["member"] in eligible:
                amount,basis=capt_payment(state["outcome"],player["kills"],player["damage"],state["rate"],state["damage_rate"])
                players.append(dict(player)|dict(amount=amount,basis=basis))
        sheet = db.execute("""SELECT s.id,s.state FROM capt_sheet_events c JOIN capt_sheets s ON s.id=c.sheet
                           WHERE c.event=? AND c.reserved=1""",(event,)).fetchone()
        return dict(row) | state | {"players": players, "sheet_state": sheet["state"] if sheet else None,
                                    "sheet_id": sheet["id"] if sheet else None,
                                    "legacy_paid": self._capt_legacy_paid(db, event)}

    def capt_sync_pending(self):
        with self.db() as db:
            return [event for (event,) in db.execute("SELECT r.event FROM capt_results r JOIN rc6_visible_events e ON e.id=r.event WHERE r.needs_sync=1")]

    def capt_synced(self,event,revision):
        with self.db() as db:
            db.execute("UPDATE capt_results SET needs_sync=0 WHERE event=? AND revision=?", (event,revision))

    def capt_detail(self, guild, event):
        with self.db() as db:
            return self._capt_details(db, self._capt_event(db, guild, event))

    def capt_change(self, guild, event, actor, action, *, expected, member=None, value=None, reason="", entry_revision=None, damage=None, damage_rate=None):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._capt_details(db, self._capt_event(db, guild, event))
            if row["state"] != "completed" or not row["outcome"] or row["legacy_paid"]:
                raise ValueError("Сначала зафиксируйте исход неоплаченного капта.")
            player = next((p for p in row["players"] if p["member"] == member),None)
            if action == "submit" and entry_revision is not None and player:
                stale = player["entry_revision"] != entry_revision
            else:
                stale = row["revision"] != expected
            if stale:
                raise ValueError("Результаты уже изменились. Откройте карточку заново.")
            sheet = row["sheet_state"]
            if sheet == "paid" and action == "correct":
                if not player:
                    raise ValueError("У игрока нет фактической отметки этого капта.")
                value = whole(value, 1_000_000, "Укажите целое число киллов от 0 до 1 000 000.")
                last = db.execute("""SELECT after_value FROM capt_changes WHERE guild=? AND event=? AND member=?
                    AND action='Корректировка после оплаты' ORDER BY id DESC LIMIT 1""", (guild,event,member)).fetchone()
                self._capt_log(db, guild, event, actor, "Корректировка после оплаты", member=member,
                               old=json.loads(last[0]) if last else player["kills"], new=value if damage is None else {"kills":value,"damage":combat_number(damage)}, reason=reason_text(reason))
            elif sheet:
                raise ValueError("Капт включён в ведомость. Для изменения отмените неоплаченную ведомость.")
            elif action in ("submit", "correct", "unlock"):
                if row["rc5_event"] and row["outcome"]!="win" and action!="correct":
                    raise ValueError("Личный ввод результатов доступен только после победы.")
                if not player or action == "submit" and actor != member:
                    raise ValueError("Результат доступен только для фактически отметившегося игрока.")
                if (row["approved"] or row["intake_closed"]) and action != "correct":
                    raise ValueError("Приём результатов закрыт.")
                if action == "unlock":
                    reason = reason_text(reason)
                    if not player["locked"]:
                        raise ValueError("Результат не заблокирован.")
                    db.execute("UPDATE capt_kills SET locked=0,revision=revision+1 WHERE event=? AND member=?", (event,member))
                    self._capt_log(db, guild, event, actor, "Игроку открыт ввод киллов", member=member, reason=reason)
                else:
                    if action == "submit" and player["locked"]:
                        raise ValueError("Результат исправлен старшим рангом и закрыт для изменения.")
                    if action == "correct":
                        reason = reason_text(reason or "Исправление подтверждено")
                    value = whole(value, 1_000_000, "Укажите целое число киллов от 0 до 1 000 000.")
                    if player["kills"] == value and damage in (None,player["damage"]) and action == "submit":
                        return False
                    db.execute("""INSERT INTO capt_kills(event,member,kills,locked) VALUES(?,?,?,?) ON CONFLICT(event,member)
                       DO UPDATE SET kills=excluded.kills,locked=excluded.locked,revision=revision+1""",
                               (event,member,value,action == "correct"))
                    if damage is not None:
                        damage=combat_number(damage)
                        if row["damage_rate"] is None:
                            raise ValueError("Для исторического капта сохранена прежняя формула выплат.")
                        db.execute("INSERT OR REPLACE INTO rc3_capt_damage VALUES(?,?,?)",(event,member,damage))
                    self._capt_log(db, guild, event, actor, "Киллы исправлены" if action == "correct" else "Киллы указаны",
                                   member=member, old=player["kills"] if damage is None else {"kills":player["kills"],"damage":player["damage"]},
                                   new=value if damage is None else {"kills":value,"damage":damage}, reason=reason)
            elif action == "close_intake":
                if not row["rc4_review"] or row["intake_closed"] or row["approved"]:
                    raise ValueError("Приём уже закрыт или ведётся по прежним правилам.")
                missing=[p["member"] for p in row["players"] if p["kills"] is None]
                for identifier in missing:
                    db.execute("INSERT INTO capt_kills(event,member,kills,locked) VALUES(?,?,0,0)",(event,identifier))
                    if row["damage_rate"] is not None:
                        db.execute("INSERT INTO rc3_capt_damage VALUES(?,?,0)",(event,identifier))
                db.execute("UPDATE rc4_capt_review SET closed=? WHERE event=?",(int(time.time()),event))
                self._capt_log(db,guild,event,actor,"Приём результатов закрыт",new={"zeroed":missing})
            elif action == "approve":
                if row["approved"]:
                    raise ValueError("Результаты уже утверждены.")
                if row["rc4_review"] and not row["intake_closed"]:
                    raise ValueError("Сначала закройте приём результатов.")
                if any(p["kills"] is None for p in row["players"]):
                    raise ValueError("Укажите все отсутствующие результаты явно. Ноль тоже нужно указать.")
                db.execute("UPDATE capt_results SET approved=? WHERE event=?", (int(time.time()),event))
                self._capt_log(db, guild, event, actor, "Результаты капта утверждены", old="open", new="approved")
            elif action in ("reopen", "rate", "global_rate"):
                if row["rc5_event"] and row["outcome"]!="win" and action=="reopen":
                    raise ValueError("Приём открывается только после победы.")
                reason = reason_text(reason or "Изменение подтверждено")
                if action in ("rate","global_rate"):
                    value = self._capt_rate(db,guild) if action=="global_rate" else whole(value,1_000_000_000,
                        "Укажите целую ставку от 0 до 1 000 000 000.")
                    db.execute("UPDATE capt_results SET rate=?,individual=? WHERE event=?",(value,action=="rate",event))
                    new_damage=row["damage_rate"]
                    if row["damage_rate"] is not None:
                        new_damage=(self._damage_rate(db,guild) if action=="global_rate" else
                                    row["damage_rate"] if damage_rate is None else combat_number(damage_rate))
                        db.execute("UPDATE rc3_capt_policy SET damage_rate=? WHERE event=?",(new_damage,event))
                    self._capt_log(db, guild, event, actor, "Ставка капта изменена",
                                   old=[row["rate"],row["damage_rate"]], new=[value,new_damage], reason=reason)
                else:
                    db.execute("UPDATE capt_results SET approved=NULL WHERE event=?", (event,))
                    db.execute("UPDATE rc4_capt_review SET closed=NULL WHERE event=?",(event,))
                    self._capt_log(db, guild, event, actor, "Приём результатов возобновлён", old=row["approved"], reason=reason)
            else:
                raise ValueError("Неизвестное действие с каптом.")
            db.execute("UPDATE capt_results SET revision=revision+1,needs_sync=1 WHERE event=?", (event,))
            return True

    @staticmethod
    def _capt_dates(day, zone):
        try:
            current = date.fromisoformat(day)
        except (ValueError, TypeError):
            raise ValueError("Выберите дату ведомости.") from None
        tz = ZoneInfo(zone)
        return current, int(datetime.combine(current, clock.min, tz).timestamp()), int(
            datetime.combine(current+timedelta(days=1), clock.min, tz).timestamp())

    def capt_day(self, guild, day):
        zone = self.settings(guild)["zone"]
        _, start, end = self._capt_dates(day, zone)
        with self.db() as db:
            events = db.execute("""SELECT e.* FROM events e WHERE guild=? AND event_type='capt' AND state='completed'
                AND COALESCE(completed_at, starts)>=? AND COALESCE(completed_at, starts)<?
                AND NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=e.id)
                AND NOT EXISTS(SELECT 1 FROM purged_events p WHERE p.event=e.id)
                AND NOT EXISTS(SELECT 1 FROM rc6_archived_events a WHERE a.guild=e.guild AND a.event=e.id)
                AND NOT EXISTS(SELECT 1 FROM rc7_finance_hidden a WHERE a.guild=e.guild AND a.source='capt_due' AND a.number=e.id)
                ORDER BY COALESCE(completed_at,starts),id""", (guild,start,end)).fetchall()
            sheets = db.execute("""SELECT id,state,stamp FROM capt_sheets s WHERE guild=? AND day=? AND NOT EXISTS(
                SELECT 1 FROM rc7_finance_hidden h WHERE h.guild=s.guild AND h.source='capt' AND h.number=s.id) ORDER BY id DESC""",
                                (guild,day)).fetchall()
            return [self._capt_details(db, row) for row in events], sheets

    def _capt_preview(self, db, guild, day, zone, events, *, archived=False):
        if not events or len(events) > 100 or any(type(event) is not int for event in events):
            raise ValueError("Выберите от одного до ста каптов.")
        _, start, end = self._capt_dates(day, zone)
        output, problems, used = {}, [], []
        config=db.execute("SELECT data FROM settings WHERE guild=?",(guild,)).fetchone()
        financial=json.loads(config[0]).get("finance",{}) if config else {}
        excluded=set(financial.get("capt_exclude_users",()))
        excluded_roles=set(financial.get("capt_exclude_roles",()))
        for event in sorted(set(events)):
            is_archived=db.execute("SELECT 1 FROM rc6_archived_events WHERE guild=? AND event=?",(guild,event)).fetchone()
            if bool(is_archived)!=archived or self._finance_hidden(db,guild,"capt_due",event):
                raise ValueError("Список выплат изменился. Откройте актуальный список.")
            row = self._capt_details(db, self._capt_event(db,guild,event,archived=archived))
            stamp = row["completed_at"] or row["starts"]
            if not start <= stamp < end or row["state"] != "completed" or not row["approved"] or row["legacy_paid"]:
                raise ValueError("Выберите утверждённые капты без прежних выплат за выбранный день.")
            if row["outcome"] == "win" and row["sheet_state"]:
                raise ValueError(f"Капт №{event} уже включён в ведомость №{row['sheet_id']}.")
            if row["outcome"] == "win":
                used.append(event)
            excluded_for_event={p["member"] for p in db.execute(
                "SELECT member,roles FROM finance_lineup WHERE event=?",(event,))
                if excluded_roles.intersection(json.loads(p["roles"]))} if excluded_roles else set()
            for player in row["players"]:
                member = player["member"]
                if member in excluded or member in excluded_for_event:
                    continue
                kills = player["kills"]
                if kills is None:
                    raise ValueError(f"Капт №{event}: появились неподтверждённые результаты.")
                paid_kills = kills if row["outcome"] == "win" else 0
                static = player["historic_static"] or player["live_static"]
                entry = output.setdefault(member, dict(member=member,name=player["name"],visits=0,kills=0,
                    paid_kills=0,amount=0,details=[],static="",identity_source=""))
                amount = player["amount"]
                entry["visits"] += 1
                entry["kills"] += kills
                entry["paid_kills"] += paid_kills
                entry["amount"] += amount
                if amount:
                    canonical = static.lstrip("0")
                    live = player["live_static"].lstrip("0")
                    if not static.isascii() or not static.isdecimal() or not canonical:
                        problems.append(f"{player['name']} ({member}): отсутствует действительный Static ID.")
                    elif entry["static"] and entry["static"] != canonical or live and canonical != live:
                        problems.append(f"{player['name']} ({member}): конфликт Static ID между снимками или Discord.")
                    entry["static"] = canonical
                    entry["identity_source"] = "Исторический снимок" if player["historic_static"] else "Профиль Discord"
                entry["details"].append(dict(event=event,title=row["title"],outcome=row["outcome"],kills=kills,
                                             rate=row["rate"],amount=amount,revision=row["revision"]) | (dict(damage=player["damage"],
                                             damage_rate=row["damage_rate"],basis=player["basis"]) if row["damage_rate"] is not None else {}))
        identities = {}
        for item in output.values():
            if item["amount"] and item["static"]:
                other = identities.setdefault(item["static"], item["member"])
                if other != item["member"]:
                    problems.append(f"Один Static ID {item['static']} у разных Discord-пользователей.")
        if not any(item["amount"] for item in output.values()):
            problems.append("В выборке нет положительных начислений.")
        entries = list(output.values())
        total = sum(item["amount"] for item in entries)
        by_static={}
        for item in entries:
            if item["amount"] and item["static"]:
                key=item["static"]
                by_static[key]=by_static.get(key,0)+item["amount"]
        text=TXT_HEADER+"".join(f"{key};{amount};Капты\r\n" for key,amount in by_static.items())
        digest = sha256(json.dumps([day,zone,sorted(set(events)),entries], sort_keys=True).encode()).hexdigest()
        return dict(entries=entries,total=total,problems=list(dict.fromkeys(problems)),digest=digest,
                    text=text if not problems else "",reserved_events=used)

    def capt_preview(self, guild, day, events, *, archived=False):
        zone = self.settings(guild)["zone"]
        with self.db() as db:
            db.execute("BEGIN")
            return self._capt_preview(db,guild,day,zone,events,archived=archived)

    def capt_blocking_sheets(self,guild,events):
        with self.db() as db:
            return sorted({row["id"] for event in events for row in db.execute("""SELECT s.id FROM
                capt_sheet_events i JOIN capt_sheets s ON s.id=i.sheet WHERE i.event=? AND i.reserved=1
                AND s.guild=? AND s.state IN ('approved','exported')""",(event,guild))})

    def capt_sheet(self, guild, sheet):
        with self.db() as db:
            return self._capt_get_sheet(db,guild,sheet)

    @staticmethod
    def _capt_get_sheet(db, guild, sheet):
        row = db.execute("SELECT * FROM capt_sheets WHERE guild=? AND id=?", (guild,sheet)).fetchone()
        if not row or FinanceAdministration._finance_hidden(db,guild,"capt",sheet):
            raise ValueError("Ведомость недоступна на этом сервере.")
        return dict(row) | {"snapshot": json.loads(row["snapshot"]), "selection": json.loads(row["selection"])}

    def capt_sheet_action(self, guild, actor, action, *, sheet=None, day=None, events=(), digest=None, reason="", operation=None, archived=False):
        zone = self.settings(guild)["zone"]
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if action in ("draft","quick_export"):
                if operation is not None:
                    if not isinstance(operation,str) or not 1 <= len(operation) <= 80:
                        raise ValueError("Некорректный идентификатор операции.")
                    previous = db.execute("""SELECT id,digest FROM capt_sheets WHERE guild=? AND actor=?
                        AND json_extract(snapshot,'$.operation')=?""",(guild,actor,operation)).fetchone()
                    if previous:
                        if previous["digest"] != digest:
                            raise ValueError("Идентификатор уже использован для другого расчёта.")
                        return self._capt_get_sheet(db,guild,previous["id"]) | {"repeated":True}
                preview = self._capt_preview(db,guild,day,zone,events,archived=archived)
                if preview["digest"] != digest:
                    raise ValueError("Расчёт изменился. Повторите предпросмотр.")
                if preview["problems"]:
                    raise ValueError(" ".join(preview["problems"][:5]))
                if operation is not None:
                    preview["operation"] = operation
                if archived:
                    preview["archived"]=True
                sheet = db.execute("""INSERT INTO capt_sheets(guild,day,zone,state,actor,stamp,selection,snapshot,digest,file_text)
                    VALUES(?,?,?,'draft',?,?,?,?,?,?)""", (guild,day,zone,actor,int(time.time()),json.dumps(sorted(set(events))),
                    json.dumps(preview,ensure_ascii=False),digest,preview["text"])).lastrowid
                if action=="quick_export":
                    db.executemany("INSERT INTO capt_sheet_events VALUES(?,?,1)",
                                   ((sheet,event) for event in preview["reserved_events"]))
                    db.execute("UPDATE capt_sheets SET state='exported' WHERE id=?",(sheet,))
                    self._log(db,guild,None,actor,"Сформирован TXT выплат за капты")
                    return self._capt_get_sheet(db,guild,sheet)
                self._log(db,guild,None,actor,f"Черновик ведомости каптов №{sheet}")
                return self._capt_get_sheet(db,guild,sheet)
            saved = self._capt_get_sheet(db,guild,sheet)
            state = saved["state"]
            if action == "approve" and state == "draft":
                current = self._capt_preview(db,guild,saved["day"],saved["zone"],saved["selection"],archived=saved["snapshot"].get("archived",False))
                if current["problems"] or current["digest"] != saved["digest"]:
                    raise ValueError("Расчёт изменился. Проверьте новый черновик.")
                db.executemany("INSERT INTO capt_sheet_events VALUES(?,?,1)",
                               ((sheet,event) for event in current["reserved_events"]))
                db.execute("UPDATE capt_sheets SET snapshot=?,file_text=? WHERE id=?",
                           (json.dumps(current | ({"operation": saved["snapshot"]["operation"]}
                            if "operation" in saved["snapshot"] else {}),ensure_ascii=False),current["text"],sheet))
                target = "approved"
            elif action == "export" and state in ("approved","exported","paid"):
                if state in ("exported","paid"):
                    return saved | {"repeated": True}
                target = "exported"
            elif action == "pay" and state == "exported":
                reason = reason_text(reason or "Подтверждён фактический перевод")
                target = "paid"
            elif action == "cancel" and state in ("draft","approved","exported"):
                reason = reason_text(reason or "Отмена подтверждена")
                db.execute("UPDATE capt_sheet_events SET reserved=0 WHERE sheet=?", (sheet,))
                target = "cancelled"
            else:
                raise ValueError("Действие недоступно в этом состоянии ведомости.")
            db.execute("UPDATE capt_sheets SET state=? WHERE id=?", (target,sheet))
            self._log(db,guild,None,actor,f"Ведомость каптов №{sheet}: {state} → {target}" + (f" · {reason}" if reason else ""))
            return self._capt_get_sheet(db,guild,sheet) | {"repeated": False}

    def capt_statistics(self,guild,since,until,*,events=None,member=None):
        since=max(since,self.statistics_period(guild))
        with self.db() as db:
            allowed = set(events) if events is not None else None
            rows = db.execute("""SELECT e.*,r.outcome,r.rate,r.approved FROM rc6_visible_events e LEFT JOIN capt_results r ON r.event=e.id
                WHERE e.guild=? AND e.event_type='capt' AND e.state='completed' AND COALESCE(e.completed_at,e.starts) BETWEEN ? AND ?
                AND NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=e.id)
                AND NOT EXISTS(SELECT 1 FROM purged_events p WHERE p.event=e.id)
                AND NOT EXISTS(SELECT 1 FROM statistics_reset x WHERE x.event=e.id)
                AND NOT EXISTS(SELECT 1 FROM rc5_stat_exclusions x WHERE x.guild=e.guild AND x.subject=e.id
                    AND x.category='capt' AND x.member=0)""", (guild,since,until)).fetchall()
            totals = dict(win=0,loss=0,unknown=0,kills=0,damage=0,damage_records=0,winning_kills=0,confirmed_kills=0,accrued=0,paid=0,players=[])
            ranking = {}
            for row in rows:
                if allowed is not None and row["id"] not in allowed:
                    continue
                outcome = row["outcome"] or "unknown"
                details = self._capt_details(db,row)
                excluded = {item[0] for item in db.execute("""SELECT member FROM rc5_stat_exclusions
                    WHERE guild=? AND category='capt' AND subject=? AND member<>0""",(guild,row["id"]))}
                details["players"] = [player for player in details["players"] if player["member"] not in excluded]
                if member is not None and not any(p["member"]==member for p in details["players"]):
                    continue
                totals[outcome] += 1
                for p in details["players"]:
                    if p["kills"] is None or member is not None and p["member"] != member:
                        continue
                    result = ranking.setdefault(p["member"], dict(name=p["name"],kills=0,winning_kills=0))
                    result["kills"] += p["kills"]
                    totals["kills"] += p["kills"]
                    if p["damage"] is not None:
                        totals["damage"] += p["damage"]
                        totals["damage_records"] += 1
                    if outcome == "win":
                        result["winning_kills"] += p["kills"]
                        totals["winning_kills"] += p["kills"]
                        if row["approved"]:
                            totals["confirmed_kills"] += p["kills"]
                            totals["accrued"] += p["amount"]
                if details["sheet_state"] == "paid":
                    saved = db.execute("""SELECT s.snapshot FROM capt_sheet_events i JOIN capt_sheets s ON s.id=i.sheet
                                          WHERE i.event=? AND i.reserved=1""",(row["id"],)).fetchone()
                    totals["paid"] += sum(line["amount"] for p in json.loads(saved[0])["entries"] if p["member"] not in excluded and (member is None or member == p["member"]) for line in p["details"]
                                          if line["event"] == row["id"])
            totals["players"] = sorted(ranking.values(),key=lambda p:(-p["winning_kills"],-p["kills"],p["name"]))
            return totals
