import asyncio
import csv
import io
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from majestic.family_features import QUESTIONS
from majestic.recruitment_stats import UNKNOWN, statistics_csv
from majestic.service_discord import process_application
from majestic.store import Store


class RecruitmentStageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "test.sqlite3")
        self.store.update_settings(100, family_roles=[101], recruitment={"recruiter_roles": [102]})

    def application(self, member):
        answers = {q["id"]: str(member) if q["type"] == "number" else "Candidate" for q in QUESTIONS}
        self.store.recruitment_draft(100, member, QUESTIONS, answers)
        return self.store.recruitment_submit(100, member, b"test", "character.png")

    def test_identity_attribution_periods_and_unsigned_retention(self):
        self.store.update_directory(100, [(41, "Family", "Семья", "", False, True)], profiles=[
            (11, "=Синхронизированный", "123", "", {102: ["Рекрутер", ""]}, "", "avatar"),
        ])
        first, second, third, fourth = [self.application(member) for member in range(41, 45)]
        start = int(time.time()) - 1
        for number in (first, second, third):
            self.store.recruitment_action(100, number, 11, "interview")
            self.store.recruitment_action(100, number, 12, "claim")
            self.store.recruitment_action(100, number, 12, "accepted")
        self.store.recruitment_action(100, fourth, 12, "rejected", "Причина")
        self.store.update_directory(100, [], replace=False, departed=[42])
        result = self.store.recruitment_report(100, start, start+60)
        people = {row["member"]: row for row in result["people"]}
        reviewer, interviewer = people[12], people[11]
        self.assertEqual((reviewer["name"], interviewer["name"], interviewer["static"]), (UNKNOWN, "=Синхронизированный", "123"))
        self.assertEqual((reviewer["decided"], reviewer["accepted"], reviewer["rejected"], reviewer["interviews"]), (4, 3, 1, 0))
        self.assertEqual((interviewer["decided"], interviewer["interviews"]), (0, 3))
        self.assertEqual((reviewer["retained"], reviewer["left"], reviewer["unknown"], reviewer["retention"]), (1, 1, 1, .5))
        self.assertEqual(len(result["history"][12]), 4)
        self.assertEqual(self.store.recruitment_report(100, start-60, start)["overall"]["decided"], 0)
        self.assertFalse(self.store.recruitment_report(200, 0, 2**62)["people"])
        data = list(csv.reader(io.StringIO(statistics_csv([interviewer, reviewer])), delimiter=";"))
        self.assertTrue(data[1][0].startswith("'="))
        self.assertEqual(data[2][0], UNKNOWN)

    def test_shared_service_reopen_preserves_first_interview_and_rejects_duplicate_decision(self):
        number = self.application(41)

        async def run():
            bot = SimpleNamespace(event_lock=lambda _: asyncio.Lock(), call=lambda method, *args, **kwargs:
                                  asyncio.to_thread(getattr(self.store, method), *args, **kwargs),
                                  fetch_user=AsyncMock(return_value=SimpleNamespace(send=AsyncMock())))
            guild = SimpleNamespace(id=100, get_member=lambda _: SimpleNamespace(send=AsyncMock()))
            authorize = AsyncMock(return_value={})
            with patch("majestic.interviews.invitation", new=AsyncMock(return_value=(None, "Приглашён"))), patch(
                    "majestic.service_discord.publish_review", new=AsyncMock()):
                await process_application(bot, guild, number, 11, "interview", authorize=authorize)
                await process_application(bot, guild, number, 12, "pending", authorize=authorize)
                await process_application(bot, guild, number, 12, "interview", authorize=authorize)
                await process_application(bot, guild, number, 12, "rejected", "Причина", authorize=authorize)
                with self.assertRaisesRegex(ValueError, "уже рассмотрена"):
                    await process_application(bot, guild, number, 12, "rejected", "Повтор", authorize=authorize)
                row = self.store.recruitment_row(100, number)
                self.assertEqual((row["actor"], row["interviewer"], row["status"]), (12, 11, "rejected"))
        asyncio.run(run())

    def test_event_detail_card_opens_existing_event(self):
        from PySide6.QtWidgets import QApplication, QLabel, QPushButton
        from majestic.ui import GarpiWindow

        app = QApplication.instance() or QApplication([])
        window = GarpiWindow(self.store, self.store.path.parent, smoke=True)
        window.timer.stop()
        window.event_dialog = opened = unittest.mock.Mock()
        card = window.statistics_event_card(dict(id=42, title="Вечерний сбор", event_type="capt",
            state="completed", closed=True, starts=1700000000, organizer_name="Коллер", registered=4, eligible=4,
            present=3, capacity=6))
        detail = " ".join(item.text() for item in card.findChildren(QLabel))
        for value in ("Вечерний сбор", "Капт", "Коллер", "75%", "Вместимость: 6"):
            self.assertIn(value, detail)
        card.findChild(QPushButton).click()
        opened.assert_called_once_with(42)
        window.close()
        app.processEvents()
