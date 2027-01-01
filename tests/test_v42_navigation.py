"""Exercise visible navigation, not just direct calls to the old page builders."""
from concurrent.futures import wait
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

from PySide6.QtWidgets import QApplication

from majestic.navigation import DESTINATIONS, PARENT, SETTINGS
from majestic.rc12_navigation import SECTIONS
from majestic.remote_desktop import RemoteStore
from majestic.store import Store
from majestic.ui import GarpiWindow, PAGES


class Navigation(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.db = Store(self.root / "test.sqlite")
        self.db.update_settings(11, zone="UTC", family_roles=[30])
        self.w = GarpiWindow(self.db, self.root, smoke=True)
        self.w.selected = 11
        self.w.timer.stop()
        self.w.resize(1280,800)
        self.w.show()
        self.addCleanup(self.w.deleteLater)
        self.addCleanup(self.w.hide)

    def test_all_65_destinations_from_native_navigation(self):
        w = self.w
        expected = {(section, tab) for section, tabs in SECTIONS.items() for tab in tabs}
        self.assertEqual(len(expected), 65)
        self.assertEqual(expected, set(PARENT))
        self.assertEqual(len(DESTINATIONS), 12)
        seen = []
        for name, entries in DESTINATIONS.items():
            w.nav.setCurrentItem(w.rc12_nav_items[name])
            groups = list(SETTINGS.values()) if name == "Настройки" else [entries]
            for group, routes in enumerate(groups):
                if name == "Настройки":
                    w.settings_groups.setCurrentIndex(group)
                for i, (section, tab) in enumerate(routes):
                    w.rc12_tabbar.setCurrentIndex(i)
                    self.app.processEvents()
                    self.assertEqual((w.rc12_section, w.rc12_tab), (section,tab))
                    self.assertEqual(PAGES[w.stack.currentIndex()], SECTIONS[section][tab])
                    self.assertIs(w.nav.currentItem(), w.rc12_nav_items[name])
                    self.assertIsNone(QApplication.activeModalWidget())
                    seen.append((section,tab))
        self.assertCountEqual(expected, seen)

    def test_metrics_and_history_do_not_change_money(self):
        w = self.w
        with self.db.db() as db:
            for i, state in enumerate(["approved","exported","paid","draft","cancelled"]):
                db.execute("""INSERT INTO manual_payouts VALUES(?,11,2,1000,?,?,'{}','digest','{"total":17}')""",
                           (i+1, state, str(i)))
            before = list(db.iterdump())
        self.assertEqual(self.db.finance_overview(11)["reserved"], 34)
        self.assertCountEqual([r["state"] for r in self.db.finance_history(11, due=True)], ["approved","exported"])
        self.assertEqual(len(self.db.finance_history(11)),5)
        for i, expected in enumerate([("Состав семьи","Все участники"),("Мероприятия","Все мероприятия"),
                                      ("Рекрутинг","Заявки"),("Финансы","Ведомости")]):
            w.open_rc12_route("Обзор")
            w.home_metrics.itemAt(i).widget().action()
            self.assertEqual((w.rc12_section,w.rc12_tab),expected)
            if i == 1:
                self.assertEqual(w.filters["Сборы"]["status"],"upcoming")
        with self.db.db() as db:
            self.assertEqual(before,list(db.iterdump()))

    def test_search_participant_by_static_id_and_new_section(self):
        self.db.update_directory(11,[(85,"Игорь","Тест","",False,True), (86,"Гость","", "",False,False)],
                                profiles=[(85,"Игорь","14851","",{30:["Семья",""]},"Игорь",""),
                                          (86,"Гость","11111","",{},"Гость","")])
        w = self.w
        w.refresh()
        self.assertEqual(w.home_metrics.itemAt(0).widget().accessibleName(), "Участники · 1")
        w.global_search.setText("11111")
        w.find_page()
        self.assertEqual(w.rc12_section, "Обзор")
        w.global_search.setText("14851")
        w.find_page()
        self.assertEqual(w.family_table_rows[0]["member"],85)
        w.global_search.setText("Отпуска")
        w.find_page()
        self.assertEqual(w.rc12_tab, "Отпуска")

    def test_cold_api_error_confirmed_zero_and_outage(self):
        w = self.w
        db = self.db
        def call(kind, method, *args, **kw):
            return getattr(db, method)(*args, **kw)
        conn = SimpleNamespace(call=call)
        store = RemoteStore(conn, Store(self.root/"empty.sqlite"))
        self.addCleanup(store.executor.shutdown)
        w.store = store
        store.online = True
        w.refresh()
        def read():
            return [w.home_metrics.itemAt(i).widget().accessibleName().split(" · ")[-1] for i in range(4)]
        self.assertEqual(read(), ["—"]*4)
        def settle():
            for _ in range(5):
                wait([future for future, _ in store.pending.values()], timeout=5)
                store.drain()
                w.refresh()
                if not store.pending:
                    break
        settle()
        self.assertEqual(read()[:3],["0"]*3)
        store.online=False
        w.refresh()
        self.assertIn("Нет связи",w.home_source.text())
        store.invalidate(drop=True)
        store.online=True
        def unreachable(*args, **kw):
            raise ValueError("transport")
        conn.call=unreachable
        w.refresh()
        settle()
        self.assertEqual(read(),["—"]*4)
        self.assertIn("Ошибка",w.home_source.text())
