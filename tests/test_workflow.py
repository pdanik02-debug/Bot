import asyncio
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from majestic.bot import EventView, FamilyBot, publish
from majestic.store import Store, parse_date, summarize, write_csv


class Workflow(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "events.sqlite3"
        self.store = Store(self.path)
        self.now = int(time.time())
        self.event = self.store.create(
            guild=10, channel=20, organizer=30, role=40,
            title="Тренировка", description="Описание", starts=self.now + 3600,
            place="Штаб", kind="Плановый", mandatory=True, emergency=False,
            members=[(100, "Первый"), (101, "Второй")],
        )

    def test_edit_cancel_and_restore(self):
        self.assertTrue(self.store.edit(self.event, "Новый сбор", "", self.now + 7200, "Штаб", "Тренировка"))
        self.assertTrue(self.store.transition(self.event, "cancelled"))
        restored = Store(self.path)
        row = restored.event(self.event, 10)
        self.assertEqual((row["title"], row["revision"], row["state"]), ("Новый сбор", 1, "cancelled"))
        self.assertIsNone(restored.event(self.event, 11))
        self.assertFalse(restored.transition(self.event, "completed"))
        with self.assertRaises(ValueError):
            restored.reply(self.event, 100, "Первый", "yes")

    def test_only_one_response_per_member_and_history(self):
        for status, reason in (("yes", ""), ("late", "Пробки"), ("late", "Пробки")):
            self.store.reply(self.event, 100, "Первый", status, reason)
        rows = Store(self.path).report(guild=10)
        self.assertEqual((rows[0]["status"], rows[0]["present"]), ("late", 0))
        self.assertEqual(summarize(rows)["Без ответа"], 1)
        with self.store.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM reply_history").fetchone()[0], 2)

    def test_attendance_is_separate(self):
        self.store.reply(self.event, 100, "Первый", "no")
        with self.assertRaises(ValueError):
            self.store.confirm(self.event, 100, 30)
        with patch("majestic.store.time.time", return_value=self.now + 3601):
            self.store.confirm(self.event, 100, 30)
        self.assertTrue(self.store.transition(self.event, "completed"))
        row = self.store.report(member=100)[0]
        self.assertEqual((row["status"], row["present"]), ("no", 0))

    def test_reminders_reschedule_and_no_duplicate_after_restart(self):
        self.store.message(self.event, 999)
        self.assertEqual(list(self.store.pending(self.now)), [])
        self.store.update_settings(10, reminders_enabled=True)
        self.assertEqual(next(self.store.pending(self.now))[1], 60)
        self.assertTrue(self.store.claim(self.event, 0, 60, self.now))
        self.assertFalse(Store(self.path).claim(self.event, 0, 60, self.now))
        self.store.edit(self.event, "Перенос", "", self.now + 7200, "Штаб", "Плановый")
        self.assertFalse(self.store.claim(self.event, 0, 30, self.now))
        self.assertEqual(next(self.store.pending(self.now + 3600))[1], 60)
        self.assertTrue(self.store.claim(self.event, 1, 60, self.now + 3600))
        self.assertTrue(self.store.emergency_allowed(10, self.now))
        self.assertFalse(Store(self.path).emergency_allowed(10, self.now + 60))
        self.assertTrue(self.store.emergency_allowed(10, self.now + 1800))

    def test_link_and_shared_response(self):
        code = self.store.issue_code(100)
        self.assertEqual(self.store.consume_code(code, 500), 100)
        self.assertIsNone(self.store.consume_code(code, 501))
        self.store.reply(self.event, 100, "Первый", "yes")
        self.store.reply_telegram(self.event, 500, "Первый", "late")
        self.assertEqual(len(self.store.report(member=100)), 1)
        self.assertEqual(self.store.report(member=100)[0]["status"], "late")

    def test_timezone_csv_and_backup(self):
        utc = datetime.fromtimestamp(parse_date("12.12.2027 12:00", "Europe/Moscow"), timezone.utc)
        self.assertEqual(utc.hour, 9)
        with self.assertRaises(ValueError):
            parse_date("31.10.2027 02:30", "Europe/Berlin")
        self.store.reply(self.event, 100, "=1+1", "yes")
        csv = self.path.with_suffix(".csv")
        write_csv(csv, self.store.report())
        self.assertIn("'=1+1", csv.read_text(encoding="utf-8-sig"))
        backup = self.path.with_name("backup.sqlite3")
        self.store.backup(backup)
        self.assertEqual(Store(backup).report(member=100)[0]["status"], "yes")

    def test_discord_embed_publication_and_persistent_registration(self):
        async def scenario():
            bot = FamilyBot(self.store)
            channel = Mock()
            channel.send = AsyncMock(return_value=Mock(id=999))
            role = Mock()
            await publish(bot, self.event, channel, role, self.store.settings(10))
            self.assertIsNone(channel.send.call_args.args[0])
            embed = channel.send.call_args.kwargs["embed"]
            self.assertIn("**Участники (0/30)**", embed.description)
            self.assertIn("**Дата:** <t:", embed.description)
            self.assertIn("Свободных мест", embed.description)
            self.assertNotIn("Резерв", embed.description)
            self.assertIsNone(embed.footer.text)
            self.assertEqual(len(channel.send.call_args.kwargs["view"].children), 5)
            self.assertEqual(self.store.event(self.event)["message"], 999)
            restored = FamilyBot(Store(self.path))
            with patch.object(restored.reminders, "start"):
                await restored.setup_hook()
            view = next(view for view in restored.persistent_views if isinstance(view, EventView))
            self.assertTrue(view.is_persistent())
            self.assertEqual([button.custom_id for button in view.children],
                             [button.custom_id for button in EventView(bot,self.event,legacy=True).children]
                             +[f"cramer:roster:{self.event}"])
            self.assertIsNotNone(restored.tree.get_command("сбор"))
            await restored.close()
            await bot.close()

        asyncio.run(scenario())
