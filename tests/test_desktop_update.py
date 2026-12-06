import asyncio
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from majestic.bot import EventView, FamilyBot
from majestic.render import defaults
from majestic.store import Store


class DesktopUpdateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        self.store = Store(self.path / "events.sqlite3")

    def test_finished_card_edits_same_message_and_preserves_confirmation(self):
        now = int(time.time())
        event = self.store.create(guild=1, channel=2, role=0, organizer=3, title="Капт",
                                  description="", starts=now+3600, place="", kind="Капт",
                                  mandatory=False, emergency=False, members=[])
        for member in (3,4,5):
            self.store.signup(event, member, str(member), [])
        self.store.message(event, 55)
        with self.store.db() as db:
            db.execute("UPDATE events SET starts=? WHERE id=?", (now-5,event))
        self.store.registration_state(event, 3, "quiet")
        with self.assertRaisesRegex(ValueError, "Регистрация закрыта"):
            self.store.leave(event, 4)
        with self.assertRaisesRegex(ValueError, "Регистрация закрыта"):
            self.store.signup(event, 6, "Игрок", [])
        with self.assertRaisesRegex(ValueError, "Регистрация закрыта"):
            self.store.checkin(event, 3)
        self.store.registration_state(event, 3, "open")
        self.assertTrue(self.store.checkin(event, 3))
        self.store.confirm(event, 3, 3, True)
        self.store.confirm(event, 4, 3, False)
        self.store.confirm(event, 5, 3, None)
        self.store.transition(event,"completed")

        async def run():
            bot = FamilyBot(Store(self.store.path))
            edited = AsyncMock()
            ids = []
            def get_message(message_id):
                ids.append(message_id)
                return SimpleNamespace(edit=edited)
            channel = SimpleNamespace(get_partial_message=get_message, send=AsyncMock())
            with patch.object(bot, "channel", new=AsyncMock(return_value=channel)):
                await bot.refresh(event)
                await bot.refresh(event)
            self.assertEqual(ids, [55,55])
            channel.send.assert_not_called()
            payload = edited.call_args.kwargs
            self.assertIsNone(payload["view"])
            self.assertEqual(payload["content"], "🛑 СБОР ЗАВЕРШЁН 🛑")
            for line in ("<@3> 👑 ✅", "<@4>", "<@5>"):
                self.assertIn(line, payload["embed"].description)
            self.assertNotIn("❌", payload["embed"].description)
            await bot.close()
        asyncio.run(run())

    def test_renaming_buttons_does_not_change_component_actions(self):
        async def run():
            style = defaults("public") | {"buttons": [{"label":"Записаться"}]}
            view = EventView(None, 10, "public", style)
            self.assertEqual(view.children[0].label, "Записаться")
            self.assertEqual(view.children[0].custom_id, "garpi:10:join")
            closed = EventView(None, 10, "closed", defaults("closed"))
            self.assertEqual([button.custom_id for button in closed.children], ["garpi:10:check"])
        asyncio.run(run())

    def test_editor_draft_and_saved_variant(self):
        os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
        from PySide6.QtWidgets import QApplication, QMessageBox
        from majestic.ui import GarpiWindow
        app = QApplication.instance() or QApplication([])
        self.store.update_settings(100, channels={"public":101,"control":102})
        window = GarpiWindow(self.store, self.path, smoke=True)
        window.timer.stop()
        window.go("Оформление")
        self.assertEqual(window.design_presets.currentText(), "Стандартное оформление")
        key, check, field = window.style_parts[0]
        field.setText("Организатор встречи")
        window.move_style_field(key,1)
        self.assertEqual(window.current_style()["labels"][key], "Организатор встречи")
        window.style_buttons[0][0].setText("Вступить")
        window.design_kind.setCurrentIndex(window.design_kind.findData("completed"))
        self.assertIn("ЗАВЕРШЁН", window.preview_status.text())
        window.design_kind.setCurrentIndex(window.design_kind.findData("public"))
        self.assertEqual(window.current_style()["buttons"][0]["label"], "Вступить")
        window.change_variant("Тестовый пресет", delete=False)
        self.assertEqual(window.design_presets.currentData(), "Тестовый пресет")
        with patch.object(QMessageBox,"information"):
            window.style_save()
        saved = Store(self.store.path).settings(100)
        self.assertEqual(saved["designs"]["public"]["buttons"][0]["label"], "Вступить")
        self.assertEqual(saved["design_variants"]["public"]["Тестовый пресет"]["field_order"][1], key)
        window.hide()
