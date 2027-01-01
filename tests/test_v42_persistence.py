"""P0 regressions. All files and all operator data belong to the temporary profile."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QLabel, QLineEdit,
                               QSpinBox, QVBoxLayout, QWidget)

from majestic.app import Job
from majestic.custom_panels_ui import draw_custom_panels
from majestic.leave_ui import draw_leave
from majestic.panel_drafts import PanelDrafts
from majestic.persistence import save_preferences
from majestic.rc12_workspace import WorkArea
from majestic.store import Store
from majestic.ui import GarpiWindow


class PersistenceTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.db = Store(self.root / "test.sqlite")
        self.db.update_settings(11, zone="UTC")

    def window(self):
        w = GarpiWindow(self.db, self.root, smoke=True)
        w.timer.stop()
        w.current_guild = lambda: 11
        self.addCleanup(w.deleteLater)
        return w

    def area(self, w):
        box = QWidget()
        self.addCleanup(box.deleteLater)
        return WorkArea(w, QVBoxLayout(box))

    def test_f01_failure_keeps_real_form_dirty_retry_survives_restart(self):
        w = self.window()
        parent = self.root / "blocked"
        parent.write_text("file")
        w.preferences = QSettings(str(parent / "test.ini"), QSettings.Format.IniFormat)
        area = self.area(w)
        w.startup_settings(area.layout_box, area=area)
        area.findChildren(QCheckBox)[1].setChecked(True)
        area.save()
        self.assertTrue(area.changed())
        self.assertNotIn("запуска сохранены", w.settings_status.text())
        self.assertFalse((parent / "test.ini").exists())
        w.preferences = QSettings(str(self.root / "test-settings.ini"), QSettings.Format.IniFormat)
        area.save()
        self.assertFalse(area.changed())
        self.assertTrue(self.window().preferences.value("autostart_bot", False, type=bool))

    def test_f01_conflicting_editor_and_unchanged_keys(self):
        w = self.window()
        w.preferences.setValue("unknown", "keep")
        save_preferences(w.preferences, {"daily_backup": False}, {"daily_backup": True})
        with self.assertRaisesRegex(ValueError, "другим окном"):
            save_preferences(w.preferences, {"daily_backup": False}, {"daily_backup": False})
        self.assertEqual(self.window().preferences.value("unknown"), "keep")

    def test_f01_registry_failure_is_separate(self):
        w = self.window()
        area = self.area(w)
        w.startup_settings(area.layout_box, area=area)
        _, auto, windows, _ = area.findChildren(QCheckBox)
        auto.setChecked(True)
        windows.setEnabled(True)
        windows.toggle()
        with patch.object(w, "toggle_autostart", side_effect=ValueError("Отказ реестра")):
            area.save()
        self.assertIn("Отказ реестра", w.settings_status.text())
        self.assertTrue(area.changed())
        self.assertTrue(self.window().preferences.value("autostart_bot", type=bool))

    def test_f02_legacy_whole_form_cannot_overwrite_another_editor(self):
        baseline = self.db.leave_policy(11)
        baseline.pop("channel")
        self.db.save_leave_policy(11, 1, {"maximum": 15}, expected=baseline)
        with self.assertRaises(ValueError):
            self.db.save_leave_policy(11, 2, baseline | {"notify": False})
        self.db.save_leave_policy(11, 2, {"notify": False}, expected=baseline)
        with self.assertRaisesRegex(ValueError, "уже изменены"):
            self.db.save_leave_policy(11, 2, {"minimum": 2}, expected=baseline)
        after = Store(self.db.path).leave_policy(11)
        self.assertEqual((after["maximum"], after["notify"]), (15, False))

    def test_f02_atomic_race_one_winner(self):
        snapshot = self.db.leave_policy(11)
        def write(value):
            try:
                self.db.save_leave_policy(11, 1, {"maximum": value}, expected=snapshot)
                return value
            except ValueError:
                return None
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(list(filter(None, pool.map(write, (10, 15)))), [self.db.leave_policy(11)["maximum"]])

    def test_f02_editor_readback_and_channel_separation(self):
        w = self.window()
        area = self.area(w)
        db = self.db
        class Worker:
            async def desktop_leave_policy(self, guild, patch=None, expected=None):
                if patch is None:
                    return db.leave_policy(guild)
                return db.save_leave_policy(guild, 1, patch, expected=expected)
            async def desktop_leave_rows(self, guild):
                return db.leave_rows(guild)
        w.worker = SimpleNamespace(bot=True, loop=True)
        def network(make, done, error, **kw):
            try:
                done(asyncio.run(make(Worker())))
            except ValueError as exc:
                error(str(exc))
        w.network = network
        draw_leave(w, area)
        channel = next(e for e in area.findChildren(QLineEdit) if "канала" in e.placeholderText())
        channel.setText("587")
        maximum = area.findChild(QSpinBox, "leave-maximum")
        maximum.setValue(12)
        area.save()
        self.assertEqual(db.leave_policy(11)["maximum"], 12)
        self.assertFalse(area.changed())
        self.assertEqual(channel.text(), "587")
        self.assertEqual(db.leave_policy(11)["channel"], 0)
        db.save_leave_policy(11, 2, {"maximum": 18})
        maximum.setValue(13)
        area.save()
        self.assertTrue(area.changed())
        self.assertTrue(area.isEnabled())
        self.assertEqual(maximum.value(), 13)
        self.assertTrue(any("уже изменены" in e.text() for e in area.findChildren(QLabel)))

    def test_f03_occupied_and_builtin_names_preserved(self):
        for name in ("alpha", "beta"):
            self.db.edit_template(11, name, {"title": name})
        before = self.db.templates(11)
        for name in ("beta", "Капт"):
            with self.assertRaisesRegex(ValueError, "занято"):
                self.db.edit_template(11, name, {"title": name}, previous="alpha")
        with self.db.db() as con:
            self.assertFalse(con.execute("SELECT * FROM template_tombstones WHERE guild=11").fetchall())
        self.assertEqual(before, Store(self.db.path).templates(11))
        self.db.edit_template(11, "new", {"title": "new"}, previous="Капт", expected=before["Капт"])
        self.assertNotIn("Капт", self.db.templates(11))
        self.assertIn("Капт", self.db.templates(22))
        with self.assertRaises(ValueError):
            self.db.edit_template(11, "new", {"title": "zzz"}, expected={"title": "old"})

    def test_f03_two_creators(self):
        def create(value):
            try:
                self.db.edit_template(11, "same", {"title": value}, create_only=True)
                return value
            except ValueError:
                return None
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(list(filter(None, pool.map(create, ("one","two")))),
                             [self.db.templates(11)["same"]["title"]])

    def test_f04_switch_stay_save_reopen_revision_and_no_publication(self):
        w = self.window()
        rows = [{"id": "a" * 32, "revision": 1, "config": {"title": "online", "channel": 25, "buttons": []}}]
        calls = []
        async def list_only(guild):
            calls.append(guild)
            return rows
        def editor(window):
            area = self.area(window)
            worker = SimpleNamespace(desktop_custom_panels=list_only)
            window.rc12_request = lambda cap, task, done, status, **kw: done(asyncio.run(task(worker, 11)))
            draw_custom_panels(window, area)
            return area, area.findChild(QComboBox), area.findChild(QLineEdit)
        area, selector, title = editor(w)
        title.setText("draft")
        def click(text):
            dialog = QApplication.activeModalWidget()
            next(btn for btn in dialog.buttons() if btn.text() == text).click()
        QTimer.singleShot(0, lambda: click("Остаться"))
        selector.setCurrentIndex(1)
        self.assertEqual((selector.currentIndex(), title.text()), (0, "draft"))
        QTimer.singleShot(0, lambda: click("Сохранить"))
        selector.setCurrentIndex(1)
        self.assertEqual(title.text(), "online")
        self.assertFalse(area.changed())
        title.setText("revised")
        area.save()
        reopened, picker, text = editor(self.window())
        picker.setCurrentIndex(1)
        self.assertEqual(text.text(), "revised")
        picker.setCurrentIndex(2)
        self.assertEqual(text.text(), "draft")
        self.assertEqual(calls, [11,11])
        self.assertFalse(reopened.changed())

    def test_f04_conflict_does_not_overwrite_another_profile(self):
        drafts = PanelDrafts(self.root, "local", 11)
        record = dict(id="1", revision=None, config={"title": "copy"})
        drafts.change("1", None, record)
        with self.assertRaisesRegex(ValueError, "другом окне"):
            drafts.change("1", None, record | {"revision": 3})
        self.assertEqual(drafts.read()["1"], record)
        self.assertEqual(PanelDrafts(self.root, "remote", 11).read(), {})
        self.assertEqual(PanelDrafts(self.root, "local", 12).read(), {})

    def test_f05_query_only_and_job_return_failure_not_success(self):
        w = self.window()
        outcomes, errors = [], []
        def broken():
            with self.db.db() as db:
                db.execute("PRAGMA query_only=ON")
                db.execute("UPDATE settings SET data=data")
        w.warn = errors.append
        w.store_write(broken, outcomes.append)
        job = Job(broken)
        job.error.connect(errors.append)
        job.result.connect(outcomes.append)
        job.run()
        self.assertEqual(outcomes, [])
        self.assertEqual(len(errors), 2)
        self.assertTrue(all("только для чтения" in e for e in errors))
        w.store_write(lambda: self.db.edit_template(11, "recovered", {"title":"ok"}), outcomes.append)
        self.assertEqual(len(outcomes), 1)
        self.assertEqual(self.db.templates(11)["recovered"]["title"], "ok")

    def test_f04_corrupt_file_survives_attempted_save(self):
        repo = PanelDrafts(self.root, "local", 11)
        repo.path.parent.mkdir()
        bad = b'{"x":{"id":"x","revision":null,"config":{"title":"broken","buttons":[0]}}}'
        repo.path.write_bytes(bad)
        with self.assertRaisesRegex(ValueError, "формат"):
            repo.change("y", None, dict(id="y", revision=None, config={"title": "new"}))
        self.assertEqual(repo.path.read_bytes(), bad)

    def test_f02_lost_ack_after_commit_cannot_repeat_change(self):
        w = self.window()
        area = self.area(w)
        db = self.db
        class Worker:
            async def desktop_leave_policy(self, guild, patch=None, expected=None):
                if patch is None:
                    return db.leave_policy(guild)
                db.save_leave_policy(guild, 1, patch, expected=expected)
                raise TimeoutError("Нет ответа")
            async def desktop_leave_rows(self, guild):
                return []
        w.worker = SimpleNamespace(bot=True, loop=True)
        def network(make, done, error, **kw):
            try:
                done(asyncio.run(make(Worker())))
            except (ValueError, TimeoutError) as exc:
                error(str(exc))
        w.network = network
        draw_leave(w, area)
        area.findChild(QSpinBox, "leave-maximum").setValue(14)
        area.save()
        self.assertTrue(area.changed())
        self.assertEqual(db.leave_policy(11)["maximum"], 14)
        self.assertTrue(any("Запись не подтверждена" in x.text() for x in area.findChildren(QLabel)))
        with db.db() as conn:
            before = list(conn.iterdump())
        area.save()
        with db.db() as conn:
            self.assertEqual(before, list(conn.iterdump()))
        self.assertTrue(area.changed())

    def test_section_buttons_produce_six_independent_unpublished_drafts(self):
        from PySide6.QtWidgets import QPushButton
        from majestic.section_panels import SECTIONS, preset
        w = self.window()
        area = self.area(w)
        w.owner_access = lambda: True
        calls = []
        def request(cap, task, done, status, **kwargs):
            calls.append(cap)
            done([])
        w.rc12_request = request
        draw_custom_panels(w, area)
        buttons = area.findChildren(QPushButton, "sectionPreset")
        self.assertEqual({button.text() for button in buttons},set(SECTIONS))
        for button in buttons:
            button.click()
            self.assertTrue(area.changed())
            self.assertEqual(area.findChild(QLineEdit).text(),preset(button.text())["title"])
            self.assertTrue(area.save())
            self.assertFalse(area.changed())
        self.assertEqual(calls, ["rc13-panels"])
        self.assertEqual(len(PanelDrafts(self.root,"local",11).read()),6)
        self.assertEqual(self.db.custom_panels(),[])
