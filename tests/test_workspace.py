import os
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path

from majestic.render import event_embed, example, overflow_texts
from majestic.store import Store
from majestic.workspace import attendance_rate, date_bounds


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "db.sqlite3"
        self.store = Store(self.path)

    def test_timezone_inclusive_day_respects_dst(self):
        start, end = date_bounds(date(2026, 10, 25), date(2026, 10, 25), "Europe/Berlin")
        self.assertEqual(end-start+1, 25*3600)
        with self.assertRaises(ValueError):
            date_bounds(date(2027,1,1), date(2026,12,31), "Europe/Moscow")

    def test_backup_restore_preserves_settings(self):
        self.store.update_settings(1, zone="Europe/Berlin")
        backup = self.path.with_name("copy.sqlite3")
        self.store.backup(backup)
        self.store.update_settings(1, zone="UTC")
        self.store.restore(backup)
        self.assertEqual(self.store.settings(1)["zone"], "Europe/Berlin")
        copy, = self.path.parent.glob("*.pre-restore-*.sqlite3")
        self.assertEqual(Store(copy).settings(1)["zone"], "UTC")

    def test_completion_uses_frozen_main_lineup(self):
        event = self.store.create(guild=1, channel=2, organizer=3, role=4, title="Капт",
                                  description="", starts=int(time.time())+7200, place="Штаб",
                                  kind="Капт", mandatory=False, emergency=False,
                                  members=[(10,"А"),(11,"Б"),(12,"В")])
        self.store.set_registration(event, 3, capacity=1)
        self.store.signup(event, 10, "А", [])
        self.store.signup(event, 11, "Б", [])
        self.store.checkin(event, 10, now=self.store.event(event)["starts"])
        self.store.transition(event, "completed")
        with self.store.db() as db:
            db.execute("INSERT INTO attendance VALUES(?,?,?)", (event, 11, 3))
        result, = self.store.analytics(1)
        self.assertEqual((result["eligible"], result["present"]), (1, 1))
        self.assertEqual(attendance_rate([result]), 1)
        self.store.hide_event(event, 3)
        self.assertFalse(self.store.analytics(1))
        self.assertIsNotNone(self.store.event(event, include_hidden=True))

    def test_reserve_limit_and_event_interval_persist(self):
        now = int(time.time())
        event = self.store.create(guild=1, channel=2, organizer=3, role=4, title="Капт",
                                  description="", starts=now+60*21, place="Штаб",
                                  kind="Капт", mandatory=False, emergency=False, members=[])
        self.store.set_registration(event, 3, capacity=1, extras={"reserve_limit": 1, "intervals": [21]})
        self.assertFalse(self.store.signup(event, 10, "А", []))
        self.assertTrue(self.store.signup(event, 11, "Б", []))
        with self.assertRaises(ValueError):
            self.store.signup(event, 12, "В", [])
        self.store.message(event, 22)
        self.assertEqual(next(Store(self.path).pending(now))[1], 21)

    def test_builtin_template_edit_delete_and_restore(self):
        self.assertIn("Капт", self.store.templates(1))
        self.store.edit_template(1, "Капт", {"title": "Капт", "capacity": 40})
        self.assertEqual(self.store.templates(1)["Капт"]["capacity"], 40)
        self.store.edit_template(1, "Капт", delete=True)
        self.assertNotIn("Капт", Store(self.path).templates(1))
        self.assertIn("Капт", self.store.templates(2))

    def test_discord_overflow_limits_and_shared_style(self):
        event, config, _ = example()
        players = [{"member": 1000000000000000000+i, "reserved": i > 70} for i in range(200)]
        embed = event_embed(event, config, players, {"color": "#123456", "place": False})
        self.assertEqual(int(embed.colour), 0x123456)
        self.assertNotIn("Место", [field.name for field in embed.fields])
        self.assertTrue(all(len(field.value) <= 1024 for field in embed.fields))
        pages = list(overflow_texts(1, players))
        self.assertTrue(all(len(page) <= 2000 for page in pages))
        self.assertIn("28. <@", pages[0])

    def test_workspace_migrates_v2_and_keeps_token_independent_config(self):
        with self.store.db() as db:
            db.execute("DROP TABLE event_pages")
            db.execute("DROP TABLE completed_lineup")
            db.execute("PRAGMA user_version=2")
        self.store.update_settings(1, zone="Europe/Berlin")
        migrated = Store(self.path)
        self.assertEqual(migrated.settings(1)["zone"], "Europe/Berlin")
        self.assertEqual(migrated.event_pages(123), {})
        self.assertEqual(len(list(self.path.parent.glob("*.pre-2.2-*.sqlite3"))), 1)


class QtTests(unittest.TestCase):
    def test_sections_navigation_filters_and_layout(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QDate
        from PySide6.QtWidgets import QApplication, QTableWidget
        from majestic.ui import GarpiWindow, PAGES, STYLE

        app = QApplication.instance() or QApplication([])
        app.setStyleSheet(STYLE)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            store = Store(path / "ui.sqlite3")
            store.update_settings(10, channels={"public": 20})
            store.update_settings(10, family_roles=[101])
            store.update_directory(10, [(30, "Очень длинное имя игрока для проверки переноса текста", "Коллер", "", 1)])
            window = GarpiWindow(store, path, smoke=True)
            window.timer.stop()
            window.receive_inventory([{"id": 10, "name": "Сервер", "channels": [(20, "сборы", False, [])],
                                       "voice": [(40, "Штаб")], "roles": [(50, "Коллер")]}])
            self.assertEqual(window.channels["public"].currentData(), 20)
            window.show()
            from majestic.rc12_navigation import SECTIONS
            for group,tabs in SECTIONS.items():
                for tab,page in tabs.items():
                    window.open_rc12_route(group,tab)
                    app.processEvents()
                    self.assertEqual(PAGES[window.stack.currentIndex()],page)
            self.assertIn(window.family_table,window.findChildren(QTableWidget))
            window.go("Шаблоны")
            window.resize(1028, 749)
            app.processEvents()
            self.assertEqual(window.rendered_template_columns, 2)
            window.resize(760, 520)
            app.processEvents()
            self.assertEqual(window.rendered_template_columns, 1)
            window.go("Календарь")
            window.choose_day(date(2026, 12, 31))
            window.move_month(1)
            self.assertEqual(window.month, date(2027, 1, 1))
            window.go("Статистика")
            window.first_date.setDate(QDate(2026, 1, 1))
            self.assertEqual(window.period.currentText(), "Свой период")
            window.go("Состав семьи")
            player, = store.directory(10)
            window.show_profile(dict(player))
            self.assertTrue(window.filters["Состав семьи"]["search"].isHidden())
            window.close_profile()
            window.hide()
