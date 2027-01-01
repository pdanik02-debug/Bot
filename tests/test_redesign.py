import os
import tempfile
import unittest
from pathlib import Path

from majestic.diagnostics import CHECKS, local_diagnostics
from majestic.store import Store
from majestic.navigation import DESTINATIONS, PARENT


class RedesignTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = Store(self.root / "isolated.sqlite3")

    def test_diagnostics_are_read_only_and_report_no_identifiers(self):
        self.store.update_settings(12345, recruitment={"description": "sensitive candidate data"})
        with self.store.db() as db:
            before = list(db.iterdump())
        result = local_diagnostics(self.store, 12345)
        with self.store.db() as db:
            self.assertEqual(list(db.iterdump()), before)
        self.assertEqual(set(result), set(CHECKS[3:]))
        self.assertNotIn("12345", str(result))
        self.assertNotIn("sensitive", str(result))
        self.assertTrue(result[CHECKS[3]].startswith("Проверено локально"))
        self.assertIn("копия", result[CHECKS[8]])

    def test_restore_keeps_snapshot_of_newer_operations(self):
        self.store.update_settings(100, zone="UTC")
        backup = self.root / "previous.sqlite3"
        self.store.backup(backup)
        self.store.update_settings(100, zone="Europe/Moscow")
        self.store.restore(backup)
        saved, = self.root.glob("*.pre-restore-*.sqlite3")
        self.assertEqual(Store(saved).settings(100)["zone"], "Europe/Moscow")
        self.assertEqual(self.store.settings(100)["zone"], "UTC")

    def test_rev2_sections_preserve_secondary_routes(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from majestic.ui import GarpiWindow, PAGES
        from majestic.rc12_navigation import SECTIONS

        app = QApplication.instance() or QApplication([])
        window = GarpiWindow(self.store, self.root, smoke=True)
        window.timer.stop()
        actual=[item.data(Qt.ItemDataRole.UserRole) for index in range(window.nav.count())
                if (item:=window.nav.item(index)).data(Qt.ItemDataRole.UserRole)]
        self.assertEqual(actual,list(DESTINATIONS))
        self.assertEqual(len(actual),12)
        for section,tabs in SECTIONS.items():
            for tab,page in tabs.items():
                window.open_rc12_route(section,tab)
                self.assertEqual(window.nav.currentItem().data(Qt.ItemDataRole.UserRole),PARENT[section,tab])
                self.assertEqual(PAGES[window.stack.currentIndex()],page)
        self.assertTrue(all(label.text() == "Не проверено" for label in window.diagnostic_labels.values()))
        for text,section,tab in (("финансы","Финансы","Начисления"),("бронежилеты","Правила семьи","Взыскания и ресурсы"),
                                 ("лог входов","Discord","Журналы")):
            window.global_search.setText(text)
            window.global_search.returnPressed.emit()
            self.assertEqual((window.rc12_section,window.rc12_tab),(section,tab))
        window.close()
        app.processEvents()
