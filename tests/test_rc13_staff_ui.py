from unittest import TestCase
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication
from majestic.staff_ui import StaffWindow, staff_origin


class StaffUiTests(TestCase):
    def test_endpoint_is_an_https_origin_without_credentials(self):
        self.assertEqual(staff_origin("https://staff.example:8444").port(), 8444)
        for value in ("http://staff.example", "https://user:secret@staff.example", "https://staff.example/?x=1",
                      "https://staff.example/staff", "https://@staff.example"):
            with self.assertRaises(ValueError, msg=value):
                staff_origin(value)

    def test_loading_concrete_guild_and_signout_remove_local_records(self):
        app = QApplication.instance() or QApplication([])
        window = StaffWindow()
        window.request = Mock()
        window.token = "temporary-session"
        window.load_guilds([{"id": "17", "name": "Test"}])
        path, callback = window.request.call_args.args
        self.assertEqual(path, "guilds/17/overview")
        callback({"event_count": 2, "open_applications": 3})
        self.assertEqual(window.metrics["event_count"].text(), "2")
        window.sign_out(send=False)
        self.assertEqual((window.token, window.rows, window.guild.count()), ("", [], 0))
        self.assertEqual(window.metrics["event_count"].text(), "—")
        self.assertEqual(window.upcoming.text(), "")
        window.close()
        app.processEvents()

    def test_logout_while_decision_dialog_is_open_drops_request(self):
        app = QApplication.instance() or QApplication([])
        window = StaffWindow()
        window.request = Mock()
        window.token = "temporary-session"
        window.load_guilds([{"id": "17", "name": "Test"}])
        window.select("Передачи ресурсов")
        window.selected = Mock(return_value={"id": 21})
        window.request.reset_mock()

        def confirm(*_):
            window.sign_out(send=False)
            return "Проверено", True

        with patch("majestic.staff_ui.QInputDialog.getText", side_effect=confirm):
            window.decide("approve")
        window.request.assert_not_called()
        window.close()
        app.processEvents()
