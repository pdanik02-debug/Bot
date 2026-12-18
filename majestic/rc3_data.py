"""Additive RC.3 data. SQLite's existing schema generation remains 19."""
import json
import time
from pathlib import Path

DDL = (
    """CREATE TABLE IF NOT EXISTS rc3_capt_policy(event INTEGER PRIMARY KEY REFERENCES events ON DELETE CASCADE,
        damage_rate INTEGER NOT NULL CHECK(damage_rate BETWEEN 0 AND 1000000000))""",
    """CREATE TABLE IF NOT EXISTS rc3_capt_damage(event INTEGER, member INTEGER,
        damage INTEGER NOT NULL CHECK(damage BETWEEN 0 AND 1000000000), PRIMARY KEY(event, member),
        FOREIGN KEY(event,member) REFERENCES capt_kills(event,member) ON DELETE CASCADE)""",
    """CREATE TABLE IF NOT EXISTS rc3_event_preferences(guild INTEGER, member INTEGER, kind TEXT, data TEXT,
        PRIMARY KEY(guild,member,kind))""",
    """CREATE TABLE IF NOT EXISTS rc3_event_requests(guild INTEGER, member INTEGER, request TEXT,
        event INTEGER NOT NULL, PRIMARY KEY(guild,member,request))""",
    """CREATE TABLE IF NOT EXISTS rc3_recruitment_photo(guild INTEGER, member INTEGER, photo BLOB NOT NULL,
        filename TEXT NOT NULL, PRIMARY KEY(guild,member),
        FOREIGN KEY(guild,member) REFERENCES recruitment_drafts(guild,member) ON DELETE CASCADE)""",
)


class RC3Data:
    def migrate_rc3(self):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='rc3_recruitment_photo'").fetchone():
                return
            if db.execute("SELECT 1 FROM events UNION ALL SELECT 1 FROM settings UNION ALL SELECT 1 FROM recruitment LIMIT 1").fetchone():
                path = Path(self.path)
                self.backup(path.with_name(f"{path.name}.pre-4.1-rc3-{time.time_ns()}.sqlite3"))
            for statement in DDL:
                db.execute(statement)

    def event_preferences(self,guild,member,kind):
        with self.db() as db:
            row = db.execute("SELECT data FROM rc3_event_preferences WHERE guild=? AND member=? AND kind=?",
                             (guild,member,kind)).fetchone()
            return json.loads(row[0]) if row else {}

    def recruitment_photo(self,guild,member,*,expected,photo=None,filename=None):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE" if photo is not None else "BEGIN")
            row = db.execute("SELECT * FROM recruitment_drafts WHERE guild=? AND member=?",(guild,member)).fetchone()
            self._check_draft_version(row,expected)
            if not row:
                raise ValueError("Черновик анкеты недоступен.")
            if photo is not None:
                if not isinstance(photo,bytes) or not 0<len(photo)<=8*1024**2:
                    raise ValueError("Фотография должна быть изображением размером до 8 МиБ.")
                db.execute("INSERT OR REPLACE INTO rc3_recruitment_photo VALUES(?,?,?,?)",(guild,member,photo,filename))
                db.execute("UPDATE recruitment_drafts SET revision=revision+1 WHERE guild=? AND member=?",(guild,member))
                return row["draft_key"],row["revision"]+1
            item=db.execute("SELECT photo,filename FROM rc3_recruitment_photo WHERE guild=? AND member=?",(guild,member)).fetchone()
            return tuple(item) if item else None

    def recruitment_status(self,guild,member):
        with self.db() as db:
            row=db.execute("""SELECT r.id,r.status,r.reason,r.nick,r.static,r.created,r.actor,COALESCE(x.invited_by,r.interviewer) interviewer,
                COALESCE(x.invited_at,r.interview_at) interview_at,l.interview_finished,x.voice,x.decision FROM rc6_visible_recruitment r
                LEFT JOIN application_lifecycle l ON l.application=r.id LEFT JOIN rc7_application_state x ON x.application=r.id
                WHERE r.guild=? AND r.member=? AND COALESCE(l.deleted,0)=0 ORDER BY r.id DESC LIMIT 1""",(guild,member)).fetchone()
            return dict(row) if row else None
