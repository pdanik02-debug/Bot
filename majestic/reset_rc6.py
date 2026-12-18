"""Server-scoped operational archives and Discord reconciliation for a full reset."""
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
import sqlite3
import tarfile
from tempfile import TemporaryDirectory
import time

from scripts.server_backup import bundle, restore_bundle


class FullStatisticsReset:
    def migrate_rc6(self):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='rc6_archived_events'").fetchone():
                return
            path = Path(self.path)
            if db.execute("SELECT 1 FROM settings UNION ALL SELECT 1 FROM events UNION ALL SELECT 1 FROM recruitment LIMIT 1").fetchone():
                self.backup(path.with_name(f"{path.name}.pre-4.1-rc6-{time.time_ns()}.sqlite3"))
            db.execute("""CREATE TABLE rc6_archived_events(
                guild INTEGER NOT NULL,event INTEGER NOT NULL,receipt TEXT NOT NULL,
                PRIMARY KEY(guild,event)) WITHOUT ROWID""")
            db.execute("""CREATE TABLE rc6_archived_applications(
                guild INTEGER NOT NULL,application INTEGER NOT NULL,receipt TEXT NOT NULL,
                PRIMARY KEY(guild,application)) WITHOUT ROWID""")
            db.execute("""CREATE TABLE rc6_reset_preparations(
                guild INTEGER NOT NULL,actor INTEGER NOT NULL,receipt TEXT NOT NULL,digest TEXT NOT NULL,
                backup TEXT NOT NULL,checksum TEXT NOT NULL,expires INTEGER NOT NULL,
                PRIMARY KEY(guild,actor,receipt)) WITHOUT ROWID""")
            db.execute("CREATE TABLE rc6_reset_revisions(guild INTEGER PRIMARY KEY, revision INTEGER NOT NULL)")
            db.execute("""CREATE TABLE rc6_reset_sync(
                guild INTEGER NOT NULL,kind TEXT NOT NULL,channel INTEGER NOT NULL,message INTEGER NOT NULL,
                attempt INTEGER NOT NULL DEFAULT 0,due INTEGER NOT NULL DEFAULT 0,revision INTEGER NOT NULL,
                PRIMARY KEY(guild,kind,channel,message)) WITHOUT ROWID""")
            db.execute("""CREATE VIEW rc6_visible_events AS SELECT e.* FROM events e WHERE NOT EXISTS(
                SELECT 1 FROM rc6_archived_events a WHERE a.guild=e.guild AND a.event=e.id)""")
            db.execute("""CREATE VIEW rc6_visible_recruitment AS SELECT r.* FROM recruitment r WHERE NOT EXISTS(
                SELECT 1 FROM rc6_archived_applications a WHERE a.guild=r.guild AND a.application=r.id)""")

    @staticmethod
    def _active_recruitment_milestones(db,guild):
        return [tuple(row) for row in db.execute("""SELECT r.id,r.interview_at,l.interview_finished
            FROM recruitment r LEFT JOIN application_lifecycle l ON l.application=r.id
            WHERE r.guild=? AND r.status IN ('pending','interview','processing') ORDER BY r.id""",(guild,))]

    @staticmethod
    def _full_reset_plan(db, guild):
        events = [tuple(row) for row in db.execute("""SELECT id,channel,message,event_type FROM rc6_visible_events
            WHERE guild=? AND state IN ('completed','cancelled') ORDER BY id""", (guild,))]
        applications = [tuple(row) for row in db.execute("""SELECT id,channel,message,status FROM rc6_visible_recruitment
            WHERE guild=? AND status IN ('accepted','rejected') ORDER BY id""", (guild,))]
        periods = [row[0] for row in db.execute("SELECT id FROM rc5_stat_periods WHERE guild=? ORDER BY id", (guild,))]
        preserved = {
            "events": db.execute("SELECT count(*) FROM events WHERE guild=? AND state='active'", (guild,)).fetchone()[0],
            "applications": db.execute("""SELECT count(*) FROM recruitment
                WHERE guild=? AND status IN ('pending','interview','processing')""", (guild,)).fetchone()[0],
            "members": db.execute("SELECT count(*) FROM directory_members WHERE guild=? AND family=1", (guild,)).fetchone()[0],
        }
        preserved["statements"] = db.execute("""SELECT
            (SELECT count(*) FROM rc4_settlements WHERE guild=? AND state IN ('exported','paid')) +
            (SELECT count(*) FROM capt_sheets WHERE guild=? AND state IN ('approved','exported','paid')) +
            (SELECT count(*) FROM manual_payouts WHERE guild=? AND state IN ('approved','exported','paid')) +
            (SELECT count(*) FROM bonus_exports b JOIN events e ON e.id=b.event WHERE e.guild=?) +
            (SELECT count(*) FROM contract_payouts c JOIN events e ON e.id=c.event WHERE e.guild=?)""",
            (guild,)*5).fetchone()[0]
        removed = {"events": len(events), "applications": len(applications), "periods": len(periods)}
        milestones=FullStatisticsReset._active_recruitment_milestones(db,guild)
        digest = sha256(json.dumps([guild,events,applications,periods,preserved,milestones]).encode()).hexdigest()
        return events, applications, {"digest": digest, "category": "Полный сброс", "preserved": preserved,
                                      "removed": removed, "count": sum(removed.values())}

    @staticmethod
    def _check_reset_receipt(receipt):
        if not isinstance(receipt, str) or not re.fullmatch("[0-9a-f]{32}", receipt):
            raise ValueError("Откройте новое окно подтверждения.")

    @staticmethod
    def _reset_checksum(path):
        with Path(path).open("rb") as stream:
            return file_digest(stream, "sha256").hexdigest()

    def prepare_full_reset(self, guild, actor, receipt, digest):
        self._check_reset_receipt(receipt)
        with self.db() as db:
            db.execute("BEGIN")
            if self._full_reset_plan(db, guild)[2]["digest"] != digest:
                raise ValueError("Состав данных изменился. Откройте новый предпросмотр.")
        source = Path(self.path)
        try:
            backup = bundle(source, source.parent/"backups")
            with TemporaryDirectory(dir=backup.parent) as folder:
                restore_bundle(backup, Path(folder)/"restored")
            checksum = self._reset_checksum(backup)
        except (OSError, ValueError, sqlite3.Error, tarfile.TarError, KeyError):
            with self.db() as db:
                self._log(db, guild, None, actor, "Полный сброс · ошибка проверки резервной копии")
            raise ValueError("Резервная копия не прошла проверку. Сброс недоступен.") from None
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if self._full_reset_plan(db, guild)[2]["digest"] != digest:
                raise ValueError("Состав данных изменился. Откройте новый предпросмотр.")
            db.execute("DELETE FROM rc6_reset_preparations WHERE expires<?", (int(time.time()),))
            db.execute("""INSERT INTO rc6_reset_preparations VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(guild,actor,receipt) DO NOTHING""",
                       (guild,actor,receipt,digest,str(backup),checksum,int(time.time())+600))
            stored = db.execute("""SELECT digest,backup,checksum FROM rc6_reset_preparations
                WHERE guild=? AND actor=? AND receipt=?""", (guild,actor,receipt)).fetchone()
            if stored["digest"] != digest:
                raise ValueError("Откройте новое окно подтверждения.")
        return {"backup": stored["backup"], "sha256": stored["checksum"]}

    def apply_full_reset(self, guild, actor, receipt, digest, confirmation):
        self._check_reset_receipt(receipt)
        if confirmation != "СБРОС":
            raise ValueError("Введите СБРОС для подтверждения.")
        with self.db() as db:
            previous = self._statistics_receipt(db,guild,actor,receipt,digest)
            if previous is not None:
                return previous
            prep = db.execute("""SELECT * FROM rc6_reset_preparations
                WHERE guild=? AND actor=? AND receipt=?""", (guild,actor,receipt)).fetchone()
        if not prep or prep["digest"] != digest or prep["expires"] < time.time():
            raise ValueError("Проверьте резервную копию для текущего предпросмотра.")
        try:
            valid = self._reset_checksum(prep["backup"]) == prep["checksum"]
        except OSError:
            valid = False
        if not valid:
            raise ValueError("Контрольная сумма резервной копии изменилась. Сброс отменён.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = self._statistics_receipt(db,guild,actor,receipt,digest)
            if previous is not None:
                return previous
            events, applications, plan = self._full_reset_plan(db, guild)
            if digest != plan["digest"]:
                raise ValueError("Состав данных изменился. Подготовьте новый предпросмотр и копию.")
            db.executemany("INSERT INTO rc6_archived_events VALUES(?,?,?)",
                           ((guild, number, receipt) for number,*_ in events))
            db.executemany("INSERT INTO rc6_archived_applications VALUES(?,?,?)",
                           ((guild, number, receipt) for number,*_ in applications))
            exclusions = ((guild, category, number, 0) for number,_,_,kind in events
                          for category in (kind,"attendance","callers","rating","history"))
            db.executemany("INSERT OR IGNORE INTO rc5_stat_exclusions VALUES(?,?,?,?)", exclusions)
            db.executemany("INSERT OR IGNORE INTO rc5_stat_exclusions VALUES(?,?,?,0)",
                           ((guild, category, number) for number,*_ in applications
                            for category in ("recruiters","recruiter_interview")))
            for number,started,finished in self._active_recruitment_milestones(db,guild):
                for category, timestamp in (("recruiter_created",True),("recruiter_started",started),
                                            ("recruiter_finished",finished)):
                    if timestamp:
                        db.execute("INSERT OR IGNORE INTO rc5_stat_exclusions VALUES(?,?,?,0)",
                                   (guild,category,number))
            db.execute("DELETE FROM rc5_stat_periods WHERE guild=?", (guild,))
            for kind, rows in (("event",events),("application",applications)):
                for _,channel,message,_ in rows:
                    if channel and message:
                        self._queue_reset_sync(db,guild,kind,channel,message)
            self._queue_reset_sync(db,guild,"panels")
            db.execute("""INSERT INTO rc6_reset_revisions VALUES(?,1)
                ON CONFLICT(guild) DO UPDATE SET revision=revision+1""",(guild,))
            result = plan | {"backup":prep["backup"],"sha256":prep["checksum"],"discord_pending":True}
            db.execute("INSERT INTO rc5_stat_resets VALUES(?,?,?,?,?,?)",
                       (guild,actor,receipt,digest,int(time.time()),json.dumps(result)))
            db.execute("DELETE FROM rc6_reset_preparations WHERE guild=? AND actor=? AND receipt=?", (guild,actor,receipt))
            self._log(db,guild,None,actor,
                      f"Полный сброс · {receipt} · {plan['removed']} · SHA-256 {prep['checksum']} · Успешно")
            return result

    @staticmethod
    def _queue_reset_sync(db,guild,kind,channel=0,message=0):
        db.execute("""INSERT INTO rc6_reset_sync(guild,kind,channel,message,revision) VALUES(?,?,?,?,?)
            ON CONFLICT(guild,kind,channel,message) DO UPDATE SET attempt=0,due=0,revision=excluded.revision""",(guild,kind,channel,message,time.time_ns()))

    def reset_revision(self, guild=None):
        with self.db() as db:
            return db.execute("""SELECT COALESCE(sum(revision),0) FROM rc6_reset_revisions
                WHERE ? IS NULL OR guild=?""",(guild,guild)).fetchone()[0]

    def reset_sync_jobs(self):
        with self.db() as db:
            return [dict(row) for row in db.execute("""SELECT * FROM rc6_reset_sync WHERE due<=?
                ORDER BY kind='panels' DESC,due,guild,kind,channel,message LIMIT 12""",(int(time.time()),))]

    def settle_reset_sync(self, guild, kind, channel, message, attempt, revision, success):
        with self.db() as db:
            key = (guild,kind,channel,message,attempt,revision)
            where = " WHERE guild=? AND kind=? AND channel=? AND message=? AND attempt=? AND revision=?"
            if success:
                db.execute("DELETE FROM rc6_reset_sync"+where,key)
            else:
                db.execute("UPDATE rc6_reset_sync SET attempt=attempt+1,due=?"+where,
                           (int(time.time())+min(300,5*2**min(attempt,6)),*key))
