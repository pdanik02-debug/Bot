import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from majestic.render import event_embed
from majestic.store import Store, registration_defaults


class UnifiedAttendanceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name)/"test.sqlite3")
        self.start = int(time.time())+1800

    def create(self, guild=1, registration=None):
        return self.store.create(guild=guild, channel=11, organizer=12, role=101, title="Капт",
                                 description="Описание", starts=self.start, place="Штаб", kind="Капт",
                                 mandatory=False, emergency=False, registration=registration,
                                 members=[(12,"Организатор"),(13,"Игрок"),(14,"Резерв")],
                                 member_roles={12:[101],13:[102],14:[101]})

    def test_real_marks_and_role_filter_then_reset_and_clear(self):
        event = self.create(registration={"capacity": 2})
        other = self.create(guild=2)
        for member in (12,13,14):
            self.store.signup(event, member, str(member), [])
        self.store.ready(event, 14)
        for member in (12,13):
            self.store.checkin(event, member, now=self.start)
        self.store.transition(event, "completed")
        self.store.update_settings(1, statistics_roles=[101])
        self.assertEqual(self.store.analytics(1)[0]["eligible"], 2)
        self.assertEqual(self.store.analytics(1)[0]["present"], 1)
        self.assertEqual(self.store.report(1, member=13)[0]["present"], 1)
        self.store.remove_visit(1, event, 12, 999)
        self.assertEqual(self.store.analytics(1)[0]["present"], 0)
        self.assertEqual(self.store.report(1, member=13)[0]["present"], 1)
        self.assertEqual(self.store.clear_event_history(1, 999, statistics_only=True), 1)
        self.assertFalse(self.store.analytics(1))
        self.assertTrue(self.store.report(1, member=13)[0]["marked"])
        self.assertEqual(self.store.clear_event_history(1, 999, statistics_only=False), 1)
        self.assertFalse(self.store.events(1))
        self.assertEqual(self.store.event_cards(1, trash=True)[0]["id"], event)
        self.assertIsNotNone(Store(self.store.path).event(other, 2))

    def test_closed_registration_keeps_independent_checkin_window_and_badges(self):
        self.store.update_settings(1, check_before=2, check_after=3,
                                   auto_registration_close=True, registration_close_before=5)
        event = self.create(registration=registration_defaults(self.store.settings(1), self.start) | {"capacity": 2})
        for member in (12,13,14):
            self.store.signup(event, member, str(member), [], now=self.start-900)
        self.store.ready(event, 14)
        self.assertEqual(self.store.auto_close(self.start-300), [event])
        with self.assertRaisesRegex(ValueError, "окно"):
            self.store.checkin(event, 12, now=self.start-121)
        with self.assertRaisesRegex(ValueError, "основного"):
            self.store.checkin(event, 14, now=self.start)
        self.assertTrue(self.store.checkin(event, 12, now=self.start-120))
        with self.assertRaisesRegex(ValueError, "окно"):
            self.store.checkin(event, 13, now=self.start+181)
        row = self.store.event(event)
        text = event_embed(row, self.store.registration(event), list(map(dict,self.store.lineup(event)))).description
        for expected in ("<@12> 👑 ✅", "<@13> ⚪", "<@14> 🟢", "Штаб"):
            self.assertIn(expected, text)
        self.assertEqual(row["state"], "active")

    def test_qt_preview_uses_saved_roster_and_has_back_button(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton
        from majestic.ui import GarpiWindow
        app = QApplication.instance() or QApplication([])
        event = self.create()
        window = GarpiWindow(self.store, self.store.path.parent, smoke=True)
        window.timer.stop()
        window.receive_inventory([dict(id=1,name="Сервер",channels=[],voice=[],roles=[(101,"Оповещения")])])
        fields = dict(self.store.event(event)) | self.store.registration(event) | {"reserve_limit": 4}
        def inspect(dialog):
            self.assertIn("Капт", {label.text() for label in dialog.findChildren(QLabel)})
            self.assertIn("@Оповещения", {label.text() for label in dialog.findChildren(QLabel)})
            self.assertTrue({"Назад", "Сохранить", "Отметиться"}.issubset(
                {button.text() for button in dialog.findChildren(QPushButton)}))
            return 0
        with patch.object(QDialog, "exec", new=inspect):
            self.assertFalse(window.event_preview(1, fields, event))
        window.hide()
        app.processEvents()
