import asyncio
import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from majestic.bot import FamilyBot
from majestic.control import CreateEventForm
from majestic.store import Store, parse_event_time


class RankUpdateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "cramer.sqlite3"
        self.store = Store(self.path)
        self.starts = int(time.time()) + 3600
        self.event = self.store.create(
            guild=11, channel=22, organizer=1, role=0, title="Капт", description="",
            starts=self.starts, place="", kind="Сбор", mandatory=False, emergency=False,
            members=[(member, str(member)) for member in range(1, 7)])
        self.store.set_registration(self.event, 1, capacity=3)
        self.store.save_rank_priorities(11, True, [101, 102])
        self.now = self.starts - 900

    def join(self, member, roles=()):
        return self.store.signup(self.event, member, str(member), roles)

    def check(self, member):
        return self.store.checkin(self.event, member, now=self.now)

    def groups(self):
        rows = self.store.lineup(self.event)
        return ([r["member"] for r in rows if not r["reserved"]],
                [r["member"] for r in rows if r["reserved"]])

    def test_confirmation_rank_ties_role_removal_and_frozen_history(self):
        self.join(1, [101])
        self.join(2, [102, 101])
        self.join(3)
        self.join(4, [102])
        self.join(5, [101])
        self.assertEqual(self.groups(), ([1, 2, 3], [4, 5]))
        for member in (1, 2, 4):
            self.assertTrue(self.check(member))
        self.assertEqual(self.groups(), ([1, 2, 4], [3, 5]))
        self.assertTrue(self.check(5))
        self.assertEqual(self.groups(), ([1, 2, 5], [3, 4]))
        original = next(row for row in self.store.lineup(self.event) if row["member"] == 4)
        self.assertTrue(original["self"])
        self.assertFalse(self.join(5, [101]))
        self.assertFalse(self.store.checkin(self.event, 4, now=self.starts + 86400))
        self.assertTrue(self.store.leave(self.event, 2))
        self.assertEqual(self.groups(), ([1, 4, 5], [3]))
        self.assertEqual(self.store.sync_signup_roles(11, {1: [], 5: []}), [self.event])
        self.store.set_registration(self.event, 1, capacity=2, confirm=True)
        self.assertEqual(self.groups(), ([1, 4], [3, 5]))
        self.assertEqual(Store(self.path).settings(11)["rank_priorities"], [101, 102])
        self.assertFalse(self.store.settings(12).get("rank_priorities_enabled", False))
        self.assertTrue(self.store.transition(self.event, "completed"))
        self.store.save_rank_priorities(11, False, [102])
        self.assertEqual(self.groups(), ([1, 4], [3, 5]))
        self.assertEqual({row["member"] for row in self.store.report(11) if row["present"]}, {1, 4})
        self.assertTrue(all(row["eligible"] for row in self.store.report(11)))
        with self.assertRaises(ValueError):
            self.check(3)
        self.assertTrue(any("приоритет ранга" in row["action"] for row in self.store.audit(11)))

    def test_concurrent_confirmation_and_window(self):
        for member in range(1, 7):
            self.join(member, [101] if member in (5, 6) else [])
        with self.assertRaisesRegex(ValueError, "15 минут"):
            self.store.checkin(self.event, 1, now=self.now-1)
        with ThreadPoolExecutor(max_workers=8) as pool:
            saved = list(pool.map(self.check, list(range(1, 7)) * 3))
        self.assertEqual(sum(saved), 6)
        self.assertEqual(self.groups(), ([1, 5, 6], [2, 3, 4]))
        self.store.registration_state(self.event, 1, "quiet")
        with self.assertRaisesRegex(ValueError, "закрыта"):
            self.check(1)
        self.store.transition(self.event, "cancelled")
        self.assertFalse(any(row["present"] for row in self.store.report(11)))

    def test_form_and_button_unlock_without_public_message(self):
        async def scenario():
            bot = FamilyBot(Store(self.path))
            row = self.store.event(self.event)
            form = CreateEventForm(bot)
            self.assertEqual(len(form.children), 4)
            self.assertEqual(form.capacity.default, "30")
            edit = AsyncMock()
            channel = SimpleNamespace(send=AsyncMock(), get_partial_message=lambda _: SimpleNamespace(edit=edit))
            self.store.message(self.event, 123)
            with patch.object(bot, "channel", return_value=channel):
                await bot.refresh(self.event)
                button = edit.call_args.kwargs["view"].children[-1]
                self.assertTrue(button.disabled)
                with patch("majestic.bot.time.time", return_value=self.now):
                    await bot.refresh(self.event)
                self.assertFalse(edit.call_args.kwargs["view"].children[-1].disabled)
                channel.send.assert_not_called()
            await bot.close()
        asyncio.run(scenario())

    def test_windows_rank_editor_adds_orders_and_saves_real_role_ids(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QComboBox, QListWidget, QPushButton
        from majestic.ui import GarpiWindow

        app = QApplication.instance() or QApplication([])
        window = GarpiWindow(self.store, self.path.parent, smoke=True)
        window.timer.stop()
        window.receive_inventory([dict(id=11, name="Сервер", available=True, channels=[], voice=[],
                                       roles=[(101, "Лидер"), (102, "Коллер"), (103, "Состав")],
                                       role_colors={103: "#ff5365"})])
        window.server.setCurrentIndex(window.server.findData(11))

        def edit(dialog, form, **kwargs):
            picker = dialog.findChild(QComboBox)
            picker.setCurrentIndex(picker.findData(103))
            buttons = {button.text(): button for button in dialog.findChildren(QPushButton)}
            buttons["Добавить роль"].click()
            buttons["Выше"].click()
            listing = dialog.findChild(QListWidget)
            self.assertIn("Состав", listing.item(1).text())
            self.assertEqual(listing.item(1).foreground().color().name(), "#ff5365")
            return True

        with patch.object(window, "accept", side_effect=edit), patch.object(window, "network") as network:
            window.rank_priorities()
        worker = SimpleNamespace(save_rank_priorities=lambda *args: args)
        self.assertEqual(network.call_args.args[0](worker), (11, True, [101, 103, 102]))
        window.hide()
        app.processEvents()

    def test_time_in_server_zone(self):
        now = datetime(2026, 12, 6, 16, 0, tzinfo=timezone.utc)
        zone = "Europe/Moscow"
        for value, day, hour, minute in (
                ("20:30", 6, 17, 30), (" СЕГОДНЯ  20:30 ", 6, 17, 30), ("Завтра 20:30", 7, 17, 30),
                ("Через 15", 6, 16, 15), ("Через 30", 6, 16, 30), ("Через 2 часа", 6, 18, 0),
                ("через час", 6, 17, 0), ("08.12 20:30", 8, 17, 30), ("08.12.2026 20:30", 8, 17, 30)):
            with self.subTest(value=value):
                self.assertEqual(parse_event_time(value, zone, now),
                                 datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc).timestamp())
        for value in ("31.02 20:30", "вчера", "через 0", "10:00", "01.12 20:30"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_event_time(value, zone, now)
