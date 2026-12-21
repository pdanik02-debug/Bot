"""Additive Discord state shared with the existing RC6 database."""
import json
import time


class DiscordRC7Data:
    def migrate_rc7(self):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS rc8_legacy_draft_attachments(
                guild INTEGER, member INTEGER, draft_key TEXT, photo BLOB NOT NULL, filename TEXT NOT NULL,
                PRIMARY KEY(guild,member,draft_key)) WITHOUT ROWID""")
            db.execute("""CREATE TABLE IF NOT EXISTS rc7_routes(
                guild INTEGER PRIMARY KEY, data TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS rc7_membership(
                guild INTEGER, member INTEGER, joined INTEGER, present INTEGER NOT NULL,
                PRIMARY KEY(guild,member)) WITHOUT ROWID""")
            db.execute("""CREATE TABLE IF NOT EXISTS rc7_delivery(
                guild INTEGER, key TEXT, kind TEXT NOT NULL, payload TEXT NOT NULL, stamp INTEGER NOT NULL,
                channel INTEGER NOT NULL DEFAULT 0, message INTEGER NOT NULL DEFAULT 0,
                done INTEGER NOT NULL DEFAULT 0, due INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(guild,key)) WITHOUT ROWID""")
            db.execute("CREATE INDEX IF NOT EXISTS rc7_delivery_pending ON rc7_delivery(done,due,stamp)")
            db.execute("""CREATE TABLE IF NOT EXISTS rc7_application_state(
                application INTEGER PRIMARY KEY REFERENCES recruitment(id), voice TEXT, decision TEXT,
                roles TEXT NOT NULL DEFAULT '[]', invited_by INTEGER, invited_at INTEGER)""")
            db.execute("""CREATE TABLE IF NOT EXISTS rc7_finance_hidden(
                guild INTEGER, source TEXT, number INTEGER, receipt TEXT NOT NULL,
                PRIMARY KEY(guild,source,number)) WITHOUT ROWID""")
            db.execute("""CREATE TABLE IF NOT EXISTS rc7_finance_operations(
                guild INTEGER,actor INTEGER,receipt TEXT,digest TEXT NOT NULL,backup TEXT NOT NULL,
                checksum TEXT NOT NULL,expires INTEGER NOT NULL,result TEXT,
                PRIMARY KEY(guild,actor,receipt)) WITHOUT ROWID""")

    def discord_routes(self,guild):
        with self.db() as db:
            row=db.execute("SELECT data FROM rc7_routes WHERE guild=?",(guild,)).fetchone()
            return json.loads(row[0]) if row else {}

    def save_discord_routes(self,guild,actor,expected,routes,review_routes=None,*,extra=None):
        allowed={"membership_log","recruitment_log"}
        if (set(routes)!=allowed or review_routes is not None and set(review_routes)!={"public","review"} or
                any(type(x) is not int or x<0 for x in (*routes.values(),*(review_routes or {}).values()))):
            raise ValueError("Некорректный набор каналов.")
        selected=[value for value in (*routes.values(),*(review_routes or {}).values()) if value]
        if len(selected)!=len(set(selected)):
            raise ValueError("Выберите отдельные каналы для журналов и рекрутинга.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            old_x=db.execute("SELECT data FROM rc7_routes WHERE guild=?",(guild,)).fetchone()
            old=db.execute("SELECT data FROM settings WHERE guild=?",(guild,)).fetchone()
            settings=json.loads(old[0]) if old else {}
            recruitment=settings.get("recruitment",{})
            current=json.loads(old_x[0]) if old_x else {}
            baseline=[current,{key:recruitment.get(key,0) for key in review_routes}] if review_routes is not None else current
            if baseline!=expected:
                raise ValueError("Каналы изменились. Откройте настройки заново.")
            db.execute("INSERT OR REPLACE INTO rc7_routes VALUES(?,?)",(guild,json.dumps(routes)))
            for route,kind in (("membership_log","membership"),("recruitment_log","decision")):
                if not routes[route]:
                    db.execute("UPDATE rc7_delivery SET done=1 WHERE guild=? AND kind=? AND done=0",(guild,kind))
            if review_routes is not None:
                if review_routes["review"] and review_routes["review"]!=recruitment.get("review",0):
                    db.execute("""UPDATE recruitment SET needs_sync=1 WHERE guild=?
                        AND status IN ('pending','interview','processing')""",(guild,))
                settings["recruitment"]=recruitment|review_routes
                db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)",(guild,json.dumps(settings)))
            if extra is not None:
                self._rc11_save_log_routes(db,guild,actor,extra)
            self._log(db,guild,None,actor,"Discord · сохранены каналы журналов")
            return routes

    def recruitment_log_entry(self,guild,number):
        with self.db() as db:
            row=db.execute("""SELECT r.id,r.member,r.nick,r.static,r.status,r.actor,r.reason,r.decided,
                       r.channel,r.message,r.interviewer,x.decision,x.roles AS decision_roles
                FROM recruitment r JOIN rc7_application_state x ON x.application=r.id
                WHERE r.guild=? AND r.id=? AND r.decided IS NOT NULL""",(guild,number)).fetchone()
            return dict(row)|{"decision_roles":json.loads(row["decision_roles"])} if row else None

    @staticmethod
    def _discord_enqueue(db,guild,key,kind,payload,stamp=None):
        db.execute("""INSERT OR IGNORE INTO rc7_delivery(guild,key,kind,payload,stamp)
            VALUES(?,?,?,?,?)""",(guild,key,kind,json.dumps(payload),int(time.time()) if stamp is None else stamp))

    def discord_membership_event(self,guild,member,present,payload):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            joined=payload.get("joined")
            old=db.execute("SELECT joined,present FROM rc7_membership WHERE guild=? AND member=?",(guild,member)).fetchone()
            if old and ((bool(old["present"])==present and (not present or not joined or joined==old["joined"]))
                        or (not present and joined and old["joined"] and joined<old["joined"])):
                return False
            joined=joined or (old["joined"] if old else None)
            db.execute("INSERT OR REPLACE INTO rc7_membership VALUES(?,?,?,?)",(guild,member,joined,present))
            routes=db.execute("SELECT data FROM rc7_routes WHERE guild=?",(guild,)).fetchone()
            if routes and json.loads(routes[0]).get("membership_log"):
                key=f"membership:{member}:{time.time_ns()}"
                self._discord_enqueue(db,guild,key,"membership",payload|{"member":member,"joined":joined,"present":present,
                                                                       "stamp_ms":int(time.time()*1000)})
            return True

    def finish_discord_publish(self,guild,number):
        with self.db() as db:
            db.execute("DELETE FROM rc7_delivery WHERE guild=? AND key=? AND kind='event'",(guild,f"event:{number}"))

    def discord_delivery(self,guild=None,key=None):
        with self.db() as db:
            return [dict(row)|{"payload":json.loads(row["payload"])} for row in db.execute("""SELECT * FROM rc7_delivery
                WHERE done=0 AND due<=? AND (? IS NULL OR guild=?) AND (? IS NULL OR key=?)
                ORDER BY stamp,key LIMIT 20""",(int(time.time()),guild,guild,key,key))]

    def progress_discord_delivery(self,guild,key,*,channel=None,message=None,done=False,retry=False):
        with self.db() as db:
            if retry:
                db.execute("""UPDATE rc7_delivery SET due=?+min(300,5*(1<<min(attempts,6))),attempts=attempts+1
                    WHERE guild=? AND key=? AND done=0""",(int(time.time()),guild,key))
            else:
                db.execute("""UPDATE rc7_delivery SET channel=coalesce(?,channel),message=coalesce(?,message),
                    done=? WHERE guild=? AND key=?""",(channel,message,done,guild,key))

    def recruitment_voice_state(self,guild,member,voice,waiting):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("""SELECT id FROM rc6_visible_recruitment WHERE guild=? AND member=?
                AND status='interview' ORDER BY id DESC LIMIT 1""",(guild,member)).fetchone()
            if row and waiting:
                db.execute("""INSERT INTO rc7_application_state(application,voice) VALUES(?,?)
                    ON CONFLICT(application) DO UPDATE SET voice=excluded.voice""",(row[0],voice))
                db.execute("UPDATE recruitment SET needs_sync=1 WHERE id=?",(row[0],))
                return row[0]

    def _record_recruitment_decision(self,db,guild,number,decision,roles=()):
        db.execute("""INSERT INTO rc7_application_state(application,decision,roles) VALUES(?,?,?)
            ON CONFLICT(application) DO UPDATE SET decision=excluded.decision,roles=excluded.roles""",
            (number,decision,json.dumps(list(roles))))
        route=db.execute("SELECT data FROM rc7_routes WHERE guild=?",(guild,)).fetchone()
        if route and json.loads(route[0]).get("recruitment_log"):
            self._discord_enqueue(db,guild,f"decision:{number}","decision",{"number":number})


    def capture_mark_time(self,guild,event,member):
        with self.db() as db:
            row=db.execute("""SELECT c.stamp FROM checkins c JOIN rc6_visible_events e ON e.id=c.event
                WHERE e.guild=? AND e.id=? AND c.member=? AND c.method='attendance'""",(guild,event,member)).fetchone()
            return row[0] if row else None
