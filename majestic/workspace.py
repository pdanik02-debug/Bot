"""Desktop queries and compatibility data shared with Discord."""
import json
import time
from datetime import date, datetime, time as clock, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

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
            if db.execute("PRAGMA user_version").fetchone()[0] == 4:
                return
            path = Path(self.path)
            if db.execute("SELECT 1 FROM events LIMIT 1").fetchone() or db.execute(
                    "SELECT 1 FROM settings LIMIT 1").fetchone():
                self.backup(path.with_name(f"{path.name}.pre-2.1-{time.time_ns()}.sqlite3"))
            for statement in DDL:
                db.execute(statement)
            db.execute("""INSERT OR IGNORE INTO completed_lineup
                          SELECT s.event,s.member FROM signups s JOIN events e ON e.id=s.event
                          WHERE s.reserved=0 AND e.state='completed'""")
            db.execute("PRAGMA user_version=4")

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
            self.backup(path.with_name(f"{path.name}.pre-restore-{time.time_ns()}.sqlite3"))
            validated = sqlite3.connect(checked)
            try:
                with self.db() as live:
                    validated.backup(live)
            finally:
                validated.close()

    def directory(self, guild=None, *, callers=False):
        with self.db() as db:
            return db.execute("""
                WITH players AS (
                  SELECT guild,member,name,rank,avatar,caller FROM directory_members
                  UNION ALL
                  SELECT m.guild,m.member,m.name,'','',0 FROM members m
                  WHERE NOT EXISTS(SELECT 1 FROM directory_members d WHERE d.guild=m.guild)
                )
                SELECT d.*,p.nickname,p.static_id,
                    (SELECT count(*) FROM roster r JOIN events e ON e.id=r.event
                     WHERE e.guild=d.guild AND e.state='completed' AND r.member=d.member
                     AND NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=e.id)) AS eligible,
                    (SELECT count(*) FROM attendance a JOIN roster r
                     ON r.event=a.event AND r.member=a.member JOIN events e ON e.id=a.event
                     WHERE e.guild=d.guild AND e.state='completed' AND a.member=d.member
                     AND NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=e.id)) AS present
                FROM players d LEFT JOIN profiles p USING(guild,member)
                WHERE (? IS NULL OR d.guild=?) AND (?=0 OR d.caller=1)
                ORDER BY d.name COLLATE NOCASE
            """, (guild, guild, callers)).fetchall()

    def update_directory(self, guild, members):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM directory_members WHERE guild=?", (guild,))
            db.executemany("INSERT INTO directory_members VALUES(?,?,?,?,?,?)",
                           ((guild, *member) for member in members))

    def guild_ids(self):
        with self.db() as db:
            return [row[0] for row in db.execute("""
                SELECT guild FROM settings UNION SELECT guild FROM events
                UNION SELECT guild FROM directory_members
            """)]

    def event_cards(self, guild=None):
        with self.db() as db:
            return db.execute("""
                SELECT e.*,c.capacity,c.closed,c.closes,
                    COALESCE(d.name,m.name,'Неизвестный организатор') organizer_name,
                    (SELECT count(*) FROM signups s WHERE s.event=e.id AND s.reserved=0) registered,
                    (SELECT count(*) FROM signups s WHERE s.event=e.id AND s.reserved=1) reserve,
                    (SELECT count(*) FROM completed_lineup f WHERE f.event=e.id) eligible,
                    (SELECT count(*) FROM attendance a JOIN completed_lineup f USING(event,member)
                      WHERE a.event=e.id) present
                FROM events e JOIN registration_config c ON c.event=e.id
                LEFT JOIN directory_members d ON d.guild=e.guild AND d.member=e.organizer
                LEFT JOIN members m ON m.guild=e.guild AND m.member=e.organizer
                WHERE (? IS NULL OR e.guild=?) AND NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=e.id)
                ORDER BY e.starts,e.id
            """, (guild, guild)).fetchall()

    def hide_event(self, event, actor):
        with self.db() as db:
            row = db.execute("SELECT guild FROM events WHERE id=? AND state<>'active'", (event,)).fetchone()
            if not row:
                raise ValueError("В архив можно скрыть только завершённый или отменённый сбор.")
            if db.execute("INSERT OR IGNORE INTO hidden_events VALUES(?)", (event,)).rowcount:
                self._log(db, row["guild"], event, actor, "Запись скрыта из истории")

    def event_options(self, event, role, emergency):
        with self.db() as db:
            db.execute("UPDATE events SET role=?,emergency=? WHERE id=?", (role,emergency,event))

    def event_detail(self, event):
        with self.db() as db:
            return db.execute("""
                SELECT s.member,s.reserved,COALESCE(m.name,CAST(s.member AS TEXT)) name,
                    EXISTS(SELECT 1 FROM checkins WHERE event=s.event AND member=s.member AND method='self') self,
                    EXISTS(SELECT 1 FROM checkins WHERE event=s.event AND member=s.member AND method='voice') voice,
                    EXISTS(SELECT 1 FROM attendance WHERE event=s.event AND member=s.member) present
                FROM signups s JOIN events e ON e.id=s.event
                LEFT JOIN members m ON m.guild=e.guild AND m.member=s.member
                WHERE s.event=? ORDER BY s.reserved,s.id
            """, (event,)).fetchall()

    def event_pages(self, event, page=None, message=None):
        with self.db() as db:
            if page is not None:
                if message is None:
                    db.execute("DELETE FROM event_pages WHERE event=? AND page=?", (event,page))
                else:
                    db.execute("INSERT OR REPLACE INTO event_pages VALUES(?,?,?)", (event,page,message))
            return dict(db.execute("SELECT page,message FROM event_pages WHERE event=?", (event,)))

    def templates(self, guild):
        defaults = {name: {"title": name, "kind": name, "place": "Штаб", "capacity": slots}
                    for name, slots in STANDARD_TEMPLATES.items()}
        with self.db() as db:
            for row in db.execute("SELECT name FROM template_tombstones WHERE guild=?", (guild,)):
                defaults.pop(row[0], None)
        return defaults | self.template(guild)

    def edit_template(self, guild, name, data=None, *, previous=None, delete=False):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if previous and previous != name:
                db.execute("DELETE FROM templates WHERE guild=? AND name=?", (guild,previous))
                db.execute("INSERT OR IGNORE INTO template_tombstones VALUES(?,?)", (guild,previous))
            if delete:
                db.execute("DELETE FROM templates WHERE guild=? AND name=?", (guild,name))
                db.execute("INSERT OR IGNORE INTO template_tombstones VALUES(?,?)", (guild,name))
            elif data is not None:
                db.execute("INSERT OR REPLACE INTO templates VALUES(?,?,?)", (guild,name,json.dumps(data)))
                db.execute("DELETE FROM template_tombstones WHERE guild=? AND name=?", (guild,name))
