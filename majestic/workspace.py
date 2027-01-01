"""Desktop queries and compatibility data shared with Discord."""
import json
import time
from datetime import date, datetime, time as clock, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .discord_profiles import parse_nickname
from .multiguild import SCHEMA as GUILD_SCHEMA

DDL = (
    """CREATE TABLE IF NOT EXISTS directory_members(guild INTEGER, member INTEGER,
       name TEXT, rank TEXT, avatar TEXT, caller INTEGER, PRIMARY KEY(guild,member))""",
    """CREATE TABLE IF NOT EXISTS completed_lineup(event INTEGER REFERENCES events,
       member INTEGER, PRIMARY KEY(event,member))""",
    """CREATE TABLE IF NOT EXISTS hidden_events(event INTEGER PRIMARY KEY REFERENCES events)""",
    """CREATE TABLE IF NOT EXISTS event_pages(event INTEGER, page INTEGER, message INTEGER,
       PRIMARY KEY(event,page))""",
    """CREATE TABLE IF NOT EXISTS registration_extras(event INTEGER PRIMARY KEY REFERENCES events,
       options TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS template_tombstones(guild INTEGER, name TEXT,
       PRIMARY KEY(guild,name))""",
)

STANDARD_TEMPLATES = {
    "Капт": 30, "Война семей": 40, "Общий сбор": 60, "Экстренный сбор": 60,
    "Тренировка": 20, "Собрание руководства": 10, "Захват территории": 30,
}


def date_bounds(first: date, last: date, zone: str):
    if last < first:
        raise ValueError("Дата окончания раньше даты начала.")
    tz = ZoneInfo(zone)
    start = datetime.combine(first, clock.min, tzinfo=tz)
    end = datetime.combine(last + timedelta(days=1), clock.min, tzinfo=tz)
    return int(start.timestamp()), int(end.timestamp()) - 1


def month_window(zone, offset=0):
    tz=ZoneInfo(zone)
    today=datetime.now(tz).date()
    year, month=divmod(today.year*12+today.month-1+offset,12)
    next_year,next_month=divmod(year*12+month+1,12)
    first=datetime(year,month+1,1,tzinfo=tz)
    end=datetime(next_year,next_month+1,1,tzinfo=tz)
    return int(first.timestamp()),int(end.timestamp())


def attendance_rate(rows):
    completed = [row for row in rows if row["state"] == "completed"]
    total = sum(row["eligible"] for row in completed)
    return sum(row["present"] for row in completed) / total if total else None


def percentage(rate):
    return "Нет данных" if rate is None else f"{rate:.0%}"


class WorkspaceData:
    def migrate_workspace(self):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version in (17, 18, 19):
                return
            path = Path(self.path)
            if version >= 9 or db.execute("SELECT 1 FROM events LIMIT 1").fetchone() or db.execute(
                    "SELECT 1 FROM settings LIMIT 1").fetchone():
                release = "3.0" if version >= 15 else "2.6" if version >= 14 else "2.5" if version >= 13 else "2.2"
                self.backup(path.with_name(f"{path.name}.pre-{release}-{time.time_ns()}.sqlite3"))
            if version == 16:
                self._version_final_polish(db)
                return
            if version == 15:
                self._version_recruitment_drafts(db)
                self._version_final_polish(db)
                return
            if version == 14:
                db.execute("""UPDATE replacement_offers SET state='expired'
                    WHERE state IN ('pending','released') AND event IN (SELECT id FROM events WHERE state='active')""")
                for event in db.execute("SELECT * FROM events WHERE state='active' AND NOT EXISTS "
                                        "(SELECT 1 FROM guild_registry g WHERE g.guild=events.guild AND g.disabled=1)").fetchall():
                    self._rebalance(db, event)
                self._version_recruitment_drafts(db)
                self._version_final_polish(db)
                return
            for statement in (*DDL, *GUILD_SCHEMA):
                db.execute(statement)
            if version < 7:
                db.execute("""INSERT OR IGNORE INTO completed_lineup
                              SELECT s.event,s.member FROM signups s JOIN events e ON e.id=s.event
                              WHERE s.reserved=0 AND e.state='completed'""")
            for row in db.execute("SELECT guild,data FROM settings").fetchall():
                data = json.loads(row["data"])
                legacy = data.get("design")
                if legacy and "design_variants" not in data:
                    from .render import PUBLIC_ORDER, defaults
                    variant = defaults("public") | {
                        key: legacy[key] for key in ("family", "heading", "color", "footer", "logo", "banner", "assets")
                        if key in legacy
                    }
                    variant["fields"] = list(PUBLIC_ORDER) + ["free", "state"]
                    if legacy.get("place", True):
                        variant["fields"].insert(2, "place")
                    if not legacy.get("reserve", True):
                        variant["fields"].remove("reserve")
                    if not legacy.get("signature", True):
                        variant["footer"] = ""
                    data["design_variants"] = {"public": {"Импорт из 2.1": variant}}
                    db.execute("UPDATE settings SET data=? WHERE guild=?", (json.dumps(data), row["guild"]))
            db.execute("""CREATE TABLE IF NOT EXISTS attendance_absences(
                event INTEGER REFERENCES events, member INTEGER, confirmed_by INTEGER,
                PRIMARY KEY(event,member))""")
            db.execute("""CREATE TABLE IF NOT EXISTS directory_snapshots(guild INTEGER PRIMARY KEY)""")
            db.execute("INSERT OR IGNORE INTO directory_snapshots SELECT DISTINCT guild FROM directory_members")
            columns = {row[1] for row in db.execute("PRAGMA table_info(directory_members)")}
            if "family" not in columns:
                db.execute("ALTER TABLE directory_members ADD COLUMN family INTEGER NOT NULL DEFAULT 1")
            db.execute("""CREATE TABLE IF NOT EXISTS finalized_rosters(event INTEGER PRIMARY KEY REFERENCES events)""")
            db.execute("""INSERT OR IGNORE INTO completed_lineup
                SELECT s.event,s.member FROM signups s JOIN events e ON e.id=s.event
                WHERE e.state='completed' AND s.reserved=0
                AND e.id NOT IN (SELECT event FROM finalized_rosters UNION SELECT event FROM completed_lineup)""")
            db.execute("INSERT OR IGNORE INTO finalized_rosters SELECT DISTINCT event FROM completed_lineup")
            if version < 9:
                signup_columns = {column[1] for column in db.execute("PRAGMA table_info(signups)")}
                if "role_ids" not in signup_columns:
                    db.execute("ALTER TABLE signups ADD COLUMN role_ids TEXT NOT NULL DEFAULT '[]'")
                if "registered_at" not in signup_columns:
                    db.execute("ALTER TABLE signups ADD COLUMN registered_at INTEGER")
                db.execute("""UPDATE registration_config SET closes=NULL WHERE closed=0
                              AND event IN (SELECT id FROM events WHERE state='active')""")
                db.execute("""UPDATE signups SET registered_at=(SELECT MAX(stamp) FROM action_log
                              WHERE action_log.event=signups.event AND actor=signups.member
                              AND action IN ('Запись на сбор','Запись в резерв')) WHERE registered_at IS NULL""")
                db.execute("INSERT OR IGNORE INTO roster SELECT event,member FROM completed_lineup")
            db.execute("""CREATE TABLE IF NOT EXISTS discord_profiles(
                guild INTEGER NOT NULL, member INTEGER NOT NULL, nickname TEXT NOT NULL,
                static_id TEXT NOT NULL, real_name TEXT NOT NULL, roles TEXT NOT NULL,
                server_nickname TEXT NOT NULL, avatar TEXT NOT NULL, PRIMARY KEY(guild,member))""")
            db.execute("""CREATE TABLE IF NOT EXISTS event_member_roles(event INTEGER REFERENCES events,
                member INTEGER, roles TEXT NOT NULL, PRIMARY KEY(event,member))""")
            db.execute("""CREATE TABLE IF NOT EXISTS attendance_removals(event INTEGER REFERENCES events,
                member INTEGER, actor INTEGER, stamp INTEGER, PRIMARY KEY(event,member))""")
            db.execute("""CREATE TABLE IF NOT EXISTS statistics_reset(event INTEGER PRIMARY KEY REFERENCES events)""")
            db.execute("""CREATE TABLE IF NOT EXISTS profile_overrides(guild INTEGER,member INTEGER,
                nickname TEXT,static_id TEXT,real_name TEXT,PRIMARY KEY(guild,member))""")
            db.execute("DROP VIEW IF EXISTS family_participation")
            db.execute("DROP VIEW IF EXISTS participation")
            db.execute("""CREATE VIEW participation AS
                SELECT r.event,r.member,
                    EXISTS(SELECT 1 FROM completed_lineup f WHERE f.event=r.event AND f.member=r.member)
                    AND EXISTS(SELECT 1 FROM checkins c WHERE c.event=r.event AND c.member=r.member
                           AND c.method='attendance')
                    AND NOT EXISTS(SELECT 1 FROM attendance_removals x WHERE x.event=r.event AND x.member=r.member)
                    AS present
                FROM roster r JOIN finalized_rosters n ON n.event=r.event
                WHERE NOT EXISTS(SELECT 1 FROM statistics_reset x WHERE x.event=r.event)""")
            db.execute("""CREATE VIEW family_participation AS
                SELECT p.* FROM participation p JOIN events e ON e.id=p.event
                LEFT JOIN settings s ON s.guild=e.guild
                LEFT JOIN event_member_roles m ON m.event=p.event AND m.member=p.member
                WHERE (m.event IS NULL OR json_array_length(m.roles)=0 OR EXISTS(SELECT 1 FROM json_each(s.data,'$.family_roles') family
                    JOIN json_each(m.roles) actual ON actual.value=family.value
                    WHERE family.value<>e.guild))
                AND (COALESCE(json_array_length(s.data,'$.statistics_roles'),0)=0 OR EXISTS(
                    SELECT 1 FROM json_each(s.data,'$.statistics_roles') wanted
                    JOIN json_each(m.roles) actual ON actual.value=wanted.value AND wanted.value<>e.guild))""")
            db.execute("""CREATE TABLE IF NOT EXISTS replacement_runs(event INTEGER PRIMARY KEY REFERENCES events,
                stamp INTEGER NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS replacement_offers(event INTEGER REFERENCES events,
                member INTEGER NOT NULL, expires INTEGER NOT NULL, state TEXT NOT NULL, PRIMARY KEY(event,member))""")
            db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS one_replacement_offer
                ON replacement_offers(event) WHERE state='pending'""")
            db.execute("""CREATE TABLE IF NOT EXISTS contract_payouts(event INTEGER PRIMARY KEY REFERENCES events,
                file_text TEXT NOT NULL, actor INTEGER NOT NULL, stamp INTEGER NOT NULL)""")
            if "reason" not in {column[1] for column in db.execute("PRAGMA table_info(attendance_removals)")}:
                db.execute("ALTER TABLE attendance_removals ADD COLUMN reason TEXT NOT NULL DEFAULT ''")
            for row in db.execute("SELECT guild,member,server_nickname FROM discord_profiles").fetchall():
                nickname, static, _ = parse_nickname(row["server_nickname"])
                db.execute("UPDATE discord_profiles SET nickname=?,static_id=? WHERE guild=? AND member=?",
                           (nickname, static, row["guild"], row["member"]))
            columns = {row[1] for row in db.execute("PRAGMA table_info(events)")}
            if "event_type" not in columns:
                db.execute("ALTER TABLE events ADD COLUMN event_type TEXT NOT NULL DEFAULT 'regular'")
                db.execute("UPDATE events SET event_type='capt' WHERE kind='Капт' COLLATE NOCASE")
            db.execute("""CREATE TABLE IF NOT EXISTS system_owner(
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), member INTEGER NOT NULL)""")
            db.execute("""UPDATE directory_members AS d SET family=EXISTS(
                SELECT 1 FROM discord_profiles p JOIN settings s ON s.guild=p.guild
                JOIN json_each(p.roles) actual JOIN json_each(s.data,'$.family_roles') allowed
                WHERE p.guild=d.guild AND p.member=d.member AND allowed.value<>d.guild
                      AND CAST(actual.key AS INTEGER)=allowed.value)""")
            if "completed_at" not in {row[1] for row in db.execute("PRAGMA table_info(events)")}:
                db.execute("ALTER TABLE events ADD COLUMN completed_at INTEGER")
                db.execute("""UPDATE events SET completed_at=COALESCE(
                    (SELECT MAX(stamp) FROM action_log WHERE event=events.id AND action='Сбор завершён'),starts)
                    WHERE state='completed'""")
            for statement in (
                """CREATE TABLE IF NOT EXISTS finance_lineup(event INTEGER REFERENCES events,member INTEGER,nickname TEXT,
                    static_id TEXT,roles TEXT,position INTEGER,PRIMARY KEY(event,member))""",
                """CREATE TABLE IF NOT EXISTS bonus_exports(event INTEGER REFERENCES events,revision INTEGER,
                    actor INTEGER,stamp INTEGER,data TEXT,PRIMARY KEY(event,revision))""",
                """CREATE TABLE IF NOT EXISTS service_panels(guild INTEGER,kind TEXT,channel INTEGER,message INTEGER,
                    PRIMARY KEY(guild,kind))""",
                """CREATE TABLE IF NOT EXISTS recruitment_drafts(guild INTEGER,member INTEGER,questions TEXT,answers TEXT,
                    PRIMARY KEY(guild,member))""",
                """CREATE TABLE IF NOT EXISTS recruitment(id INTEGER PRIMARY KEY,guild INTEGER,member INTEGER,static TEXT,
                    nick TEXT,questions TEXT,answers TEXT,photo BLOB,filename TEXT,status TEXT,created INTEGER,
                    channel INTEGER,message INTEGER,actor INTEGER,decided INTEGER,reason TEXT DEFAULT '',
                    interviewer INTEGER,interview_at INTEGER,needs_sync INTEGER NOT NULL DEFAULT 1)""",
                """CREATE TABLE IF NOT EXISTS recruitment_departed(guild INTEGER,member INTEGER,PRIMARY KEY(guild,member))""",
                """CREATE INDEX IF NOT EXISTS recruitment_lookup ON recruitment(guild,member,static,status)""",
            ):
                db.execute(statement)
            for (event,) in db.execute("SELECT id FROM events WHERE state='completed'").fetchall():
                self.freeze_finance(db,event)
            self._version_recruitment_drafts(db)
            self._version_final_polish(db)

    @staticmethod
    def _version_final_polish(db):
        for statement in (
            "CREATE TABLE IF NOT EXISTS directory_freshness(guild INTEGER PRIMARY KEY, stamp INTEGER NOT NULL)",
            "CREATE TABLE IF NOT EXISTS attendance_capture(event INTEGER PRIMARY KEY REFERENCES events, state TEXT NOT NULL)",
            """CREATE TABLE IF NOT EXISTS attendance_scope(event INTEGER REFERENCES events,
                member INTEGER NOT NULL, roles TEXT NOT NULL, PRIMARY KEY(event,member))""",
            """CREATE TABLE IF NOT EXISTS application_lifecycle(application INTEGER PRIMARY KEY REFERENCES recruitment,
                interview_finished INTEGER, archived INTEGER NOT NULL DEFAULT 0, deleted INTEGER NOT NULL DEFAULT 0)""",
        ):
            db.execute(statement)
        db.execute("PRAGMA user_version=17")

    def attendance_summary(self,guild,since,until,*,member=None):
        from .attendance_scope import scope_totals
        since=max(since,self.statistics_period(guild))
        output = {kind: dict(events=0,unknown=0,eligible=0,attended=0,visits=0,visitors=set())
                  for kind in ("regular","capt")}
        with self.db() as db:
            db.execute("BEGIN")
            for row in db.execute("""SELECT e.id,e.event_type FROM rc6_visible_events e WHERE guild=? AND state='completed'
                AND COALESCE(completed_at,starts) BETWEEN ? AND ?
                AND NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=e.id)
                AND NOT EXISTS(SELECT 1 FROM purged_events p WHERE p.event=e.id)
                AND NOT EXISTS(SELECT 1 FROM statistics_reset x WHERE x.event=e.id)
                AND NOT EXISTS(SELECT 1 FROM rc5_stat_exclusions x WHERE x.guild=e.guild AND x.subject=e.id
                    AND x.category=e.event_type AND x.member IN (0,COALESCE(?,0)))""",(guild,since,until,member)):
                eligible,attended,marks = scope_totals(db,row["id"],member=member,statistics=True)
                current = output[row["event_type"]]
                current["events"] += 1
                current["unknown"] += eligible is None
                current["eligible"] += eligible or 0
                current["attended"] += attended or 0
                current["visits"] += len(marks)
                current["visitors"].update(marks)
        for current in output.values():
            current["visitors"] = len(current["visitors"])
            current["rate"] = current["attended"]/current["eligible"] if current["eligible"] else None
        return output

    def activity_by_actor(self, guild):
        with self.db() as db:
            return dict(db.execute("SELECT actor,MAX(stamp) FROM action_log WHERE guild=? GROUP BY actor", (guild,)))

    def audit_details(self, guild):
        with self.db() as db:
            return db.execute("""
                SELECT a.*,e.title,COALESCE(dp.nickname,d.name,m.name,'Cramer') actor_name,
                       COALESCE(dp.static_id,p.static_id,'') static_id,COALESCE(d.avatar,'') avatar
                FROM action_log a LEFT JOIN events e ON e.id=a.event AND e.guild=a.guild
                LEFT JOIN directory_members d ON d.guild=a.guild AND d.member=a.actor
                LEFT JOIN members m ON m.guild=a.guild AND m.member=a.actor
                LEFT JOIN profiles p ON p.guild=a.guild AND p.member=a.actor
                LEFT JOIN discord_profiles dp ON dp.guild=a.guild AND dp.member=a.actor
                WHERE a.guild=? ORDER BY a.id DESC LIMIT 150
            """, (guild,)).fetchall()

    def event_scope(self, event, *, role=None, member=None, statistics=False):
        from .attendance_scope import scope_totals
        with self.db() as db:
            if not db.execute("SELECT 1 FROM rc6_visible_events WHERE id=?",(event,)).fetchone():
                raise ValueError("Мероприятие недоступно.")
            return scope_totals(db, event, role=role, member=member, statistics=statistics)

    @staticmethod
    def _version_recruitment_drafts(db):
        columns = {row[1] for row in db.execute("PRAGMA table_info(recruitment_drafts)")}
        if "draft_key" not in columns:
            db.execute("ALTER TABLE recruitment_drafts ADD COLUMN draft_key TEXT NOT NULL DEFAULT ''")
            db.execute("ALTER TABLE recruitment_drafts ADD COLUMN revision INTEGER NOT NULL DEFAULT 0")
            db.execute("UPDATE recruitment_drafts SET draft_key=lower(hex(randomblob(16)))")
        db.execute("PRAGMA user_version=16")




    def restore(self, source):
        import sqlite3
        from tempfile import TemporaryDirectory

        path = Path(self.path).resolve()
        if path == Path(source).resolve():
            raise ValueError("Выберите отдельную резервную копию.")
        with TemporaryDirectory(dir=path.parent) as folder:
            checked = Path(folder) / "checked.sqlite3"
            original = sqlite3.connect(Path(source).resolve().as_uri()+"?mode=ro", uri=True)
            target = sqlite3.connect(checked)
            try:
                if original.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise ValueError("Копия SQLite повреждена.")
                if not original.execute("SELECT 1 FROM sqlite_master WHERE name='events'").fetchone():
                    raise ValueError("Выберите резервную копию Garpi Helper.")
                original.backup(target)
            finally:
                target.close()
                original.close()
            self.__class__(checked)
            from contextlib import closing
            with closing(sqlite3.connect(checked)) as probe:
                if probe.execute("PRAGMA quick_check").fetchone()[0] != "ok" or probe.execute(
                        "PRAGMA foreign_key_check").fetchone() is not None:
                    raise ValueError("Копия не прошла проверку целостности после обновления схемы.")
            self.backup(path.with_name(f"{path.name}.pre-restore-{time.time_ns()}.sqlite3"))
            validated = sqlite3.connect(checked)
            try:
                with self.db() as live:
                    validated.backup(live)
            finally:
                validated.close()

    def directory(self, guild=None, *, callers=False, member=None):
        with self.db() as db:
            return db.execute("""
                WITH players AS (
                  SELECT guild,member,name,rank,avatar,caller,family FROM directory_members

                )
                SELECT d.guild,d.member,d.name,d.avatar,d.caller,d.family,
                    COALESCE((SELECT json_extract(role.value, '$[0]')
                              FROM json_each(json_extract(settings.data,'$.rank_priorities')) priority
                              JOIN json_each(dp.roles) role ON CAST(role.key AS INTEGER)=priority.value
                              WHERE json_extract(settings.data,'$.rank_priorities_enabled')
                              ORDER BY priority.key LIMIT 1),d.rank) AS rank,
                    COALESCE(o.nickname,dp.nickname,p.nickname) AS nickname,COALESCE(o.static_id,dp.static_id,p.static_id) AS static_id,
                    COALESCE(o.real_name,dp.real_name,'') AS real_name,dp.member IS NOT NULL AS synced,COALESCE(dp.roles,'{}') AS roles,
                    (SELECT count(*) FROM participation p JOIN rc6_visible_events e ON e.id=p.event
                     WHERE e.guild=d.guild AND e.state='completed' AND p.member=d.member
                     AND NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=e.id)) AS eligible,
                    (SELECT count(*) FROM participation p JOIN rc6_visible_events e ON e.id=p.event
                     WHERE e.guild=d.guild AND e.state='completed' AND p.member=d.member AND p.present
                     AND NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=e.id)) AS present
                FROM players d LEFT JOIN profiles p USING(guild,member)
                LEFT JOIN discord_profiles dp USING(guild,member)
                LEFT JOIN profile_overrides o USING(guild,member)
                LEFT JOIN settings ON settings.guild=d.guild
                WHERE (? IS NULL OR d.guild=?) AND CASE WHEN ? THEN d.caller=1 ELSE d.family=1 AND EXISTS(
                    SELECT 1 FROM json_each(settings.data,'$.family_roles') roles WHERE roles.value<>d.guild) END
                  AND (? IS NULL OR d.member=?)
                ORDER BY COALESCE(dp.nickname,NULLIF(p.nickname,''),d.name) COLLATE NOCASE
            """, (guild, guild, callers, member, member)).fetchall()

    def update_directory(self, guild, members, *, profiles=(), replace=True, departed=()):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if replace:
                db.execute("DELETE FROM directory_members WHERE guild=?", (guild,))
                db.execute("INSERT OR IGNORE INTO directory_snapshots VALUES(?)", (guild,))
                db.execute("INSERT OR REPLACE INTO directory_freshness VALUES(?,?)", (guild, int(time.time())))
            else:
                db.executemany("DELETE FROM directory_members WHERE guild=? AND member=?",
                               ((guild, member) for member in departed))
            db.executemany("INSERT OR REPLACE INTO directory_members VALUES(?,?,?,?,?,?,?)",
                           ((guild, *member, *((1,) if len(member)==5 else ())) for member in members))
            if replace:
                db.execute("INSERT OR IGNORE INTO recruitment_departed SELECT guild,member FROM discord_profiles WHERE guild=?", (guild,))
            db.executemany("INSERT OR IGNORE INTO recruitment_departed VALUES(?,?)", ((guild, member) for member in departed))
            db.executemany("DELETE FROM recruitment_departed WHERE guild=? AND member=?", ((guild, member[0]) for member in profiles))
            # Preserve explicit administrator or recruiting confirmations, while retaining the raw nickname.
            pins=dict(db.execute("""SELECT member,static FROM rc4_static_pins WHERE guild=?
                UNION SELECT member,static_id FROM profile_overrides WHERE guild=? AND COALESCE(static_id,'')<>''""",(guild,guild)))
            profiles=[(member,nick,pins.get(member,static),name,roles,raw,avatar)
                      for member,nick,static,name,roles,raw,avatar in profiles]
            db.executemany("""INSERT INTO discord_profiles VALUES(?,?,?,?,?,?,?,?)
                           ON CONFLICT(guild,member) DO UPDATE SET nickname=excluded.nickname,
                           static_id=excluded.static_id,real_name=excluded.real_name,roles=excluded.roles,
                           server_nickname=excluded.server_nickname,avatar=excluded.avatar""",
                           ((guild, member, nick, static, name, json.dumps(roles, ensure_ascii=False), raw, avatar)
                            for member, nick, static, name, roles, raw, avatar in profiles))

    def set_directory_caller(self, guild, member, caller):
        with self.db() as db:
            db.execute("UPDATE directory_members SET caller=? WHERE guild=? AND member=?", (caller,guild,member))

    def guild_ids(self):
        with self.db() as db:
            return [row[0] for row in db.execute("""
                SELECT guild FROM settings UNION SELECT guild FROM events
                UNION SELECT guild FROM directory_members UNION SELECT guild FROM guild_registry
            """)]

    def event_cards(self, guild=None, *, trash=False, role=None, history=False):
        with self.db() as db:
            return db.execute("""
                SELECT e.*,c.capacity,c.closed,c.closes,
                    EXISTS(SELECT 1 FROM capt_results cr WHERE cr.event=e.id AND cr.approved IS NOT NULL) capt_approved,
                    EXISTS(SELECT 1 FROM statistics_reset x WHERE x.event=e.id) as legacy_statistics_reset,
                    (EXISTS(SELECT 1 FROM statistics_reset x WHERE x.event=e.id)
                    OR EXISTS(SELECT 1 FROM rc5_stat_exclusions x WHERE x.guild=e.guild AND x.subject=e.id
                        AND x.category=e.event_type AND x.member=0)) as statistics_reset,
                    COALESCE(dp.nickname,d.name,m.name,'Неизвестный организатор') organizer_name,
                    (SELECT count(*) FROM signups s WHERE s.event=e.id AND s.reserved=0) registered,
                    (SELECT count(*) FROM signups s WHERE s.event=e.id AND s.reserved=1) reserve,
                    (SELECT count(*) FROM family_participation p JOIN completed_lineup f USING(event,member)
                     LEFT JOIN event_member_roles mr USING(event,member)
                     WHERE p.event=e.id AND (:role IS NULL OR EXISTS(SELECT 1 FROM json_each(mr.roles) WHERE value=:role))) eligible,
                    (SELECT count(*) FROM family_participation p LEFT JOIN event_member_roles mr USING(event,member)
                     WHERE p.event=e.id AND p.present AND (:role IS NULL OR EXISTS(
                        SELECT 1 FROM json_each(mr.roles) WHERE value=:role))) present
                FROM rc6_visible_events e JOIN registration_config c ON c.event=e.id
                LEFT JOIN directory_members d ON d.guild=e.guild AND d.member=e.organizer
                LEFT JOIN discord_profiles dp ON dp.guild=e.guild AND dp.member=e.organizer
                LEFT JOIN members m ON m.guild=e.guild AND m.member=e.organizer
                WHERE (:guild IS NULL OR e.guild=:guild) AND EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=e.id)=:trash
                  AND NOT EXISTS(SELECT 1 FROM purged_events p WHERE p.event=e.id)
                  AND (:history=0 OR NOT EXISTS(SELECT 1 FROM rc5_stat_exclusions x WHERE x.guild=e.guild
                      AND x.subject=e.id AND x.category='history' AND x.member=0))
                ORDER BY e.starts,e.id
            """, {"guild": guild, "trash": trash, "role": role, "history":history}).fetchall()

    def hide_event(self, event, actor):
        row = self.event(event, include_hidden=True)
        if not row:
            raise ValueError("Сбор недоступен.")
        self.trash_operation(row["guild"], [event], actor, "trash")

    def event_options(self, event, role, emergency):
        with self.db() as db:
            db.execute("UPDATE events SET role=?,emergency=? WHERE id=?", (role,emergency,event))

    def event_detail(self, event):
        with self.db() as db:
            return db.execute("""
                SELECT s.member,s.reserved,dp.server_nickname,COALESCE(dp.nickname,m.name,CAST(s.member AS TEXT)) name,
                    COALESCE(dp.static_id,'') AS static_id,COALESCE(dp.avatar,d.avatar,'') AS avatar,d.rank,
                    EXISTS(SELECT 1 FROM checkins WHERE event=s.event AND member=s.member
                           AND method IN ('self','ready')) AS ready,
                    EXISTS(SELECT 1 FROM checkins WHERE event=s.event AND member=s.member
                           AND method IN ('self','ready')) AS self,
                    EXISTS(SELECT 1 FROM checkins WHERE event=s.event AND member=s.member AND method='voice') AS voice,
                    EXISTS(SELECT 1 FROM checkins WHERE event=s.event AND member=s.member AND method='attendance')
                    AND NOT EXISTS(SELECT 1 FROM attendance_removals x WHERE x.event=s.event AND x.member=s.member)
                    AS present
                FROM signups s JOIN rc6_visible_events e ON e.id=s.event
                LEFT JOIN members m ON m.guild=e.guild AND m.member=s.member
                LEFT JOIN discord_profiles dp ON dp.guild=e.guild AND dp.member=s.member
                LEFT JOIN directory_members d ON d.guild=e.guild AND d.member=s.member
                WHERE s.event=? ORDER BY s.reserved,s.id
            """, (event,)).fetchall()

    def edit_profile_identity(self, guild, member, nickname, static_id, real_name):
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO profile_overrides VALUES(?,?,?,?,?)",
                       (guild, member, nickname or None, static_id or None, real_name or None))

    def family_history(self, guild, member):
        with self.db() as db:
            return db.execute("""SELECT stamp,actor,action FROM action_log a WHERE guild=?
                                 AND (actor=? OR action LIKE ?)
                                 AND NOT EXISTS(SELECT 1 FROM rc6_archived_events x WHERE x.guild=a.guild AND x.event=a.event)
                                 ORDER BY id DESC LIMIT 150""",
                              (guild, member, f"Участник {member} · %")).fetchall()

    def save_family_identity(self, guild, member, actor, nickname, static_id, *, expected=None):
        nickname, static_id = nickname.strip(), static_id.strip()
        if len(nickname) > 100 or len(static_id) > 32 or (static_id and
                not (static_id.isascii() and static_id.isdecimal())):
            raise ValueError("Укажите ник до 100 символов и числовой Static ID до 32 цифр.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM directory_members WHERE guild=? AND member=? AND family=1",
                              (guild, member)).fetchone():
                raise ValueError("Участник больше не входит в сохранённый состав семьи.")
            identity_sql = """SELECT d.member, COALESCE(o.nickname,dp.nickname,p.nickname,'') nickname,
                    COALESCE(o.static_id,dp.static_id,p.static_id,'') static_id
                    FROM directory_members d LEFT JOIN profiles p USING(guild,member)
                    LEFT JOIN discord_profiles dp USING(guild,member)
                    LEFT JOIN profile_overrides o USING(guild,member)
                    WHERE d.guild=? AND d.family=1"""
            current = db.execute(identity_sql+" AND d.member=?", (guild, member)).fetchone()
            if expected is not None and expected != {k: current[k] for k in ("nickname","static_id")}:
                raise ValueError("Личное дело изменено. Откройте актуальную версию перед сохранением.")
            if static_id and static_id != current["static_id"] and db.execute(
                    identity_sql+" AND d.member<>? AND COALESCE(o.static_id,dp.static_id,p.static_id,'')=?",
                    (guild,member,static_id)).fetchone():
                raise ValueError("Static ID уже закреплён за другим участником семьи.")
            db.execute("""INSERT INTO profile_overrides(guild,member,nickname,static_id) VALUES(?,?,?,?)
                          ON CONFLICT(guild,member) DO UPDATE SET nickname=excluded.nickname,static_id=excluded.static_id""",
                       (guild, member, nickname or None, static_id or None))
            if static_id:
                db.execute("INSERT OR REPLACE INTO rc4_static_pins VALUES(?,?,?)",(guild,member,static_id))
                db.execute("UPDATE discord_profiles SET static_id=? WHERE guild=? AND member=?",(static_id,guild,member))
            else:
                db.execute("DELETE FROM rc4_static_pins WHERE guild=? AND member=?",(guild,member))
            self._log(db, guild, None, actor, f"Участник {member} · Изменены никнейм и Static ID в личном деле")

        with self.db() as db:
            confirmed = db.execute("SELECT nickname, static_id FROM profile_overrides WHERE guild=? AND member=?",
                                   (guild,member)).fetchone()
            if not confirmed or tuple(confirmed) != (nickname or None,static_id or None):
                raise ValueError("Не удалось подтвердить запись личного дела. Обновите данные.")
            return {"nickname": nickname, "static_id": static_id}

    def remove_visit(self, guild, event, member, actor, reason=""):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT 1 FROM rc6_visible_events WHERE id=? AND guild=? AND event_type='capt'", (event,guild)).fetchone()
            sheet = self._capt_sheet_state(db,event) if current else None
            if sheet in ("approved","exported"):
                raise ValueError("Капт включён в неоплаченную ведомость. Сначала отмените ведомость.")
            changed = db.execute("""INSERT OR IGNORE INTO attendance_removals
                SELECT c.event,c.member,?,?,? FROM checkins c JOIN rc6_visible_events e ON e.id=c.event
                WHERE c.event=? AND c.member=? AND e.guild=? AND c.method='attendance'""",
                (actor, int(time.time()), reason[:500], event, member, guild)).rowcount
            if not changed:
                raise ValueError("Фактическая отметка отсутствует или уже удалена.")
            if current and not sheet:
                db.execute("UPDATE capt_results SET approved=NULL,revision=revision+1,needs_sync=1 WHERE event=?", (event,))
            self._log(db, guild, event, actor, f"Удалена отметка участника Discord ID {member}" + (f" · {reason[:500]}" if reason else ""))

    def clear_event_history(self, guild, actor, *, statistics_only, period=None):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if statistics_only:
                count = db.execute("""INSERT OR IGNORE INTO statistics_reset SELECT id FROM events
                    WHERE guild=? AND state='completed' AND COALESCE(completed_at,starts)>=?
                    AND COALESCE(completed_at,starts)<?""", (guild, *(period or (0,2**62)))).rowcount
                self._log(db, guild, None, actor, "Начат новый период статистики")
                if period is not None:
                    self._log(db, guild, None, actor, f"Рекрутинг · сброс статистики · {period[0]}")
            else:
                rows = db.execute("""SELECT id FROM events e WHERE guild=? AND state<>'active'
                    AND NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=e.id)""", (guild,)).fetchall()
                db.executemany("INSERT INTO hidden_events VALUES(?)", rows)
                db.executemany("INSERT OR REPLACE INTO trash_details VALUES(?,?,?)",
                               ((row[0], int(time.time()), actor) for row in rows))
                count = len(rows)
                self._log(db, guild, None, actor, f"История перенесена в корзину · {count}")
            return count

    def event_pages(self, event, page=None, message=None):
        with self.db() as db:
            if page is not None:
                if message is None:
                    db.execute("DELETE FROM event_pages WHERE event=? AND page=?", (event,page))
                else:
                    db.execute("INSERT OR REPLACE INTO event_pages VALUES(?,?,?)", (event,page,message))
            return dict(db.execute("SELECT page,message FROM event_pages WHERE event=?", (event,)))

    def templates(self, guild):
        with self.db() as db:
            db.execute("BEGIN")
            return self._templates(db, guild)

    @staticmethod
    def _templates(db, guild):
        defaults = {name: {"title": name, "kind": name, "place": "Штаб", "capacity": slots,
                           "event_type": "capt" if name == "Капт" else "regular"}
                    for name, slots in STANDARD_TEMPLATES.items()}
        for row in db.execute("SELECT name FROM template_tombstones WHERE guild=?", (guild,)):
            defaults.pop(row[0], None)
        return defaults | {row["name"]: json.loads(row["data"]) for row in db.execute(
            "SELECT name,data FROM templates WHERE guild=?", (guild,))}

    def owner_id(self):
        with self.db() as db:
            row = db.execute("SELECT member FROM system_owner WHERE singleton=1").fetchone()
            return row[0] if row else 0

    def save_owner_id(self, member):
        if not 0 < member < 2**63:
            raise ValueError("Введите корректный Discord User ID.")
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO system_owner VALUES(1,?)", (member,))

    def edit_template(self, guild, name, data=None, *, previous=None, delete=False,
                      expected=None, create_only=False):
        if not isinstance(name, str) or not name.strip() or len(name) > 80:
            raise ValueError("Укажите название шаблона до 80 символов.")
        if (not delete and not isinstance(data, dict)) or (delete and (previous or create_only)):
            raise ValueError("Проверьте действие с шаблоном.")
        encoded = None if delete else json.dumps(data)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            current = self._templates(db, guild)
            source = previous or name
            if previous and source not in current:
                raise ValueError("Исходный шаблон удалён или переименован. Обновите список.")
            if expected is not None and current.get(source) != expected:
                raise ValueError("Шаблон уже изменён. Сравните изменения перед сохранением.")
            if (create_only or (previous and previous != name)) and name in current:
                raise ValueError("Это название уже занято. Укажите другое название шаблона.")
            if previous and previous != name:
                db.execute("DELETE FROM templates WHERE guild=? AND name=?", (guild,previous))
                db.execute("INSERT OR IGNORE INTO template_tombstones VALUES(?,?)", (guild,previous))
            if delete:
                db.execute("DELETE FROM templates WHERE guild=? AND name=?", (guild,name))
                db.execute("INSERT OR IGNORE INTO template_tombstones VALUES(?,?)", (guild,name))
            elif data is not None:
                db.execute("INSERT OR REPLACE INTO templates VALUES(?,?,?)", (guild,name,encoded))
                db.execute("DELETE FROM template_tombstones WHERE guild=? AND name=?", (guild,name))
        saved = self.templates(guild)
        if ((delete and name in saved) or (not delete and saved.get(name) != json.loads(encoded))
                or (previous and previous != name and previous in saved)):
            raise ValueError("Не удалось подтвердить результат. Проверьте список шаблонов.")
