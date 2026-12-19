import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from majestic.bot import FamilyBot
from majestic.desktop_actions import DesktopActions
from majestic.family_features import QUESTIONS
from majestic.service_discord import ServicePanel
from majestic.store import Store
from test_audit_scenarios import Interaction
from test_discord_inventory import Gateway, guild_payload


class QuestionBuilderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "isolated.sqlite")

    def test_cards_edit_add_remove_move_and_preview(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QPointF, QMimeData
        from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton
        from majestic.question_builder import MIME, DragHandle, QuestionBuilder
        from majestic.ui import GarpiWindow

        app = QApplication.instance() or QApplication([])
        window = GarpiWindow(self.store, Path(self.store.path).parent, smoke=True)
        window.timer.stop()
        builder = QuestionBuilder(window, QUESTIONS)
        builder.resize(660, 600)
        builder.show()
        app.processEvents()

        def edit(label, key, hint):
            dialog, form = window.form_dialog("Тест")
            def accept():
                fields = [form.itemAt(row, form.ItemRole.FieldRole).widget() for row in (0, 5, 2)]
                for field, text in zip(fields, (label, key, hint)):
                    self.assertIsInstance(field, QLineEdit)
                    field.setText(text)
                return 1
            with patch.object(window, "form_dialog", return_value=(dialog, form)), patch.object(dialog, "exec", side_effect=accept):
                builder.edit(next((q for q in builder.questions if q["id"] == key), None))

        edit("Возраст кандидата на момент подачи", "age", "Укажите полных лет")
        edit("Как нашли сообщество?", "referral", "Укажите источник")
        added = builder.questions[-1]
        self.assertEqual(added["id"], "referral")
        source = builder.list.cards.itemAt(len(builder.questions)-1).widget().findChild(DragHandle)
        mime = QMimeData()
        mime.setData(MIME, b"referral")
        event = SimpleNamespace(source=lambda: source, mimeData=lambda:mime,
                                position=lambda:QPointF(10,0), acceptProposedAction=lambda:None)
        builder.list.dropEvent(event)
        app.processEvents()
        self.assertEqual(builder.read()[0]["id"], "referral")
        with patch.object(window, "confirm_dialog", return_value=False):
            builder.remove(added)
        self.assertIn(added, builder.questions)
        with patch.object(window, "confirm_dialog", return_value=True):
            builder.remove(added)
        self.assertNotIn(added, builder.questions)
        self.assertFalse(builder.move("photo", 0))
        builder.tabs.setCurrentIndex(1)
        self.assertFalse(any("фотограф" in item.text().lower() for item in builder.findChildren(QLabel)))
        self.assertEqual(next(q for q in builder.read() if q["id"] == "age")["hint"], "Укажите полных лет")
        builder.close()
        window.close()

    def test_saved_questions_and_discord_submission_preserve_old_snapshots(self):
        async def run():
            guild = Gateway(self.store, [guild_payload(100, "Test")]).guilds[0]
            old_answers = {q["id"]: "42" if q["type"] == "number" else "Existing" for q in QUESTIONS}
            self.store.recruitment_draft(100, 95, QUESTIONS, old_answers)
            number = self.store.recruitment_submit(100,95)
            with self.store.db() as db:
                db.execute("UPDATE recruitment SET photo=?,filename=? WHERE id=?",(b"existing fixture","character.png",number))
            self.store.recruitment_draft(100, 96, QUESTIONS, {"nick": "Draft"})
            old_application = self.store.recruitment_row(100, number)
            updated = [dict(q) for q in QUESTIONS if q["id"] != "families"]
            updated.insert(0, updated.pop(2))
            updated[0]["label"] = "Ваш возраст"
            updated.append(dict(id="referral", label="Источник", hint="Откуда узнали?", type="text", required=False))
            async with FamilyBot(self.store) as bot:
                worker = DesktopActions()
                worker.bot = bot
                with patch.object(worker, "resolve_guild", return_value=guild), patch.object(
                        worker, "operator", new=AsyncMock(return_value=(guild.get_member(92), 3))):
                    await worker.configure_service(100, "recruitment", {"questions": updated})
            reopened = Store(self.store.path)
            self.assertEqual(reopened.settings(100)["recruitment"]["questions"], updated)
            self.assertEqual(reopened.recruitment_row(100, number), old_application)
            self.assertEqual(reopened.recruitment_draft(100,96), (QUESTIONS, {"nick": "Draft"}))
            reopened.service_panel(100, "recruitment", 110, 500)
            async with FamilyBot(reopened) as bot:
                def interaction():
                    return Interaction(guild, guild.get_member(93))
                start = interaction()
                await ServicePanel(bot, "recruitment").children[0].callback(start)
                modal = start.response.send_modal.call_args.args[0]
                self.assertEqual(modal.children[0].label, "Ваш возраст")
                for _ in range(2):
                    for index, field in zip(modal.step, modal.children):
                        question = updated[index]
                        field._value = "43" if question["type"] == "number" else "Candidate" if question["required"] else ""
                    step = interaction()
                    await modal.on_submit(step)
                    view = step.response_view()
                    if view and view.children[0].label == "Продолжить анкету":
                        next_step = interaction()
                        await view.children[0].callback(next_step)
                        modal = next_step.response.send_modal.call_args.args[0]
                preview=step.response.send_message.call_args.kwargs
                self.assertIn("Готова к отправке",preview["embed"].description)
                self.assertTrue(preview["ephemeral"])
                self.assertNotIn("thumbnail",preview["embed"].to_dict())
                self.assertEqual([button.label for button in preview["view"].children],
                                 ["Отправить заявку","Изменить анкету","Отмена"])
                edited=interaction()
                await preview["view"].children[1].callback(edited)
                edit_modal=edited.response.send_modal.call_args.args[0]
                for index,field in zip(edit_modal.step,edit_modal.children):
                    field._value="44" if updated[index]["id"]=="age" else field.default or ""
                saved=interaction()
                await edit_modal.on_submit(saved)
                async def no_messages():
                    for message in ():
                        yield message
                channel=SimpleNamespace(id=110,history=lambda **kw:no_messages(),
                                        send=AsyncMock(return_value=SimpleNamespace(id=777)))
                current=saved.response.send_message.call_args.kwargs["view"]
                with patch("majestic.service_discord.review_channel",new=AsyncMock(return_value=channel)):
                    await current.children[0].callback(interaction())
                self.assertNotIn("file",channel.send.call_args.kwargs)
                self.assertNotIn("thumbnail",channel.send.call_args.kwargs["embed"].to_dict())
                new=reopened.recruitment_row(100,number+1)
                self.assertEqual(json.loads(new["questions"]),updated)
                self.assertEqual(json.loads(new["answers"])["age"],"44")
                self.assertIsNone(new["photo"])
                self.assertEqual(new["message"], 777)
        asyncio.run(run())
