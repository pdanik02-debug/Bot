import base64
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from majestic import maintenance as client
from scripts import manager_inspect as probe, manager_replace as replace
from scripts.server_backup import bundle

TAG = "v4.1.0-rc.13.1"
OLD = "eb1e8c85bfd4d3842965a554ab9ad3d0a80a37004631fe96e4d035235e318f3e"


def inventory():
    return dict(system="ubuntu", ubuntu="24.04", python="3.12.3", api=True,
                version="4.1.0-rc.13", ssh=True, cramer=True, writable=True, previous={},
                helper=dict(sha=OLD, safe=True), dependency=dict(sha=probe.DEPENDENCY,safe=True),
                tags=["v4.1.0-rc.13","v4.1.0-rc.14"], recovery=False, switching=False,
                backup_error=False, events=[])


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.key = self.root/"key"
        self.client = client.Admin("root@lab.example",22,self.key)

    def test_audit_entries_are_filtered_by_host_and_do_not_display_raw_log(self):
        import logging
        log = self.root/"manager.log"
        handler = logging.FileHandler(log,encoding="utf8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        before = client.AUDIT.level
        client.AUDIT.addHandler(handler)
        client.AUDIT.setLevel(logging.INFO)
        try:
            client.record_event("operator@lab.example",22,"tag_rejected",False)
            client.record_event("operator@other.example",22,"stage",True)
            client.AUDIT.error("password=secret")
        finally:
            client.AUDIT.removeHandler(handler)
            client.AUDIT.setLevel(before)
            handler.close()
        rows = client.history(self.root,"root@lab.example","22")
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0][1:3],["Staging",3])
        self.assertNotIn("secret",str(rows))
        self.assertFalse(client.history(self.root,"root@lab.example","23"))

    def test_absent_key_and_bad_tag_no_connection(self):
        with patch("subprocess.run") as run:
            with self.assertRaisesRegex(ValueError,"ключа"):
                self.client.call("inspect",TAG)
            with self.assertRaisesRegex(ValueError,"RELEASE_TAG"):
                self.client.call("inspect","v4.1.0-rc.13;")
            run.assert_not_called()

    def test_connection_flags_and_safe_errors(self):
        self.key.touch()
        with patch("subprocess.run") as run:
            run.return_value = Mock(returncode=0,stdout=b'{"api":true}')
            self.assertTrue(self.client.call("inspect",TAG)["api"])
            args = run.call_args.args[0]
            self.assertIn("StrictHostKeyChecking=yes",args)
            self.assertIn("ClearAllForwardings=yes",args)
            source = run.call_args.kwargs["input"]
            compile(source,"inspect","exec")
            self.assertNotIn(b"os.replace(",source)
            for msg,reason in ((b"Permission denied token=secret","отклонил"),
                               (b"connection refused","недоступен"),(b"Host key verification failed","хоста")):
                run.return_value = Mock(returncode=255,stderr=msg)
                with self.assertRaisesRegex(ValueError,reason) as error:
                    self.client.call("inspect",TAG)
                self.assertNotIn("secret",str(error.exception))
            run.side_effect = subprocess.TimeoutExpired("ssh",70)
            with self.assertRaisesRegex(ValueError,"ответа"):
                self.client.call("inspect",TAG)

    def test_installer_source_is_only_sent_after_explicit_operation(self):
        self.key.touch()
        with patch("subprocess.run",return_value=Mock(returncode=0,stdout=b'{}')) as run:
            self.client.call("install",TAG,OLD,probe.EXPECTED)
            source = run.call_args.kwargs["input"]
            compile(source, "install", "exec")
            self.assertIn(base64.b64encode(client.candidate()),source)

    def test_no_secret_in_journal(self):
        for ident in ("sshd","cramer-manager"):
            for msg in ("Accepted publickey root token=secret","password:secret","private key\nsecret",
                        "backup failed secret","restore failed secret","staging failed secret"):
                event = probe.classify({"SYSLOG_IDENTIFIER":ident,"MESSAGE":msg,"PRIORITY":"3",
                                        "__REALTIME_TIMESTAMP":"1000000"})
                self.assertNotIn("secret", str(event))
                self.assertIn(event[1],probe.CATEGORIES)

    def test_read_only_diagnosis_and_incompatible_helper(self):
        peer = Mock()
        peer.call.return_value = inventory()
        with patch.object(client,"release_check",side_effect=ValueError("GITHUB_HTTP_403: secret")):
            rows,info = client.diagnose(peer,TAG)
        peer.call.assert_called_once_with("inspect",TAG)
        statuses = {key:status for key,status,_ in rows}
        self.assertEqual(statuses[TAG],"FAIL")
        self.assertEqual(statuses["Staging"],"SKIPPED")
        self.assertEqual(statuses["GitHub API"],"FAIL")
        self.assertNotIn("secret",str(rows))
        self.assertEqual(client.plan(info),(OLD,probe.EXPECTED))
        info["helper"]["sha"]="0"*64
        with self.assertRaises(ValueError):
            client.plan(info)

    def test_archive_restore_in_memory_and_corruption(self):
        db = self.root/"main.sqlite3"
        with sqlite3.connect(db) as conn:
            conn.executescript("PRAGMA user_version=19; CREATE TABLE fixture(id INTEGER);")
        conn.close()
        archive = bundle(db,self.root/"copies")
        before = archive.read_bytes()
        self.assertEqual(probe.verify_memory(archive),"PASS")
        self.assertEqual(before,archive.read_bytes())
        archive.write_bytes(before[:50])
        self.assertEqual(probe.verify_memory(archive),"FAIL")

    def test_bad_local_candidate_blocked(self):
        (self.root/"manager_helper.py").write_text("invalid")
        with patch.object(client,"ROOT",self.root),self.assertRaisesRegex(ValueError,"SHA-256"):
            client.plan(inventory())

    def test_failed_backup_and_wrong_target_block_install(self):
        for field in ("writable","api"):
            with self.assertRaises(ValueError):
                client.plan(inventory()|{field:False})
        with self.assertRaises(ValueError):
            client.plan(inventory()|{"recovery":True})
        with self.assertRaises(ValueError):
            client.plan(inventory(),True)

    @unittest.skipUnless(os.name=="posix","Atomic Linux helper replacement")
    def test_temporary_install_recheck_and_rollback_failures(self):
        target = self.root/"cramer-manager"
        backup = self.root/".previous"
        target.write_bytes(b"# earlier helper\n")
        target.chmod(0o755)
        old = hashlib.sha256(target.read_bytes()).hexdigest()
        (self.root/"manager").mkdir()
        dependency = self.root/"server_backup.py"
        dependency.write_bytes((client.ROOT/"server_backup.py").read_bytes().replace(b"\r\n",b"\n"))
        dependency.chmod(0o644)
        data = base64.b64encode(client.candidate()).decode()
        def check(path, mode, digest):
            return (path.is_file() and path.stat().st_mode & 0o777==mode
                    and hashlib.sha256(path.read_bytes()).hexdigest()==digest)
        with patch.multiple(replace, TARGET=target, BACKUP=backup, APP=self.root,
                            REVISIONS={old:"test",probe.EXPECTED:"new"},trusted_files=lambda:True, safe_directory=lambda path:True,
                            checked=check, inventory=Mock(return_value=inventory()), audit=Mock()):
            def install():
                return replace.transaction("install",TAG,old,probe.EXPECTED,data)
            def rollback():
                return replace.transaction("rollback",TAG,probe.EXPECTED,old,"")
            with patch.object(replace,"atomic_file",side_effect=OSError):
                self.assertEqual(install()["error"],"backup")
            self.assertTrue(check(target,0o755,old))
            original = os.replace
            def fail_target(src,dst):
                if dst==target:
                    raise OSError
                original(src,dst)
            with patch("os.replace",side_effect=fail_target):
                self.assertEqual(install()["error"],"install")
            self.assertTrue(check(target,0o755,old))
            self.assertEqual(install(),{"installed":probe.EXPECTED})
            self.assertTrue(check(target,0o755,probe.EXPECTED))
            self.assertTrue(check(backup,0o600,old))
            with patch("os.replace",side_effect=OSError):
                self.assertEqual(rollback()["error"],"rollback")
            self.assertTrue(check(target,0o755,probe.EXPECTED))
            self.assertEqual(rollback(),{"installed":old})
            self.assertTrue(check(target,0o755,old))

class MaintenanceUiTests(unittest.TestCase):
    def test_confirm_cancel_profile_invalidation_and_repeat(self):
        from PySide6.QtWidgets import QApplication, QInputDialog
        from majestic.server_manager import ManagerWindow
        app = QApplication.instance() or QApplication([])
        window = ManagerWindow(auto_connect=False)
        self.addCleanup(window.deleteLater)
        window.nav.setCurrentRow(6)
        view = window.maintenance
        view.host.setText("root@lab.example")
        view.port.setText("22")
        window.tag.setText(TAG)
        peer = Mock(target="root@lab.example")
        new = inventory() | {"tags":list(probe.TAGS), "order":True,
                             "helper":{"safe":True,"sha":probe.EXPECTED},
                             "previous":{"safe":True,"sha":OLD}}
        peer.call.side_effect = [inventory(), {"installed":probe.EXPECTED}, new]
        def task(name,run,done,**kwargs):
            done(run(None,None,None))
        with patch.object(window,"task",task),patch.object(view,"connection",return_value=peer), \
                patch.object(client,"release_check",return_value=("a","b")), \
                patch.object(QInputDialog,"getText",side_effect=[("",False),("УСТАНОВИТЬ root@lab.example",True)]):
            view.start()
            self.assertTrue(view.install.isEnabled())
            view.change(False)
            self.assertEqual(peer.call.call_count,1)
            view.change(False)
            self.assertEqual([c.args[0] for c in peer.call.call_args_list],["inspect","install","inspect"])
            self.assertTrue(view.undo.isEnabled())
            self.assertFalse(view.install.isEnabled())
            view.host.setText("root@another.example")
            self.assertFalse(view.undo.isEnabled())
            self.assertFalse(view.report)
            app.processEvents()
