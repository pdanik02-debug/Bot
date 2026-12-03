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
            if version in (2, 3, 4, 5, 6, 7):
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
        with self.db() as db:
            return db.execute("SELECT * FROM signups WHERE event=? ORDER BY reserved,id", (event,)).fetchall()

    def set_registration(self, event, actor, *, capacity, closes=None, roles=(), priority_roles=(),
                         priority_slots=0, voice=0, check_before=15, check_after=60, voice_minutes=0,
                         confirm=False, extras=None):
        if not 1 <= capacity <= 500 or not 0 <= priority_slots <= capacity:
            raise ValueError("Допустимо 1–500 мест. Приоритетных мест не больше общего лимита.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._active(db, event)
            if closes is not None and closes > row["starts"]:
                raise ValueError("Закрытие записи должно быть не позже начала сбора.")
            slots = db.execute("SELECT member FROM signups WHERE event=? AND reserved=0 ORDER BY id",
                               (event,)).fetchall()
            if len(slots) > capacity and not confirm:
                raise ValueError("Подтвердите перенос игроков сверх нового лимита в резерв.")
            db.execute("""
                UPDATE registration_config SET capacity=?,closes=?,roles=?,priority_roles=?,
                priority_slots=?,voice=?,check_before=?,check_after=?,voice_minutes=? WHERE event=?
            """, (capacity, closes, json.dumps(list(roles)), json.dumps(list(priority_roles)),
                  priority_slots, voice, check_before, check_after, voice_minutes, event))
            if extras is not None:
                db.execute("INSERT OR REPLACE INTO registration_extras VALUES(?,?)",
                           (event, json.dumps(extras)))
            for player in slots[capacity:]:
                db.execute("UPDATE signups SET reserved=1 WHERE event=? AND member=?", (event, player[0]))
                self._queue(db, event, player[0], "reserve")
            self._promote(db, event)
            self._log(db, row["guild"], event, actor, "Изменены параметры регистрации")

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

    @staticmethod
    def _room(db, config, priority):
        total, ordinary = db.execute("""
            SELECT COUNT(*), COALESCE(SUM(priority=0),0) FROM signups
            WHERE event=? AND reserved=0
        """, (config["event"],)).fetchone()
        return total < config["capacity"] and (
            priority or ordinary < config["capacity"] - config["priority_slots"])

    def _promote(self, db, event):
        config = db.execute("SELECT * FROM registration_config WHERE event=?", (event,)).fetchone()
        for candidate in db.execute("SELECT * FROM signups WHERE event=? AND reserved=1 ORDER BY id",
                                    (event,)).fetchall():
            if self._room(db, config, candidate["priority"]):
                db.execute("UPDATE signups SET reserved=0 WHERE id=?", (candidate["id"],))
                self._queue(db, event, candidate["member"], "promoted")

    def signup(self, event, member, name, roles, now=None):
        now = int(time.time()) if now is None else now
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._active(db, event)
            config = db.execute("SELECT * FROM registration_config WHERE event=?", (event,)).fetchone()
            allowed = json.loads(config["roles"])
            if allowed and not set(allowed).intersection(roles):
                raise ValueError("Ваши роли не дают права записаться на этот сбор.")
            previous = db.execute("SELECT reserved FROM signups WHERE event=? AND member=?",
                                  (event, member)).fetchone()
            if previous:
                return bool(previous[0])
            if config["closed"] or (config["closes"] is not None and now >= config["closes"]):
                raise ValueError("Регистрация закрыта.")
            priority = bool(set(json.loads(config["priority_roles"])).intersection(roles))
            reserved = not self._room(db, config, priority)
            if reserved:
                entry = db.execute("SELECT options FROM registration_extras WHERE event=?", (event,)).fetchone()
                limit = json.loads(entry[0]).get("reserve_limit") if entry else None
                if limit is not None and db.execute(
                        "SELECT count(*) FROM signups WHERE event=? AND reserved=1", (event,)).fetchone()[0] >= limit:
                    raise ValueError("Основной состав и резерв заполнены.")
            db.execute("INSERT INTO signups(event,member,reserved,priority) VALUES(?,?,?,?)",
                       (event, member, reserved, priority))
            db.execute("INSERT OR REPLACE INTO members VALUES(?,?,?)", (row["guild"], member, name))
            db.execute("INSERT OR IGNORE INTO roster VALUES(?,?)", (event, member))
            self._log(db, row["guild"], event, member, "Запись в резерв" if reserved else "Запись на сбор")
            return reserved

    def leave(self, event, member, actor=None):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._active(db, event)
            config = db.execute("SELECT closed,closes FROM registration_config WHERE event=?", (event,)).fetchone()
            if actor is None and (config["closed"] or config["closes"] is not None and time.time() >= config["closes"]):
                raise ValueError("Регистрация закрыта. Обратитесь к организатору.")
            deleted = db.execute("DELETE FROM signups WHERE event=? AND member=?", (event, member)).rowcount
            if deleted:
                self._promote(db, event)
                self._log(db, row["guild"], event, actor or member,
                          f"Удалён участник {member}" if actor is not None else "Выход из сбора")
            return bool(deleted)

    def checkin(self, event, member, method="self", now=None):
        now = int(time.time()) if now is None else now
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._active(db, event)
            config = db.execute("SELECT * FROM registration_config WHERE event=?", (event,)).fetchone()
            if not row["starts"] - config["check_before"] * 60 <= now <= row["starts"] + max(59, config["check_after"] * 60):
                raise ValueError("Сейчас отметки не принимаются.")
            if not db.execute("SELECT 1 FROM signups WHERE event=? AND member=? AND reserved=0",
                              (event, member)).fetchone():
                raise ValueError("Отметиться может только участник основного состава.")
            saved = bool(db.execute("INSERT OR IGNORE INTO checkins VALUES(?,?,?,?)",
                                    (event, member, method, now)).rowcount)
            if saved:
                self._log(db, row["guild"], event, member, "Отметка в голосовом канале" if method == "voice" else "Отметка на сборе")
            return saved

    def registration_state(self, event, actor, state):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._active(db, event)
            closing = state != "open"
            config = db.execute("SELECT closed,closes FROM registration_config WHERE event=?", (event,)).fetchone()
            if bool(config["closed"]) == closing and (closing or config["closes"] is None):
                return False
            db.execute("UPDATE registration_config SET closed=?,closes=CASE WHEN ? THEN closes ELSE NULL END WHERE event=?",
                       (closing, closing, event))
            if state == "tag":
                db.execute("""
                    INSERT INTO notification_queue(event,member,kind)
                    SELECT event,member,'closed' FROM signups WHERE event=?
                """, (event,))
            self._log(db, row["guild"], event, actor,
                      {"open": "Регистрация открыта", "tag": "Регистрация закрыта с уведомлением",
                       "quiet": "Регистрация закрыта бесшумно"}[state])
            return True

    def auto_close(self, now):
        with self.db() as db:
            return [row[0] for row in db.execute("""
                UPDATE registration_config SET closed=1 WHERE closed=0 AND closes<=?
                AND event IN (SELECT id FROM events WHERE state='active'
                AND NOT EXISTS(SELECT 1 FROM guild_registry g WHERE g.guild=events.guild AND g.disabled=1)) RETURNING event
            """, (now,))]

    def manager(self, event, member):
        with self.db() as db:
            return db.execute("SELECT 1 FROM event_moderators WHERE event=? AND member=?",
                              (event, member)).fetchone() is not None

    def assign(self, event, actor, member, enabled):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._active(db, event)
            if enabled:
                db.execute("INSERT OR IGNORE INTO event_moderators VALUES(?,?)", (event, member))
            else:
                db.execute("DELETE FROM event_moderators WHERE event=? AND member=?", (event, member))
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
                    COUNT(*) AS eligible,COUNT(a.member) AS present,
                    CAST(COUNT(a.member) AS REAL)/COUNT(*) AS rate
                FROM roster r JOIN events e ON e.id=r.event
                LEFT JOIN members m ON m.guild=e.guild AND m.member=r.member
                LEFT JOIN attendance a ON a.event=e.id AND a.member=r.member
                WHERE e.state='completed' AND (? IS NULL OR e.guild=?)
                    AND NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=e.id)
                    AND (? IS NULL OR e.starts>=?) AND (? IS NULL OR e.starts<=?)
                GROUP BY r.member ORDER BY rate DESC,present DESC,r.member
            """, (guild, guild, since, since, until, until)).fetchall()

    def analytics(self, guild=None, since=None, until=None):
        return [row for row in reversed(self.event_cards(guild))
                if (since is None or row["starts"] >= since) and (until is None or row["starts"] <= until)]

    def weekly_claim(self, guild, week):
        with self.db() as db:
            return bool(db.execute("INSERT OR IGNORE INTO weekly_reports VALUES(?,?)", (guild, week)).rowcount)
