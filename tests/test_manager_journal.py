"""Operator logs from a Qt click through the SSH transport to protocol-1 parsing."""
import json
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from majestic.server_manager import ManagerWindow
from scripts.manager_helper import Manager, arguments


def reply(value, stderr=b""):
    return subprocess.CompletedProcess([],0,json.dumps(value).encode(),stderr)


class JournalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        settings = QSettings(folder.name+"/journal.ini",QSettings.Format.IniFormat)
        with patch("majestic.server_manager.QSettings",return_value=settings):
            self.window = ManagerWindow(auto_connect=False)
        self.addCleanup(self.window.deleteLater)
        self.window.target.setText("cramer-operator@lab.example")
        self.window.port.setText("22")
        self.window.nav.setCurrentRow(5)

    def run_click(self, response, retry=False):
        w = self.window
        with patch("majestic.manager_protocol.subprocess.run") as ssh:
            if isinstance(response, BaseException) or callable(response):
                ssh.side_effect=response
            else:
                ssh.return_value=response
            (w.retry_logs if retry else w.load_logs).click()
            limit = time.monotonic()+5
            while w.job and time.monotonic()<limit:
                self.app.processEvents()
                time.sleep(0.005)
            self.app.processEvents()
            self.assertIsNone(w.job)
            ssh.assert_called_once()
            self.assertEqual(ssh.call_args.args[0][-2:],
                             ["cramer-operator@lab.example","sudo -n /usr/local/sbin/cramer-manager"])
            self.assertEqual(json.loads(ssh.call_args.kwargs["input"])["operation"],"logs")
        self.assertNotIn("Откройте журнал",w.status.text())
        return w.log_details.toPlainText()

    def failure(self, response, code):
        text=self.run_click(response)
        self.assertIn(code,text)
        self.assertIn(code,self.window.log_empty.text())
        self.assertIn(code,self.window.status.text())
        self.assertIn("cramer-operator@lab.example",text)
        self.assertTrue(self.window.copy_logs.isEnabled())
        self.assertEqual(self.window.log_table.rowCount(),0)
        self.assertNotIn("secret",text)
        self.assertTrue(self.window.retry_logs.isEnabled())

    def test_ssh_authentication_and_copy(self):
        stderr=(b"debug1: Offering public key: secret RSA SHA256:"+b"A"*43+
                b" explicit\noperator: Permission denied (publickey).")
        self.failure(subprocess.CompletedProcess([],255,b"",stderr),"SSH_AUTH")
        self.window.copy_logs.click()
        self.assertEqual(self.app.clipboard().text(),self.window.log_details.toPlainText())
        self.assertIn("SHA256:",self.app.clipboard().text())

    def test_permissions(self):
        self.failure(subprocess.CompletedProcess([],1,b"",b"sudo: a password is required"),"SUDO_DENIED")
        self.failure(subprocess.CompletedProcess([],1,b"",b"Permission denied"),"PERMISSION_DENIED")
        self.failure(reply({"protocol":1,"error":"PermissionError: secret"}),"LOG_PERMISSION")

    def test_timeout(self):
        self.failure(subprocess.TimeoutExpired("ssh",35),"SSH_TIMEOUT")
        self.failure(reply({"protocol":1,"error":"COMMAND_TIMEOUT: secret"}),"LOG_TIMEOUT")

    def test_missing_file(self):
        self.failure(reply({"protocol":1,"error":"FileNotFoundError: secret"}),"LOG_MISSING")
        self.failure(FileNotFoundError(),"SSH_MISSING")

    def test_invalid_response(self):
        self.failure(subprocess.CompletedProcess([],0,b"secret",b""),"INVALID_JSON")
        self.failure(reply({"protocol":1}),"INVALID_RESPONSE")
        self.failure(reply({"protocol":1,"result":[{"level":3}]}),"INVALID_EVENT")
        self.failure(reply({"protocol":2,"result":[]}),"PROTOCOL")
        self.failure(reply({"protocol":1,"error":"secret"}),"HELPER_ERROR")

    def test_empty_logs_and_retry(self):
        self.failure(subprocess.CompletedProcess([],255,b"",b"Connection refused"),"SSH_REFUSED")
        text=self.run_click(reply({"protocol":1,"result":[]}),retry=True)
        self.assertIn("нет событий",text)
        self.assertFalse(self.window.log_failed)
        self.assertFalse(self.window.copy_logs.isEnabled())
        self.assertNotIn("SSH_REFUSED",text)

    def test_supplied_profile_never_switched(self):
        self.window.target.setText("root@lab.example")
        with patch("subprocess.run") as run:
            self.window.logs()
            run.assert_not_called()
        self.assertIn("SSH_PROFILE",self.window.log_details.toPlainText())
        self.assertEqual(self.window.target.text(),"root@lab.example")

    def test_unexpected_exception(self):
        self.failure(RuntimeError("secret"),"LOG_CLIENT · RuntimeError")

    def test_helper_to_table_and_audit_failure(self):
        def ssh(cmd, **kwargs):
            op,values = arguments(json.loads(kwargs["input"]))
            self.assertEqual(op,"logs")
            manager = object.__new__(Manager)
            line = dict(PRIORITY="3",__REALTIME_TIMESTAMP="1700000000000000",
                        _PID="1",MESSAGE="Started cramer.service.")
            manager.run=Mock(return_value=Mock(stdout=json.dumps(line).encode()))
            response=manager.logs(**values)
            self.assertIn("cramer.service",manager.run.call_args.args)
            return reply({"protocol":1,"result":response})
        with patch("majestic.server_manager.record_event",side_effect=OSError("secret")):
            text=self.run_click(ssh)
            self.assertIn("аудит недоступен",text)
            self.assertEqual(self.window.log_table.item(0,2).text(),"Started cramer.service.")
            self.failure(subprocess.CompletedProcess([],255,b"",b"Permission denied (publickey)"),"SSH_AUTH")
