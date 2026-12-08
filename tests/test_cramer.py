import asyncio
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from majestic.app import migrate_data_directory
from majestic.bot import FamilyBot
from majestic.render import KINDS, defaults, event_embed, example, guild_style, preview_embed
from majestic.store import Store


class CramerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = Store(self.root / "test.sqlite3")

    def create_event(self, guild, title):
        return self.store.create(
            guild=guild, channel=guild+100, organizer=10, role=20, title=title,
            description="", starts=int(time.time())+3600, place="", kind="Капт",
            mandatory=False, emergency=False, members=[(30,"Игрок")])

    def test_trash_restore_purge_and_nonreuse(self):
        active = self.create_event(11, "Первый")
        other = self.create_event(12, "Другой")
        self.store.signup(active, 30, "Игрок", [])
        self.store.transition(active, "completed")
        self.store.transition(other, "completed")
        with self.assertRaises(ValueError):
            self.store.trash_operation(11, [active, other], 10, "trash")
        self.assertIsNotNone(self.store.event(active, 11))
        self.store.trash_operation(11, [active], 10, "trash")
        self.assertEqual(len(self.store.event_cards(11, trash=True)), 1)
        self.assertFalse(self.store.report(11))
        self.assertFalse(self.store.analytics(11))
        self.assertEqual(len(self.store.analytics(12)), 1)
        self.store.trash_operation(11, [active], 10, "restore")
        self.assertEqual(len(self.store.analytics(11)), 1)
        self.store.trash_operation(11, [active], 10, "trash")
        self.store.trash_operation(11, [active], 10, "purge")
        self.assertIsNone(self.store.event(active, include_hidden=True))
        self.assertFalse(self.store.event_cards(11, trash=True))
        self.assertGreater(self.create_event(11, "Третий"), other)
        self.assertIn("Окончательно", self.store.audit(11)[0]["action"])

    def test_disabled_guild_keeps_config_without_notifications(self):
        row = self.create_event(11, "Выключен")
        self.store.signup(row, 30, "Игрок", [])
        self.store.notify(row, "remind")
        self.store.update_settings(11, channels={"public":111})
        self.store.set_guild_enabled(11, False, 10)
        self.store.remember_guild(11, "Семья")
        self.assertFalse(self.store.guild_enabled(11))
        self.assertFalse(self.store.notifications("discord"))
        with self.assertRaises(ValueError):
            self.store.signup(row, 31, "Другой игрок", [])
        with self.assertRaises(ValueError):
            self.create_event(11, "Заблокирован")
        self.assertEqual(self.store.settings(11)["channels"]["public"], 111)
        self.store.set_guild_enabled(11, True, 10)
        self.assertEqual(len(self.store.notifications("discord")), 1)

    def test_disabled_and_cross_guild_interactions(self):
        event = self.create_event(11, "Чужой")
        self.store.set_guild_enabled(11, False, 10)
        async def scenario():
            bot = FamilyBot(self.store)
            interaction = SimpleNamespace(guild_id=11,
                response=SimpleNamespace(is_done=lambda:False, send_message=AsyncMock()))
            self.assertFalse(await bot.tree.interaction_check(interaction))
            with self.assertRaises(ValueError):
                await bot.checked_event(SimpleNamespace(guild_id=12), event)
            with self.assertRaises(ValueError):
                await bot.player_action(SimpleNamespace(id=11), event, None, "join")
            await bot.close()
        asyncio.run(scenario())

    def test_notes_and_previous_data_path(self):
        old = self.root / "MajesticFamilyControl"
        old.mkdir()
        original = Store(old / "majestic.sqlite3")
        original.update_settings(11, zone="UTC")
        original.notes(11, 20, "Записка")
        self.assertEqual(original.notes(12, 20), "")
        new = self.root / "CramerHelper"
        migrate_data_directory(new)
        migrated = Store(new / "majestic.sqlite3")
        self.assertEqual(migrated.notes(11,20), "Записка")
        self.assertEqual(migrated.settings(11)["zone"], "UTC")
        migrated.update_settings(11, zone="Europe/Moscow")
        migrate_data_directory(new)
        self.assertEqual(migrated.settings(11)["zone"], "Europe/Moscow")
        self.assertEqual(original.settings(11)["zone"], "UTC")

    def test_compact_and_other_styles(self):
        event, config, _ = example()
        embed = event_embed(event, config, [])
        self.assertEqual(embed.title, "Капт")
        for field in ("**Создал:**", "**Дата:** <t:", "**Участники (0/30)**"):
            self.assertIn(field, embed.description)
        for field in ("Место", "Резерв"):
            self.assertNotIn(field, embed.description)
        populated = event_embed(event, config, [{"member":30,"reserved":False}, {"member":31,"reserved":True}])
        self.assertIn("1. <@30>", populated.description)
        self.assertIn("**Резерв (1)**", populated.description)
        for kind in KINDS:
            style = guild_style({"designs": {kind: {"color": "#123456"}}}, kind)
            self.assertEqual(int(preview_embed(kind, style).colour), 0x123456)
        self.assertEqual(defaults("public")["heading"], "{title}")

    def test_gui_card_whole_area_and_guild_switch(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication, QPushButton
        from majestic.ui import ClickableCard, GarpiWindow, PAGES, STYLE

        app = QApplication.instance() or QApplication([])
        app.setStyleSheet(STYLE)
        self.assertEqual(PAGES[-1], "История")
        self.store.update_settings(11, family_roles=[101])
        self.store.update_settings(12, family_roles=[201])
        self.store.update_directory(11, [(30,"Первый","Коллер","",1)])
        self.store.update_directory(12, [(30,"Второй","Коллер","",1)])
        window = GarpiWindow(self.store, self.root, smoke=True)
        window.timer.stop()
        window.show()
        window.server.setCurrentIndex(window.server.findData(11))
        window.go("Состав семьи")
        app.processEvents()
        content = window.filters["Состав семьи"]["body"]
        card = content.itemAt(0).widget()
        self.assertIsInstance(card, ClickableCard)
        QTest.mouseClick(card, Qt.MouseButton.LeftButton)
        self.assertEqual(window.profile_key, (11,30))
        window.close_profile()
        card = content.itemAt(0).widget()
        QTest.mouseClick(card.findChild(QPushButton), Qt.MouseButton.LeftButton)
        self.assertEqual(window.profile_key, (11,30))
        window.server.setCurrentIndex(window.server.findData(12))
        self.assertIsNone(window.profile_key)
        self.assertEqual(content.itemAt(0).widget().accessibleName(), "Второй")
        window.hide()
