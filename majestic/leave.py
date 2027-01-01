"""Durable, guild-scoped leave requests and promotion clock accounting."""
import json
import time
from datetime import date, datetime, time as midnight, timedelta
from zoneinfo import ZoneInfo

from .personnel import clean_text

SCHEMA = """
CREATE TABLE IF NOT EXISTS rc13_leave_settings(
    guild INTEGER PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rc13_leave(
    id INTEGER PRIMARY KEY, guild INTEGER NOT NULL, member INTEGER NOT NULL,
    starts INTEGER NOT NULL, ends INTEGER NOT NULL, days INTEGER NOT NULL,
    reason TEXT NOT NULL, state TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1,
    pause INTEGER NOT NULL, excuse INTEGER NOT NULL, decision TEXT NOT NULL DEFAULT '',
    created INTEGER NOT NULL, CHECK(ends > starts));
CREATE INDEX IF NOT EXISTS rc13_leave_member ON rc13_leave(guild,member,state,starts,ends);
CREATE TABLE IF NOT EXISTS rc13_leave_history(
    id INTEGER PRIMARY KEY, request INTEGER NOT NULL REFERENCES rc13_leave(id),
    actor INTEGER, stamp INTEGER NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS rc13_leave_started ON rc13_leave_history(request) WHERE action='started';
CREATE TABLE IF NOT EXISTS rc13_leave_roles(
    guild INTEGER NOT NULL, member INTEGER NOT NULL, role INTEGER NOT NULL,
    PRIMARY KEY(guild,member,role));
CREATE TABLE IF NOT EXISTS rc13_leave_dm(
    event INTEGER PRIMARY KEY REFERENCES rc13_leave_history(id), state TEXT NOT NULL DEFAULT 'pending',
    message INTEGER);
"""
DEFAULTS = {"minimum": 1, "maximum": 30, "approval": True, "pause": True,
            "excuse": True, "extend": True, "early": True, "notify": True, "channel": 0, "role": 0}


def leave_policy(db, guild):
    row = db.execute("SELECT data FROM rc13_leave_settings WHERE guild=?", (guild,)).fetchone()
    return DEFAULTS | (json.loads(row[0]) if row else {})


def day_window(zone, first, last):
    try:
        first, last = date.fromisoformat(first), date.fromisoformat(last)
        tz = ZoneInfo(zone)
        start = datetime.combine(first, midnight.min, tz)
        end = datetime.combine(last + timedelta(days=1), midnight.min, tz)
    except (ValueError, TypeError, OverflowError) as error:
        raise ValueError("Укажите даты в формате ГГГГ-ММ-ДД.") from error
    if last < first:
        raise ValueError("Дата окончания раньше даты начала.")
    return int(start.timestamp()), int(end.timestamp()), (last - first).days + 1


def pause_spans(db, guild, member, anchor, now):
    if db is None:
        return []
    return db.execute("""SELECT MAX(starts,?),ends FROM rc13_leave
        WHERE guild=? AND member=? AND pause=1 AND state IN ('approved','completed')
          AND starts<=? AND ends>? ORDER BY starts""", (anchor, guild, member, now, anchor)).fetchall()


def promotion_clock(db, guild, member, anchor, now, duration):
    spans = pause_spans(db, guild, member, anchor, now)
    elapsed = now - anchor - sum(max(0, min(end, now) - start) for start, end in spans)
    start_tick = elapsed // duration * duration

    def wall_time(tick, *, deadline=False):
        wall = anchor + tick
        for start, end in spans:
            if start < wall or (deadline and start == wall):
                wall += end - start
        return wall

    return (wall_time(start_tick), wall_time(start_tick + duration, deadline=True),
            any(start <= now < end for start, end in spans), duration - (elapsed - start_tick))


class LeaveData:
    def migrate_leave(self):
        with self.db() as db:
            db.executescript(SCHEMA)

    def leave_policy(self, guild):
        with self.db() as db:
            return leave_policy(db, guild)

    def save_leave_policy(self, guild, actor, options, *, expected=None):
        if not isinstance(options, dict) or not options:
            raise ValueError("Выберите изменённые правила отпуска.")
        if set(options) - DEFAULTS.keys():
            raise ValueError("Неизвестная настройка отпуска.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            current = leave_policy(db, guild)
            checked = set(options)
            if checked.intersection({"minimum", "maximum"}):
                checked.update(("minimum", "maximum"))
            if expected is None:
                # Legacy single-purpose commands, including publication of the panel.
                if DEFAULTS.keys() - {"channel"} <= options.keys():
                    raise ValueError("Обновите клиент и заново откройте правила отпуска.")
            elif not isinstance(expected, dict) or any(
                    key not in expected or type(expected[key]) is not type(current[key])
                    or expected[key] != current[key] for key in checked):
                raise ValueError("Правила уже изменены. Сравните настройки с актуальными и повторите запись.")
            config = current | options
            low, high, channel, role = (config[key] for key in ("minimum", "maximum", "channel", "role"))
            if (any(type(item) is not int for item in (low, high, channel, role))
                    or not 1 <= low <= high <= 365 or not 0 <= channel < 2**63 or not 0 <= role < 2**63 or role == guild
                    or any(type(config[key]) is not bool for key in ("approval", "pause", "excuse", "extend", "early", "notify"))):
                raise ValueError("Проверьте сроки и параметры отпуска.")
            db.execute("INSERT OR REPLACE INTO rc13_leave_settings VALUES(?,?)", (guild, json.dumps(config)))
            self._rc11_audit(db, guild, "administration", actor, None, "Настройки отпуска изменены")
        confirmed = self.leave_policy(guild)
        if confirmed != config:
            raise ValueError("После записи правила изменились. Обновите данные и проверьте результат.")
        return confirmed

    @staticmethod
    def _leave_audit(db, number, actor, now, action, detail="", *, notify=False):
        event = db.execute("INSERT INTO rc13_leave_history(request,actor,stamp,action,detail) VALUES(?,?,?,?,?)",
                           (number, actor, now, action, detail)).lastrowid
        if notify:
            db.execute("INSERT INTO rc13_leave_dm(event) VALUES(?)", (event,))


    @staticmethod
    def _leave_overlap(db, guild, member, starts, ends, skip=0):
        if db.execute("""SELECT 1 FROM rc13_leave WHERE guild=? AND member=? AND id<>?
            AND state IN ('pending','approved','completed') AND starts<? AND ends>?""",
                      (guild, member, skip, ends, starts)).fetchone():
            raise ValueError("На эти даты уже есть заявка или отпуск.")

    def leave_submit(self, guild, member, first, last, reason, *, now=None):
        now = int(time.time()) if now is None else now
        zone = self.settings(guild)["zone"]
        starts, ends, days = day_window(zone, first, last)
        reason = clean_text(reason, 400, "Причина")
        today = datetime.fromtimestamp(now, ZoneInfo(zone)).date()
        if date.fromisoformat(first) < today or ends <= now:
            raise ValueError("Отпуск задним числом запрещён.")
        starts = max(starts, now)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            policy = leave_policy(db, guild)
            if not policy["minimum"] <= days <= policy["maximum"]:
                raise ValueError("Продолжительность вне настроенного диапазона.")
            self._leave_overlap(db, guild, member, starts, ends)
            state = "pending" if policy["approval"] else "approved"
            number = db.execute("""INSERT INTO rc13_leave(guild,member,starts,ends,days,reason,state,pause,excuse,created)
                VALUES(?,?,?,?,?,?,?,?,?,?)""", (guild, member, starts, ends, days, reason, state,
                                               policy["pause"], policy["excuse"], now)).lastrowid
            self._leave_audit(db, number, member, now, "submitted")
            if state == "approved":
                self._leave_audit(db, number, None, now, "approve", notify=policy["notify"])
            return number

    def leave_action(self, guild, number, actor, action, revision, reason="", *,
                     staff=False, end_date=None, now=None):
        now = int(time.time()) if now is None else now
        zone = self.settings(guild)["zone"]
        reason = clean_text(reason, 400, "Причина", minimum=int(action in ("reject", "approve")))
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM rc13_leave WHERE guild=? AND id=?", (guild, number)).fetchone()
            if row is None or row["revision"] != revision or row["ends"] <= now:
                raise ValueError("Заявка недоступна или изменилась. Обновите список.")
            policy = leave_policy(db, guild)
            starts, ends, days, state = (row[key] for key in ("starts", "ends", "days", "state"))
            own = actor == row["member"]
            if action in ("approve", "reject") and staff and not own and state == "pending":
                starts, state = (max(starts, now), "approved") if action == "approve" else (starts, "rejected")
            elif action == "finish" and (staff or own and policy["early"]) and state == "approved":
                state, ends = ("completed", now) if starts < now else ("cancelled", ends)
            elif action == "cancel" and own and state == "pending":
                state = "cancelled"
            elif action == "extend" and (staff or own and policy["extend"] and not policy["approval"]) and state == "approved":
                _, new_end, added = day_window(zone, datetime.fromtimestamp(ends, ZoneInfo(zone)).date().isoformat(), end_date)
                days += added
                if new_end <= ends or days > policy["maximum"]:
                    raise ValueError("Выберите более позднюю дату в пределах максимального срока.")
                ends = new_end
                self._leave_overlap(db, guild, row["member"], starts, ends, number)
            else:
                raise ValueError("Действие недоступно для этой заявки.")
            db.execute("""UPDATE rc13_leave SET starts=?,ends=?,days=?,state=?,revision=revision+1,
                decision=? WHERE id=?""", (starts, ends, days, state, reason or row["decision"], number))
            self._leave_audit(db, number, actor, now, action, reason,
                              notify=policy["notify"] and action in ("approve", "reject", "extend", "finish"))

        receipt = self.leave_receipt(guild, number, row["member"])
        if receipt["revision"] != revision + 1 or receipt["state"] != state:
            raise ValueError("Заявка изменилась после записи. Проверьте обновлённую версию.")

    def leave_expire(self, guild, now=None):
        now = int(time.time()) if now is None else now
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            policy = leave_policy(db, guild)
            started = db.execute("""SELECT id,starts FROM rc13_leave l WHERE guild=? AND state='approved'
                AND starts<=? AND ends>? AND NOT EXISTS(SELECT 1 FROM rc13_leave_history h
                WHERE h.request=l.id AND h.action='started')""", (guild, now, now)).fetchall()
            for row in started:
                self._leave_audit(db, row["id"], None, row["starts"], "started", notify=policy["notify"])
            rows = db.execute("""UPDATE rc13_leave SET state=CASE state WHEN 'approved' THEN 'completed' ELSE 'cancelled' END,
                revision=revision+1 WHERE guild=? AND ends<=? AND state IN ('approved','pending')
                RETURNING id,ends,state""", (guild, now)).fetchall()
            for row in rows:
                self._leave_audit(db, row["id"], None, row["ends"], row["state"],
                                  notify=policy["notify"] and row["state"] == "completed")
            return len(rows)

    def leave_receipt(self, guild, number, member):
        with self.db() as db:
            row = db.execute("""SELECT id, member, days, state, revision FROM rc13_leave
                WHERE guild=? AND id=? AND member=?""", (guild, number, member)).fetchone()
            if row is None:
                raise ValueError("Заявка после записи не найдена. Обновите список.")
            return dict(row)

    def leave_rows(self, guild, member=None, *, now=None):
        now = int(time.time()) if now is None else now
        self.leave_expire(guild, now)
        with self.db() as db:
            return [dict(row) for row in db.execute("""SELECT *,
                CASE WHEN state='approved' THEN CASE WHEN starts>? THEN 'scheduled' ELSE 'active' END ELSE state END status
                FROM rc13_leave WHERE guild=? AND (? IS NULL OR member=?)
                ORDER BY state='pending' DESC,id DESC LIMIT 50""", (now, guild, member, member))]


    def leave_dm_pending(self, guild):
        with self.db() as db:
            return [dict(row) for row in db.execute("""SELECT h.id,h.action,h.stamp,h.detail,
                l.id AS request,l.member,l.starts,l.ends FROM rc13_leave_dm d
                JOIN rc13_leave_history h ON h.id=d.event JOIN rc13_leave l ON l.id=h.request
                WHERE l.guild=? AND d.state='pending' ORDER BY h.id LIMIT 20""", (guild,))]

    def leave_dm_transition(self, guild, event, before, state, message=None):
        with self.db() as db:
            return bool(db.execute("""UPDATE rc13_leave_dm SET state=?,message=? WHERE event=? AND state=?
                AND EXISTS(SELECT 1 FROM rc13_leave_history h JOIN rc13_leave l ON l.id=h.request
                WHERE h.id=rc13_leave_dm.event AND l.guild=?)""", (state, message, event, before, guild)).rowcount)


    def leave_role_state(self, guild, now):
        with self.db() as db:
            active = {row[0] for row in db.execute("""SELECT DISTINCT member FROM rc13_leave
                WHERE guild=? AND state='approved' AND starts<=? AND ends>?""", (guild, now, now))}
            managed = {tuple(row) for row in db.execute(
                "SELECT member,role FROM rc13_leave_roles WHERE guild=?", (guild,))}
            return active, managed

    def leave_role_track(self, guild, member, role, managed):
        with self.db() as db:
            if managed:
                db.execute("INSERT OR IGNORE INTO rc13_leave_roles VALUES(?,?,?)", (guild, member, role))
            else:
                db.execute("DELETE FROM rc13_leave_roles WHERE guild=? AND member=? AND role=?", (guild, member, role))
