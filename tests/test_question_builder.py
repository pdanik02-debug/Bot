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
from majestic.family_features import PHOTO_QUESTION, QUESTIONS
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
        last = builder.list.cards.itemAt(len(builder.questions)).widget()
        self.assertIn(PHOTO_QUESTION["label"], last.findChild(QLabel).text())
        self.assertFalse(last.findChildren(QPushButton))
        builder.tabs.setCurrentIndex(1)
        self.assertTrue(any(PHOTO_QUESTION["label"] in item.text()
                            for item in builder.tabs.widget(1).findChildren(QLabel)))
        self.assertEqual(next(q for q in builder.read() if q["id"] == "age")["hint"], "Укажите полных лет")
        builder.close()
        window.close()

    def test_saved_questions_and_discord_submission_preserve_old_snapshots(self):
        async def run():
            guild = Gateway(self.store, [guild_payload(100, "Test")]).guilds[0]
            old_answers = {q["id"]: "42" if q["type"] == "number" else "Existing" for q in QUESTIONS}
            self.store.recruitment_draft(100, 95, QUESTIONS, old_answers)
            number = self.store.recruitment_submit(100, 95, b"existing fixture", "character.png")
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
                self.assertIn("Ожидается фотография",step.response.send_message.call_args.kwargs["embed"].description)
                self.assertFalse(any(b.label=="Отправить заявку" for b in step.response_view().children))
                # Encode a fresh valid PNG through Qt for the real attachment decoder.
                from PySide6.QtGui import QImage
                image = QImage(8, 8, QImage.Format.Format_RGB32)
                image.fill(0xff335577)
                file = Path(self.store.path).with_suffix(".png")
                self.assertTrue(image.save(str(file)))
                png = file.read_bytes()
                photo = SimpleNamespace(size=len(png), filename="avatar.png", read=AsyncMock(return_value=png))
                channel = SimpleNamespace(id=110, history=lambda **kw: no_messages(),
                                          send=AsyncMock(return_value=SimpleNamespace(id=777)))
                async def no_messages():
                    for message in ():
                        yield message
                upload = interaction()
                with patch("majestic.service_discord.review_channel", new=AsyncMock(return_value=channel)), patch.object(
                        type(guild), "filesize_limit", new=8 * 1024 * 1024):
                    choose = interaction()
                    await next(b for b in step.response_view().children if b.label=="Прикрепить фото").callback(choose)
                    upload_modal = choose.response.send_modal.call_args.args[0]
                    with patch.object(type(upload_modal.image.component), "values", new_callable=lambda: property(lambda _: [photo])):
                        await upload_modal.on_submit(upload)
                    self.assertIsNone(reopened.recruitment_row(100,number+1))
                    preview=upload.followup.send.call_args.kwargs
                    self.assertIn("Готова к отправке",preview["embed"].description)
                    send=next(b for b in preview["view"].children if b.label=="Отправить заявку")
                    await send.callback(interaction())
                sent = channel.send.call_args.kwargs
                self.assertEqual(sent["file"].filename, "character.png")
                self.assertTrue(upload.followup.send.call_args.kwargs["ephemeral"])
                new = reopened.recruitment_row(100, number + 1)
                self.assertEqual(json.loads(new["questions"]), updated)
                self.assertEqual(new["photo"], png)
                self.assertEqual(new["message"], 777)
        asyncio.run(run())
