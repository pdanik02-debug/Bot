import json
import time
from pathlib import Path

SCHEMA = [
    """CREATE TABLE registration_config(
        event INTEGER PRIMARY KEY REFERENCES events, capacity INTEGER NOT NULL DEFAULT 30,
        closes INTEGER, closed INTEGER NOT NULL DEFAULT 0, roles TEXT NOT NULL DEFAULT '[]',
        priority_roles TEXT NOT NULL DEFAULT '[]', priority_slots INTEGER NOT NULL DEFAULT 0,
        voice INTEGER NOT NULL DEFAULT 0, check_before INTEGER NOT NULL DEFAULT 15,
        check_after INTEGER NOT NULL DEFAULT 60, voice_minutes INTEGER NOT NULL DEFAULT 0)""",
    """CREATE TABLE signups(
        id INTEGER PRIMARY KEY AUTOINCREMENT, event INTEGER NOT NULL REFERENCES events,
        member INTEGER NOT NULL, reserved INTEGER NOT NULL, priority INTEGER NOT NULL,
        UNIQUE(event,member))""",
    """CREATE TABLE checkins(
        event INTEGER REFERENCES events, member INTEGER, method TEXT, stamp INTEGER,
        PRIMARY KEY(event,member,method))""",
    """CREATE TABLE action_log(
        id INTEGER PRIMARY KEY, guild INTEGER, event INTEGER, actor INTEGER,
        action TEXT, stamp INTEGER)""",
    """CREATE TABLE panels(guild INTEGER PRIMARY KEY, channel INTEGER, message INTEGER)""",
    """CREATE TABLE event_moderators(event INTEGER REFERENCES events, member INTEGER,
        PRIMARY KEY(event,member))""",
    """CREATE TABLE profiles(guild INTEGER, member INTEGER, nickname TEXT, static_id TEXT,
        PRIMARY KEY(guild,member))""",
    """CREATE TABLE templates(guild INTEGER, name TEXT, data TEXT, PRIMARY KEY(guild,name))""",
    """CREATE TABLE notification_queue(id INTEGER PRIMARY KEY, event INTEGER REFERENCES events,
        member INTEGER, kind TEXT, discord_sent INTEGER DEFAULT 0, telegram_sent INTEGER DEFAULT 0)""",
    """CREATE TABLE telegram_cards(event INTEGER REFERENCES events, chat INTEGER, message INTEGER,
        PRIMARY KEY(event,chat))""",
    """CREATE TABLE weekly_reports(guild INTEGER, week TEXT, PRIMARY KEY(guild,week))""",
]


class Registration:
    def migrate(self):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version in (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19):
                return
            if version != 0:
                raise RuntimeError("Неподдерживаемая версия базы данных.")
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='events'").fetchone():
                # A separate reader sees the pre-migration snapshot while this writer holds the lock.
                path = Path(self.path)
                backup = path.with_name(f"{path.name}.pre-garpi-{time.time_ns()}.sqlite3")
                self.backup(backup)
            for statement in SCHEMA:
                db.execute(statement)
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='events'").fetchone():
                db.execute("""
                    INSERT INTO registration_config(event,capacity,closed)
                    SELECT e.id, MAX(30, (SELECT COUNT(*) FROM replies p WHERE p.event=e.id
                                         AND p.status IN ('yes','late'))), e.state<>'active' FROM events e
                """)
                db.execute("""
                    INSERT INTO signups(event,member,reserved,priority)
                    SELECT event,member,0,0 FROM replies WHERE status IN ('yes','late') ORDER BY member
                """)
            db.execute("PRAGMA user_version=2")

    def registration(self, event):
        with self.db() as db:
            row = db.execute("SELECT * FROM registration_config WHERE event=?", (event,)).fetchone()
            extras = db.execute("SELECT options FROM registration_extras WHERE event=?", (event,)).fetchone()
        return (dict(row) | {key: json.loads(row[key]) for key in ("roles", "priority_roles")} |
                (json.loads(extras[0]) if extras else {}))

    def lineup(self, event):
        return self.event_detail(event)

    def set_registration(self, event, actor, *, capacity, closes=None, roles=(), priority_roles=(),
                         priority_slots=0, voice=0, check_before=15, check_after=60, voice_minutes=0,
                         confirm=False, extras=None):
        if not 1 <= capacity <= 500 or not 0 <= priority_slots <= capacity:
            raise ValueError("Допустимо 1–500 мест. Приоритетных мест не больше общего лимита.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._active(db, event)
            modern=self._registration_options(db,event).get("rc4_finish_minutes") in (5,10)
            if closes is not None and closes > row["starts"]:
                raise ValueError("Закрытие записи должно быть не позже начала сбора.")
            slots = db.execute("SELECT member FROM signups WHERE event=? AND reserved=0 ORDER BY id",
                               (event,)).fetchall()
            if len(slots)>capacity and modern and row["event_type"]=="regular":
                raise ValueError("Сначала сократите состав до нового лимита.")
            if len(slots) > capacity and not confirm:
                raise ValueError("Подтвердите перенос игроков сверх нового лимита в резерв.")
            marked = db.execute("""SELECT COUNT(*) FROM signups s JOIN checkins c USING(event,member)
                 WHERE s.event=? AND s.reserved=0 AND c.method='attendance'
                   AND NOT EXISTS(SELECT 1 FROM attendance_removals a WHERE a.event=s.event AND a.member=s.member)
                 """, (event,)).fetchone()[0]
            if capacity < marked:
                raise ValueError("Лимит не может быть меньше числа отметившихся участников.")
            db.execute("""
                UPDATE registration_config SET capacity=?,closes=?,roles=?,priority_roles=?,
                priority_slots=?,voice=?,check_before=?,check_after=?,voice_minutes=? WHERE event=?
            """, (capacity, closes, json.dumps(list(roles)), json.dumps(list(priority_roles)),
                  priority_slots, voice, check_before, check_after, voice_minutes, event))
            if extras is not None:
                current = db.execute("SELECT options FROM registration_extras WHERE event=?", (event,)).fetchone()
                saved = json.loads(current[0]) if current else {}
                fields = dict(extras)
                fields.pop("auto_finish_due", None)
                for key in ("auto_finish_due","rc4_finish_minutes","rc5_event"):
                    if key in saved and (key=="auto_finish_due" or key not in fields):
                        fields[key]=saved[key]
                db.execute("INSERT OR REPLACE INTO registration_extras VALUES(?,?)",
                           (event, json.dumps(fields)))
            self._rebalance(db, row, actor)
            self._log(db, row["guild"], event, actor, f"Изменены параметры регистрации · мест: {capacity}")

    @staticmethod
    def _active(db, event):
        row = db.execute("SELECT * FROM events WHERE id=? AND state='active'", (event,)).fetchone()
        if row is None:
            raise ValueError("Сбор закрыт или не найден.")
        if db.execute("SELECT 1 FROM guild_registry WHERE guild=? AND disabled=1", (row["guild"],)).fetchone():
            raise ValueError("Сервер отключён.")
        return row

    @staticmethod
    def _queue(db, event, member, kind):
        db.execute("INSERT INTO notification_queue(event,member,kind) VALUES(?,?,?)",
                   (event, member, kind))

    @staticmethod
    def _log(db, guild, event, actor, action):
        db.execute("INSERT INTO action_log(guild,event,actor,action,stamp) VALUES(?,?,?,?,?)",
                   (guild, event, actor, action, int(time.time())))

    def save_rank_priorities(self, guild, enabled, roles, actor=None, *, capt=False):
        roles = list(dict.fromkeys(int(role) for role in roles if int(role) > 0))
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT data FROM settings WHERE guild=?", (guild,)).fetchone()
            data = json.loads(row[0]) if row else {}
            key = "capt_priorities" if capt else "rank_priorities"
            data.update({key: roles,key+"_enabled": bool(enabled)})
            db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (guild, json.dumps(data)))
            self._log(db, guild, None, actor, "Изменены приоритеты рангов")
            events = db.execute("SELECT * FROM events WHERE guild=? AND state='active'", (guild,)).fetchall()
            for event in events:
                self._rebalance(db, event, actor)
            return [event["id"] for event in events]

    def sync_signup_roles(self, guild, members, removed_role=None):
        roles = {member: json.dumps(sorted(ids)) for member, ids in members.items()}
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            events = db.execute("SELECT * FROM events WHERE guild=? AND state='active'", (guild,)).fetchall()
            changed = []
            for event in events:
                updates = []
                for row in db.execute("SELECT id,member,role_ids FROM signups WHERE event=?", (event["id"],)):
                    current = roles.get(row["member"], row["role_ids"])
                    if removed_role is not None and removed_role in json.loads(current):
                        current = json.dumps([role for role in json.loads(current) if role != removed_role])
                    if current != row["role_ids"]:
                        updates.append((current, row["id"]))
                if updates:
                    db.executemany("UPDATE signups SET role_ids=? WHERE id=?", updates)
                    self._rebalance(db, event)
                    changed.append(event["id"])
            return changed

    def _rebalance(self, db, event, actor=None, *, replace=False, now=None):
        number, guild = event["id"], event["guild"]
        capacity = db.execute("SELECT capacity FROM registration_config WHERE event=?", (number,)).fetchone()[0]
        row = db.execute("SELECT data FROM settings WHERE guild=?", (guild,)).fetchone()
        settings = json.loads(row[0]) if row else {}
        key_name = "capt_priorities" if event["event_type"]=="capt" else "rank_priorities"
        extras=db.execute("SELECT options FROM registration_extras WHERE event=?",(number,)).fetchone()
        policy=json.loads(extras[0]) if extras else {}
        ordered = settings.get(key_name, []) if policy.get("priority_enabled",settings.get(key_name+"_enabled")) else []
        order = {role: position for position, role in enumerate(ordered)}
        players = db.execute("""SELECT s.*, EXISTS(SELECT 1 FROM checkins c WHERE c.event=s.event
                             AND c.member=s.member AND c.method IN ('ready','self')) AS ready,
                             EXISTS(SELECT 1 FROM checkins c WHERE c.event=s.event AND c.member=s.member
                               AND c.method='attendance' AND NOT EXISTS(SELECT 1 FROM attendance_removals a
                               WHERE a.event=s.event AND a.member=s.member)) AS marked
                             FROM signups s WHERE event=? ORDER BY id""", (number,)).fetchall()
        main = [player for player in players if not player["reserved"]]
        released = {item[0] for item in db.execute(
            "SELECT member FROM replacement_offers WHERE event=? AND state='released'", (number,))}
        reserve = [player for player in players if player["reserved"] and player["ready"]
                   and player["member"] not in released]

        def key(player):
            priority = min((order.get(role, len(order)) for role in json.loads(player["role_ids"])),
                           default=len(order))
            return priority, player["registered_at"] or 0, player["id"]

        demoted = sorted(main, key=lambda player: not player["marked"])[capacity:]
        main = [player for player in main if player not in demoted]
        vacancies = capacity - len(main)
        swapped = []
        if replace:
            unmarked = sorted((player for player in main if not player["marked"]), key=key, reverse=True)
            swapped = unmarked[:max(0, len(reserve) - vacancies)]
            db.executemany("DELETE FROM checkins WHERE event=? AND member=? AND method IN ('ready','self')",
                           ((number, player["member"]) for player in swapped))
            db.executemany("INSERT OR REPLACE INTO replacement_offers VALUES(?,?,?,'released')",
                           ((number, player["member"], now) for player in swapped))
        demoted.extend(swapped)
        promoted = sorted(reserve, key=key)[:vacancies + len(swapped)]
        for player in (*promoted, *demoted):
            reserved = player in demoted
            db.execute("UPDATE signups SET reserved=? WHERE id=?", (reserved, player["id"]))
            self._queue(db, number, player["member"], "reserve" if reserved else "promoted")
            if not reserved:
                db.execute("UPDATE replacement_offers SET state='accepted' WHERE event=? AND member=? AND state='pending'",
                           (number, player["member"]))
            reason = ("проверка за пять минут" if player in swapped else "уменьшение лимита"
                      if reserved else "готовность, ранг и порядок записи")
            target = "в резерв" if reserved else "в основной состав"
            name = db.execute("SELECT name FROM members WHERE guild=? AND member=?",
                              (guild, player["member"])).fetchone()
            who = name[0] if name else str(player["member"])
            self._log(db, guild, number, actor, f"{who} перемещён {target} · {reason}")
        return bool(promoted or demoted)

    @staticmethod
    def _registration_options(db,event):
        saved=db.execute("SELECT options FROM registration_extras WHERE event=?",(event,)).fetchone()
        return json.loads(saved[0]) if saved else {}

    @staticmethod
    def _record_self_signup(db,event,member,now):
        db.execute("DELETE FROM attendance_removals WHERE event=? AND member=?",(event,member))
        db.execute("INSERT OR IGNORE INTO checkins VALUES(?,?,'attendance',?)",(event,member,now))

    def signup(self, event, member, name, roles, now=None, *, added_by=None):
        now = int(time.time()) if now is None else now
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._active(db, event)
            config = db.execute("SELECT * FROM registration_config WHERE event=?", (event,)).fetchone()
            options=self._registration_options(db,event)
            modern=options.get("rc4_finish_minutes") in (5,10)
            regular=modern and row["event_type"]=="regular"
            if regular and (config["closed"] or now>=min(row["starts"],config["closes"] or row["starts"])):
                raise ValueError("Регистрация закрыта.")
            allowed = json.loads(config["roles"])
            if (added_by is None or modern) and allowed and not set(allowed).intersection(roles):
                raise ValueError("Ваши роли не дают права записаться на этот сбор.")
            previous = db.execute("SELECT reserved FROM signups WHERE event=? AND member=?",
                                  (event, member)).fetchone()
            if previous:
                if regular and not previous["reserved"]:
                    self._record_self_signup(db,event,member,now)
                self._rebalance(db, row, member)
                return bool(db.execute("SELECT reserved FROM signups WHERE event=? AND member=?", (event, member)).fetchone()[0])
            if (modern or added_by is None) and (config["closed"] or not regular and
                    now >= min(row["starts"],config["closes"] or row["starts"])):
                raise ValueError("Регистрация закрыта.")
            reserved = db.execute("SELECT count(*) FROM signups WHERE event=? AND reserved=0",
                                  (event,)).fetchone()[0] >= config["capacity"]
            if regular and reserved:
                raise ValueError("В составе нет свободных мест.")
            main_full = reserved
            displaced = None
            if main_full and row["event_type"] == "capt":
                record = db.execute("SELECT data FROM settings WHERE guild=?",(row["guild"],)).fetchone()
                settings = json.loads(record[0]) if record else {}
                extras=db.execute("SELECT options FROM registration_extras WHERE event=?",(event,)).fetchone()
                policy=json.loads(extras[0]) if extras else {}
                if policy.get("priority_enabled",settings.get("capt_priorities_enabled")):
                    order={role:i for i,role in enumerate(settings.get("capt_priorities",[]))}
                    def rank(ids):
                        return min((order.get(role,len(order)) for role in ids),default=len(order))
                    main=db.execute("SELECT * FROM signups WHERE event=? AND reserved=0",(event,)).fetchall()
                    if main:
                        lowest=max(main,key=lambda player:(rank(json.loads(player["role_ids"])),player["id"]))
                        marked=db.execute("SELECT 1 FROM checkins WHERE event=? AND member=? AND method='attendance'",
                                          (event,lowest["member"])).fetchone()
                        limit=policy.get("reserve_limit")
                        reserve_count=db.execute("SELECT COUNT(*) FROM signups WHERE event=? AND reserved=1",(event,)).fetchone()[0]
                        if not marked and (limit is None or reserve_count<limit) and rank(roles)<rank(json.loads(lowest["role_ids"])):
                            displaced=lowest
                            reserved=False
            if reserved:
                entry = db.execute("SELECT options FROM registration_extras WHERE event=?", (event,)).fetchone()
                limit = json.loads(entry[0]).get("reserve_limit") if entry else None
                if limit is not None and db.execute(
                        "SELECT count(*) FROM signups WHERE event=? AND reserved=1", (event,)).fetchone()[0] >= limit:
                    raise ValueError("Основной состав и резерв заполнены.")
            if displaced:
                db.execute("UPDATE signups SET reserved=1 WHERE id=?",(displaced["id"],))
                self._queue(db, event, displaced["member"], "reserve")
                self._log(db,row["guild"],event,member,f"Капт · по приоритету в резерв переведён {displaced['member']}")
            db.execute("INSERT INTO signups(event,member,reserved,priority,role_ids,registered_at) VALUES(?,?,?,0,?,?)",
                       (event, member, reserved, json.dumps(sorted(set(roles))), now))
            db.execute("INSERT OR REPLACE INTO members VALUES(?,?,?)", (row["guild"], member, name))
            db.execute("INSERT OR IGNORE INTO roster VALUES(?,?)", (event, member))
            db.execute("INSERT OR IGNORE INTO event_member_roles VALUES(?,?,?)",
                       (event, member, json.dumps(sorted(set(roles)))))
            action = "Запись в резерв" if reserved else "Запись на сбор"
            self._log(db, row["guild"], event, added_by or member,
                      f"{action} вручную · {member}" if added_by is not None else action)
            if regular:
                self._record_self_signup(db,event,member,now)
            if added_by is not None:
                from .attendance_scope import enroll_late
                enroll_late(db, event, member, json.dumps(sorted(set(roles))))
            self._rebalance(db, row, added_by or member)
            return bool(db.execute("SELECT reserved FROM signups WHERE event=? AND member=?", (event, member)).fetchone()[0])

    def leave(self, event, member, actor=None):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._active(db, event)
            regular=row["event_type"]=="regular" and self._registration_options(db,event).get("rc4_finish_minutes") in (5,10)
            if regular and actor is None:
                config=db.execute("SELECT closed,closes FROM registration_config WHERE event=?",(event,)).fetchone()
                if config["closed"] or time.time()>=min(row["starts"],config["closes"] or row["starts"]):
                    raise ValueError("Регистрация закрыта.")
            deleted = db.execute("DELETE FROM signups WHERE event=? AND member=? RETURNING reserved",
                                 (event, member)).fetchone()
            if deleted is not None:
                db.execute("DELETE FROM event_moderators WHERE event=? AND member=?", (event, member))
                db.execute("DELETE FROM checkins WHERE event=? AND member=? AND method IN ('ready','self')",
                           (event, member))
                if regular:
                    db.execute("DELETE FROM checkins WHERE event=? AND member=? AND method='attendance'",(event,member))
                if not deleted["reserved"]:
                    self._rebalance(db, row, actor or member)
                self._log(db, row["guild"], event, actor or member,
                          f"Удалён участник {member}" if actor is not None else "Выход из сбора")
            return bool(deleted)

    def ready(self, event, member, now=None):
        return self._mark_player(event, member, now, required="ready")[1]

    def checkin(self, event, member, method="self", now=None, roles=None):
        if method != "self":
            return False
        return self._mark_player(event, member, now, required="attendance")[1]

    def mark_player(self, event, member, now=None):
        return self._mark_player(event, member, now)

    def _mark_player(self, event, member, now, *, required=None):
        now = int(time.time()) if now is None else now
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._active(db, event)
            entry = db.execute("SELECT reserved FROM signups WHERE event=? AND member=?", (event, member)).fetchone()
            if not entry:
                raise ValueError("Сначала запишитесь на мероприятие.")
            method = "ready" if entry["reserved"] else "attendance"
            options=self._registration_options(db,event)
            if options.get("rc4_finish_minutes") in (5,10):
                if row["event_type"]=="regular":
                    raise ValueError("Запись на МП уже считается явкой.")
                if method=="attendance" and (now<row["starts"]-300 or now>=options.get("auto_finish_due",float("inf"))):
                    raise ValueError("Отметки доступны за пять минут до начала и до завершения капта.")
            if required and required != method:
                raise ValueError("Готовность подтверждают участники резерва." if required == "ready"
                                 else "Отметиться может только участник основного состава.")
            if method == "attendance" and db.execute(
                    "SELECT 1 FROM attendance_removals WHERE event=? AND member=?", (event, member)).fetchone():
                raise ValueError("Отметка удалена руководством.")
            if method == "ready":
                db.execute("UPDATE replacement_offers SET state='expired' WHERE event=? AND member=? AND state='released'",
                           (event, member))
            saved = db.execute("INSERT OR IGNORE INTO checkins VALUES(?,?,?,?)", (event, member, method, now)).rowcount
            if saved:
                self._log(db, row["guild"], event, member, "Участник резерва подтвердил готовность" if method == "ready"
                          else "Подтверждено фактическое посещение")
            if method == "ready":
                self._rebalance(db, row, member)
            return method, bool(saved)

    def move_player(self, event, member, actor, *, reserve):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._active(db, event)
            if row["event_type"]=="regular" and self._registration_options(db,event).get("rc4_finish_minutes") in (5,10):
                raise ValueError("У обычного МП нет резерва.")
            state = db.execute("SELECT reserved FROM signups WHERE event=? AND member=?", (event,member)).fetchone()
            if not state or state["reserved"] == reserve:
                raise ValueError("Игрок отсутствует в исходном списке.")
            if reserve:
                if db.execute("SELECT 1 FROM checkins WHERE event=? AND member=? AND method='attendance'",
                              (event,member)).fetchone():
                    raise ValueError("Отметившегося участника нельзя перевести в резерв.")
                options = db.execute("SELECT options FROM registration_extras WHERE event=?", (event,)).fetchone()
                limit = json.loads(options[0]).get("reserve_limit") if options else None
            else:
                limit = db.execute("SELECT capacity FROM registration_config WHERE event=?", (event,)).fetchone()[0]
            count = db.execute("SELECT count(*) FROM signups WHERE event=? AND reserved=?", (event,reserve)).fetchone()[0]
            if limit is not None and count >= limit:
                raise ValueError("В выбранном списке нет свободных мест.")
            db.execute("UPDATE signups SET reserved=? WHERE event=? AND member=?", (reserve,event,member))
            db.execute("UPDATE replacement_offers SET state='expired' WHERE event=? AND member=? AND state='pending'",
                       (event,member))
            target = "резерв" if reserve else "основной состав"
            self._log(db,row["guild"],event,actor,f"Участник {member} переведён в {target}")
            if reserve:
                db.execute("DELETE FROM checkins WHERE event=? AND member=? AND method IN ('ready','self')", (event,member))
            else:
                self._rebalance(db, row, actor)

    def registration_state(self, event, actor, state):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._active(db, event)
            closing = state != "open"
            config = db.execute("SELECT closed,closes FROM registration_config WHERE event=?", (event,)).fetchone()
            extras = db.execute("SELECT options FROM registration_extras WHERE event=?", (event,)).fetchone()
            options=json.loads(extras[0]) if extras else {}
            start_cap = row["starts"] if options.get("at_start") else None
            if row["event_type"]=="regular" and options.get("rc4_finish_minutes") in (5,10):
                if state == "tag":
                    raise ValueError("Для обычного сбора доступно тихое закрытие регистрации.")
                start_cap=min(row["starts"],config["closes"] or row["starts"])
            if not closing and start_cap is not None and start_cap <= int(time.time()):
                raise ValueError("Сбор уже начался.")
            if bool(config["closed"]) == closing and (closing or config["closes"] == start_cap):
                return False
            db.execute("UPDATE registration_config SET closed=?,closes=CASE WHEN ? THEN closes ELSE ? END WHERE event=?",
                       (closing, closing, start_cap, event))
            if closing:
                self._schedule_finish(db, row, int(time.time()))
            else:
                db.execute("UPDATE registration_extras SET options=json_remove(options,'$.auto_finish_due') WHERE event=?", (event,))
            if state == "tag":
                db.execute("""
                    INSERT INTO notification_queue(event,member,kind)
                    SELECT event,member,'closed' FROM signups WHERE event=?
                """, (event,))
            self._log(db, row["guild"], event, actor,
                      {"open": "Регистрация открыта", "tag": "Регистрация закрыта с уведомлением",
                       "quiet": "Регистрация закрыта бесшумно"}[state])
            return True

    @staticmethod
    def _schedule_finish(db, row, now):
        saved = db.execute("SELECT data FROM settings WHERE guild=?", (row["guild"],)).fetchone()
        settings = json.loads(saved[0]) if saved else {}
        options=Registration._registration_options(db,row["id"])
        minutes=options.get("rc4_finish_minutes")
        if minutes in (5,10) or settings.get("auto_finish_" + row["event_type"], False):
            due=now+(minutes if minutes in (5,10) else 5)*60
            db.execute("""INSERT INTO registration_extras(event,options) VALUES(?,json_object('auto_finish_due',?))
                       ON CONFLICT(event) DO UPDATE SET options=json_set(options,'$.auto_finish_due',?)""",
                       (row["id"],due,due))

    def auto_finish(self, now):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            due = db.execute("""SELECT e.id,e.guild,e.event_type FROM events e
                JOIN registration_extras x ON x.event=e.id JOIN registration_config c ON c.event=e.id
                LEFT JOIN settings s ON s.guild=e.guild LEFT JOIN guild_registry g ON g.guild=e.guild
                WHERE e.state='active' AND c.closed=1 AND COALESCE(g.disabled,0)=0
                  AND json_extract(x.options,'$.auto_finish_due')<=?
                  AND (json_extract(x.options,'$.rc4_finish_minutes') IN (5,10)
                    OR json_extract(s.data,'$.auto_finish_'||e.event_type)=1)""", (now,)).fetchall()
            finished=[]
            for row in due:
                if self._transition(db,row["id"],"completed",automatic=True):
                    self._log(db,row["guild"],row["id"],None,"Завершено по таймеру после закрытия регистрации")
                    finished.append(row["id"])
            return finished

    def auto_close(self, now):
        from .attendance_scope import freeze_scope
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            for (event,) in db.execute("""SELECT e.id FROM events e JOIN attendance_capture k ON k.event=e.id
                WHERE e.state='active' AND starts<=? AND k.state='waiting'
                AND NOT EXISTS(SELECT 1 FROM guild_registry g WHERE g.guild=e.guild AND g.disabled=1)""",
                                       (now,)).fetchall():
                freeze_scope(db, event, now)
            rows = db.execute("""SELECT e.id,e.guild,e.event_type,min(e.starts,coalesce(c.closes,e.starts)) deadline,
                json_extract(x.options,'$.rc4_finish_minutes') finish_minutes
                FROM registration_config c JOIN events e ON e.id=c.event
                LEFT JOIN registration_extras x ON x.event=e.id
                WHERE c.closed=0 AND e.state='active' AND (e.starts<=? OR c.closes<=?)
                AND NOT EXISTS(SELECT 1 FROM guild_registry g WHERE g.guild=e.guild AND g.disabled=1)
                ORDER BY e.id""", (now,now)).fetchall()
            for row in rows:
                db.execute("UPDATE registration_config SET closed=1 WHERE event=?",(row["id"],))
                timed_regular=row["event_type"]=="regular" and row["finish_minutes"] in (5,10)
                self._schedule_finish(db,row,row["deadline"] if timed_regular else now)
                self._log(db,row["guild"],row["id"],None,"Регистрация закрыта по таймеру")
            return [row["id"] for row in rows]

    def manager(self, event, member):
        with self.db() as db:
            return db.execute("""SELECT 1 FROM event_moderators m JOIN events e ON e.id=m.event
                JOIN signups s ON s.event=m.event AND s.member=m.member
                WHERE m.event=? AND m.member=? AND e.state='active'""", (event, member)).fetchone() is not None

    def moderators(self, event):
        with self.db() as db:
            return [row[0] for row in db.execute("SELECT member FROM event_moderators WHERE event=?", (event,))]

    def assign(self, event, actor, member, enabled):
        self.assign_moderators(event, actor, [member], enabled)

    def assign_moderators(self, event, actor, members, enabled):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._active(db, event)
            signed = {record[0] for record in db.execute("SELECT member FROM signups WHERE event=?", (event,))}
            if enabled and not signed.issuperset(members):
                raise ValueError("Назначать можно только участников этого сбора.")
            for member in dict.fromkeys(members):
                if enabled:
                    changed = db.execute("INSERT OR IGNORE INTO event_moderators VALUES(?,?)", (event, member)).rowcount
                else:
                    changed = db.execute("DELETE FROM event_moderators WHERE event=? AND member=?", (event, member)).rowcount
                if changed:
                    self._log(db, row["guild"], event, actor, f"Модератор {member} · {'выдан' if enabled else 'снят'}")

    def panel(self, guild, channel=None, message=None):
        with self.db() as db:
            if channel is not None:
                db.execute("INSERT OR REPLACE INTO panels VALUES(?,?,?)", (guild, channel, message))
            return db.execute("SELECT * FROM panels WHERE guild=?", (guild,)).fetchone()

    def audit(self, guild=None, event=None, actor=None, action=None):
        with self.db() as db:
            if action is not None:
                self._log(db, guild, event, actor, action)
            return db.execute("""SELECT * FROM action_log WHERE (? IS NULL OR guild=?)
                                 ORDER BY id DESC LIMIT 150""", (guild, guild)).fetchall()

    @staticmethod
    def _notify(db, event, kind, discord_sent=False):
        db.execute("""INSERT INTO notification_queue(event,member,kind,discord_sent)
                      SELECT event,member,?,? FROM signups WHERE event=?""", (kind, discord_sent, event))

    def notify(self, event, kind, *, discord_sent=False):
        with self.db() as db:
            self._notify(db, event, kind, discord_sent)

    def notify_private_reminder(self, event, slot):
        with self.db() as db:
            db.execute("""INSERT INTO notification_queue(event,member,kind,telegram_sent)
                          SELECT s.event,s.member,?,1 FROM signups s JOIN events e ON e.id=s.event
                          WHERE s.event=? AND e.state='active'""", (f"private:{slot}", event))

    def notify_announcement(self, event):
        with self.db() as db:
            db.execute("""INSERT INTO notification_queue(event,member,kind,discord_sent)
                          SELECT ?,l.discord,'announcement',1 FROM links l
                          JOIN roster r ON r.member=l.discord AND r.event=?""", (event, event))

    def notifications(self, platform):
        column = {"discord": "discord_sent", "telegram": "telegram_sent"}[platform]
        with self.db() as db:
            return db.execute(f"""
                UPDATE notification_queue SET {column}=1 WHERE id IN (
                    SELECT q.id FROM notification_queue q JOIN events e ON e.id=q.event
                    LEFT JOIN guild_registry g ON e.guild=g.guild
                    LEFT JOIN hidden_events h ON h.event=e.id
                    WHERE q.{column}=0 AND COALESCE(g.disabled,0)=0 AND h.event IS NULL
                    ORDER BY q.id LIMIT 30
                ) RETURNING id,event,member,kind
            """).fetchall()

    def linked(self, *, telegram=None, discord=None):
        with self.db() as db:
            return db.execute("SELECT * FROM links WHERE telegram=? OR discord=?", (telegram, discord)).fetchone()

    def links(self):
        with self.db() as db:
            return db.execute("SELECT * FROM links").fetchall()

    def cards(self, event, chat=None, message=None):
        with self.db() as db:
            if chat is not None:
                db.execute("INSERT OR REPLACE INTO telegram_cards VALUES(?,?,?)", (event, chat, message))
            return db.execute("SELECT * FROM telegram_cards WHERE event=?", (event,)).fetchall()

    def profile(self, guild, member, nickname=None, static_id=None):
        with self.db() as db:
            if nickname is not None:
                db.execute("INSERT OR REPLACE INTO profiles VALUES(?,?,?,?)", (guild, member, nickname, static_id))
            return db.execute("SELECT * FROM profiles WHERE guild=? AND member=?", (guild, member)).fetchone()

    def template(self, guild, name=None, data=None, *, delete=False):
        with self.db() as db:
            if delete:
                db.execute("DELETE FROM templates WHERE guild=? AND name=?", (guild, name))
            elif data is not None:
                db.execute("INSERT OR REPLACE INTO templates VALUES(?,?,?)", (guild, name, json.dumps(data)))
            return {row["name"]: json.loads(row["data"]) for row in db.execute(
                "SELECT name,data FROM templates WHERE guild=? AND (? IS NULL OR name=?)", (guild, name, name))}

    def sync_members(self, guild, members):
        with self.db() as db:
            db.executemany("INSERT OR REPLACE INTO members VALUES(?,?,?)",
                           ((guild, member, name) for member, name in members))

    def player_rankings(self, guild=None, since=None, until=None):
        with self.db() as db:
            return db.execute("""
                SELECT r.member,COALESCE(m.name,CAST(r.member AS TEXT)) AS name,
                    COUNT(*) AS eligible,SUM(r.present) AS present,
                    CAST(SUM(r.present) AS REAL)/COUNT(*) AS rate
                FROM participation r JOIN rc6_visible_events e ON e.id=r.event
                LEFT JOIN members m ON m.guild=e.guild AND m.member=r.member
                WHERE e.state='completed' AND (? IS NULL OR e.guild=?)
                    AND NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=e.id)
                    AND (? IS NULL OR COALESCE(e.completed_at,e.starts)>=?) AND (? IS NULL OR COALESCE(e.completed_at,e.starts)<=?)
                GROUP BY r.member ORDER BY rate DESC,present DESC,r.member
            """, (guild, guild, since, since, until, until)).fetchall()

    def analytics(self, guild=None, since=None, until=None, *, role=None, projection=None, member=None):
        with self.db() as db:
            exclusions = {(row["subject"],row["member"],row["category"]) for row in db.execute(
                "SELECT subject,member,category FROM rc5_stat_exclusions WHERE guild=? AND category IN ('regular','capt','callers')",
                (guild,))}
        return [row for row in reversed(self.event_cards(guild, role=role))
                if (not row["statistics_reset"] if projection!="callers" else not row["legacy_statistics_reset"])
                and (row["id"],0,projection) not in exclusions
                and (row["id"],row["organizer"] if projection=="callers" else member,projection or row["event_type"]) not in exclusions
                and (since is None or (row["completed_at"] or row["starts"]) >= since)
                and (until is None or (row["completed_at"] or row["starts"]) <= until)]

    def weekly_claim(self, guild, week):
        with self.db() as db:
            return bool(db.execute("INSERT OR IGNORE INTO weekly_reports VALUES(?,?)", (guild, week)).rowcount)
