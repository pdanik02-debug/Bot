from contextlib import closing
from io import BytesIO
from pathlib import Path
import json
import os
import sqlite3
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

from majestic.manager_protocol import ManagerConnection, ssh_arguments
from scripts.manager_helper import Manager, KnownError, arguments


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root=Path(self.temporary.name)
        app,state,config=(self.root/part for part in ("app","state","config"))
        for path in (app,state,config):
            path.mkdir()
        self.manager=Manager(app,state,config,app/"manager")
        self.manager.releases.mkdir()
        self.old=self.make_version("v4.0.0-rc.6")
        self.new=self.make_version("v4.1.0-rc.1")
        if os.name=="posix":
            self.manager.current.symlink_to(self.old,target_is_directory=True)
        with closing(sqlite3.connect(self.manager.database)) as db:
            db.executescript("PRAGMA user_version=19; CREATE TABLE history(id INTEGER PRIMARY KEY); INSERT INTO history VALUES(42)")
        (config/"manager-enable-switch").touch()
        self.manager.service_access=Mock()
        self.manager.service_state=Mock(return_value="active")
        self.manager.service=Mock()

    def make_version(self, tag):
        folder=self.manager.releases/tag
        folder.mkdir()
        (folder/".cramer-manager.json").write_text(json.dumps({"tag":tag,"staging":"PASS","schema":19}))
        return folder

    def test_old_and_new_backup_status_persists(self):
        from scripts.server_backup import bundle
        old=bundle(self.manager.database,self.manager.backup_dir)
        self.assertIsNone(self.manager.backups()[0].get("restore"))
        self.manager.verify(old.name)
        new=self.manager.backup()
        rows={item["file"]:item for item in self.manager.backups()}
        self.assertEqual(rows[old.name]["restore"],"PASS")
        self.assertEqual(rows[new["file"]]["restore"],"PASS")

    def test_operation_allowlist_and_ssh_host_key(self):
        cmd=ssh_arguments("operator@example.test",22)
        self.assertIn("StrictHostKeyChecking=yes",cmd)
        self.assertIn("ForwardAgent=no",cmd)
        self.assertEqual(cmd[-1],"sudo -n /usr/local/sbin/cramer-manager")
        for target in ("root@example.test","x@-ProxyCommand","x@host;whoami"):
            with self.assertRaises(ValueError):
                ssh_arguments(target,22)
        self.assertRaises(ValueError,ManagerConnection("x@host").request,"exec",command="anything")
        for op,extra in (("logs",{"minutes":True,"level":6}),("stage",{"tag":"../../host"}),
                         ("download",{"backup":"../../../main.sqlite3","recipient":"x"}),
                         ("overview",{"command":"arbitrary"})):
            with self.subTest(op=op), self.assertRaises(KnownError):
                arguments({"protocol":1,"operation":op,"arguments":extra})

    def test_archive_rejects_symlink_traversal_and_special_files(self):
        for name, kind in (("../evil",tarfile.REGTYPE),("majestic/link",tarfile.SYMTYPE),
                           ("majestic/socket",tarfile.FIFOTYPE)):
            with self.subTest(name=name):
                archive=self.root/"input.tar.gz"
                with tarfile.open(archive,"w:gz") as output:
                    item=tarfile.TarInfo(name)
                    item.type=kind
                    output.addfile(item,BytesIO())
                with self.assertRaises(KnownError):
                    self.manager.extract(archive,self.root/"target")

    def test_log_response_lists_time_and_levels_without_raw_message(self):
        hidden="discord bot token secret Authorization Bearer PASSWORD"
        row={"PRIORITY":"3","__REALTIME_TIMESTAMP":"120000000","MESSAGE":hidden,"_PID":"250"}
        self.manager.run=Mock(return_value=Mock(stdout=json.dumps(row).encode()))
        result=self.manager.logs(60,6)
        self.assertNotIn(hidden,str(result))
        self.assertEqual(result,[{"timestamp":120,"level":3,"message":"Текст скрыт"}])

    @unittest.skipUnless(os.name=="posix","File switch tested on Ubuntu/Linux")
    def test_activate_requires_plan_and_reverts_on_failed_health(self):
        snapshot=self.manager.backup()
        self.assertEqual(snapshot["schema"],19)
        (self.manager.config/"manager-enable-switch").unlink()
        with self.assertRaisesRegex(KnownError,"отключено"):
            self.manager.plan(self.new.name,snapshot["file"],"activate")
        (self.manager.config/"manager-enable-switch").touch()
        plan=self.manager.plan(self.new.name,snapshot["file"],"activate")
        with self.assertRaisesRegex(KnownError,"План устарел"):
            self.manager.activate(plan["receipt"],self.old.name)
        self.assertEqual(self.manager.current.resolve(),self.old)
        self.manager.wait_health=Mock(side_effect=[KnownError("FAILED"),None])
        with patch("pwd.getpwnam",return_value=Mock(pw_uid=os.getuid(),pw_gid=os.getgid())):
            with self.assertRaisesRegex(KnownError,"Восстановлена версия"):
                self.manager.activate(plan["receipt"],self.new.name)
        self.assertEqual(self.manager.current.resolve(),self.old)
        with closing(sqlite3.connect(self.manager.database)) as db:
            self.assertEqual(db.execute("select id from history").fetchall(),[(42,)])
        with self.assertRaisesRegex(KnownError,"недоступен"):
            self.manager.activate(plan["receipt"],self.new.name)

    @unittest.skipUnless(os.name=="posix","File switch tested on Ubuntu/Linux")
    def test_success_and_explicit_rollback_restore_selected_snapshot(self):
        (self.manager.state/"attachments").mkdir()
        attachment=self.manager.state/"attachments"/"image.txt"
        attachment.write_text("old")
        first=self.manager.backup()
        self.manager.wait_health=Mock()
        plan=self.manager.plan(self.new.name,first["file"],"activate")
        self.assertEqual(self.manager.activate(plan["receipt"],self.new.name)["active"],self.new.name)
        with closing(sqlite3.connect(self.manager.database)) as db:
            db.execute("INSERT INTO history VALUES(99)")
            db.commit()
        attachment.write_text("new")
        plan=self.manager.plan(self.old.name,first["file"],"rollback")
        with patch("pwd.getpwnam",return_value=Mock(pw_uid=os.getuid(),pw_gid=os.getgid())):
            rolled=self.manager.rollback(plan["receipt"],self.old.name)
        self.assertEqual(self.manager.current.resolve(),self.old)
        self.assertEqual(attachment.read_text(),"old")
        with closing(sqlite3.connect(self.manager.database)) as db:
            self.assertEqual(db.execute("select id from history").fetchall(),[(42,)])
        self.assertEqual(self.manager.verify(rolled["final_backup"]["file"])["schema"],19)
