"""Exercise the actual maintenance buttons, background Job and queued Qt callbacks."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from majestic.maintenance import Admin
from majestic.server_manager import ManagerWindow
from scripts.manager_inspect import EXPECTED, DEPENDENCY


def earlier():
    return dict(helper={"sha":"eb1e8c85bfd4d3842965a554ab9ad3d0a80a37004631fe96e4d035235e318f3e","safe":True},
                dependency={"sha":DEPENDENCY,"safe":True}, previous={}, system="ubuntu",
                ubuntu="24.04", python="3.12.3", api=True, version="4.1.0-rc.13", writable=True,
                recovery=False)


class PlanButtons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.key = Path(directory.name)/"fixture"
        self.key.touch()
        settings = QSettings(directory.name+"/manager.ini",QSettings.Format.IniFormat)
        with patch("majestic.server_manager.QSettings",return_value=settings):
            self.window = ManagerWindow(auto_connect=False)
        self.addCleanup(self.window.deleteLater)
        self.window.nav.setCurrentRow(6)
        self.view = self.window.maintenance
        self.view.host.setText("root@lab.example")
        self.view.port.setText("22")
        self.view.factory = lambda host,port:Admin(host,port,self.key)
        self.window.tag.setText("v4.1.0-rc.13.1")
        self.window.show()

    def click(self, response, retry=False):
        page = self.view
        with patch("majestic.maintenance.subprocess.run") as ssh:
            if isinstance(response,Exception):
                ssh.side_effect = response
            else:
                ssh.return_value = response
            button = page.retry_button if retry else page.plan_button
            self.assertTrue(button.isEnabled() and button.isVisible())
            button.click()
            self.assertEqual(page.tabs.currentIndex(),2)
            self.assertIsNotNone(self.window.job)
            self.assertFalse(page.plan_button.isEnabled())
            self.assertEqual(page.progress.value(),1)
            deadline = time.monotonic()+6
            while self.window.job and time.monotonic()<deadline:
                self.app.processEvents()
                time.sleep(.003)
            self.app.processEvents()
            self.assertIsNone(self.window.job)
            self.assertTrue(page.plan_button.isEnabled())
            ssh.assert_called_once()
            payload = ssh.call_args.kwargs["input"]
            if page.host.text().startswith("root@"):
                self.assertIn(b"full=False",payload)
                self.assertNotIn(b"transaction(",payload)
                self.assertNotIn(b"os.replace(",payload)
            else:
                self.assertEqual(json.loads(payload),{"protocol":1,"operation":"overview","arguments":{}})
                self.assertIn("cramer-operator@lab.example",ssh.call_args.args[0])
        log = page.operation_log.toPlainText()
        self.assertIn(page.plan_status.text(),log)
        self.assertNotIn("secret",log)
        return log

    def response(self,info):
        return subprocess.CompletedProcess([],0,json.dumps(info).encode(),b"")

    def denied(self,reply,expected):
        text = self.click(reply)
        self.assertIn(expected,text)
        self.assertIn(expected,self.window.status.text())
        self.assertTrue(self.view.retry_button.isVisible())
        self.assertFalse(self.view.install.isEnabled() or self.view.undo.isEnabled())
        self.assertEqual(self.view.plans,{})

    def test_success_and_revalidation(self):
        log = self.click(self.response(earlier()))
        self.assertIn("План готов",log)
        for number in range(1,8):
            self.assertIn(f"{number}/7",log)
        self.assertTrue(self.view.install.isEnabled())
        self.assertIn(EXPECTED,self.view.instructions.toPlainText())
        self.denied(self.response({}),"INVALID_RESPONSE")

    def test_timeout_then_retry(self):
        self.denied(subprocess.TimeoutExpired("ssh",70),"SSH_TIMEOUT")
        self.assertIn("План готов",self.click(self.response(earlier()),True))

    def test_report_retains_checks_events_and_errors_after_retry(self):
        event = ["2026-01-01","Manager",3,"Ошибка"]
        info = earlier() | {"events":[event],"private":"secret"}
        self.view.present(([("API","FAIL","Нет ответа"),("Staging","SKIPPED","Чтение")],info))
        self.denied(subprocess.TimeoutExpired("ssh",70),"SSH_TIMEOUT")
        self.click(self.response(earlier()),True)
        path = self.key.with_suffix(".json")
        with patch("majestic.maintenance_ui.QFileDialog.getSaveFileName",return_value=(str(path),"")):
            self.view.export_button.click()
        data = json.loads(path.read_text(encoding="utf8"))
        self.assertNotIn("secret",str(data))
        self.assertIn(event,data["events"])
        self.assertEqual(data["checks"][1][1],"SKIPPED")
        self.assertEqual(len(data["errors"]),3)
        self.assertIn("SSH_TIMEOUT",data["errors"][1]["detail"])
        self.assertEqual(data["runs"][-1]["backup_state"],"planned")
        self.assertEqual(data["target"]["sha"],EXPECTED)
        self.assertFalse(self.view.undo.isEnabled())
        self.view.port.setText("2222")
        self.assertFalse(self.view.report_data()["runs"])

    def test_backup_policy(self):
        old = earlier()["helper"]
        self.click(self.response(earlier() | {"previous":old}))
        self.assertTrue(self.view.install.isEnabled())
        self.assertFalse(self.view.undo.isEnabled())
        self.denied(self.response(earlier() | {"backup_present":True}),"Перезапись запрещена")
        new = earlier() | {"helper":{"sha":EXPECTED,"safe":True}}
        self.click(self.response(new))
        self.assertFalse(self.view.undo.isEnabled())
        self.assertEqual(self.view.report_data()["runs"][-1]["backup_state"],"missing")
        self.click(self.response(new | {"previous":old}))
        self.assertTrue(self.view.undo.isEnabled())
        self.assertEqual(self.view.plans[True],(EXPECTED,old["sha"]))

    def test_permission_denied(self):
        self.denied(subprocess.CompletedProcess([],1,b"",b"Permission denied secret"),"PERMISSION_DENIED")

    def test_sudo_absent(self):
        self.view.host.setText("cramer-operator@lab.example")
        self.denied(subprocess.CompletedProcess([],127,b"",b"sh: sudo: not found"),"SUDO_MISSING")

    def test_sudo_denied(self):
        self.view.host.setText("cramer-operator@lab.example")
        self.denied(subprocess.CompletedProcess([],1,b"",b"sudo: a password is required"),"SUDO_DENIED")

    def test_operator_success_does_not_authorize_helper_changes(self):
        self.view.host.setText("cramer-operator@lab.example")
        self.denied(self.response({"protocol":1,"result":{"active":"v4.1.0-rc.13","systemd":"active"}}),
                    "OPERATOR_LIMIT")
        self.assertIn("Доступ к overview подтверждён",self.view.operation_log.toPlainText())

    def test_checksum_mismatch(self):
        self.denied(self.response(earlier()|{"helper":{"sha":"0"*64,"safe":True}}),"SHA_MISMATCH")

    def test_incompatible(self):
        self.denied(self.response(earlier()|{"version":"3.1.0"}),"INCOMPATIBLE")

    def test_invalid_response(self):
        self.denied(self.response(["unexpected"]),"INVALID_RESPONSE")

    def test_worker_exception(self):
        self.denied(RuntimeError("secret"),"WORKER_ERROR")

    def test_up_to_date(self):
        text = self.click(self.response(earlier()|{"helper":{"sha":EXPECTED,"safe":True}}))
        self.assertIn("Замена не требуется",text)
        self.assertFalse(self.view.install.isEnabled())
