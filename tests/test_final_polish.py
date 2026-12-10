import tempfile
import time
import unittest
from pathlib import Path

from majestic.family_features import QUESTIONS
from majestic.store import Store


class FinalPolishTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.sqlite3"
        self.store = Store(self.path)
        self.store.update_settings(100, family_roles=[91], statistics_roles=[92])
        self.store.update_directory(100, [(1, "Игрок", "Семья", "", True, True)], profiles=[
            (1, "Игрок", "123", "", {91: ["Семья", ""], 92: ["Статистика", ""]}, "", ""),
            (2, "Вне допуска", "456", "", {91: ["Семья", ""]}, "", ""),
        ])

    def event(self):
        now = int(time.time())
        return self.store.create(guild=100, channel=74, organizer=1, role=0, title="БАНК",
                                 description="", starts=now+5, place="", kind="Сбор", mandatory=False,
                                 emergency=False, members=[(1, "Игрок"), (2, "Резерв")], registration={"capacity": 1})

    def test_snapshot_is_stable_and_removal_does_not_change_contract(self):
        event = self.event()
        start = self.store.event(event)["starts"]
        self.store.signup(event, 1, "Игрок", [91, 92])
        self.store.signup(event, 2, "Резерв", [91])
        self.store.ready(event, 2)
        self.store.checkin(event, 1, now=start)
        self.store.auto_close(start)
        self.store.transition(event, "completed")
        self.store.update_settings(100, family_roles=[93], statistics_roles=[94])
        self.assertEqual(Store(self.path).event_scope(event), (1, 1, {1}))
        self.store.remove_visit(100, event, 1, 99, "Тестовая корректировка")
        self.assertEqual(self.store.event_scope(event), (1, 0, set()))
        self.assertEqual([row["member"] for row in self.store.finance_lineup(100, event)[1]], [1])

    def test_legacy_event_denominator_is_unknown(self):
        event = self.event()
        with self.store.db() as db:
            db.execute("DELETE FROM attendance_capture WHERE event=?", (event,))
        self.store.transition(event, "completed")
        self.assertEqual(self.store.event_scope(event), (None, None, set()))

    def test_delete_is_scoped_atomic_and_keeps_payout(self):
        event, active = self.event(), self.event()
        self.store.signup(event, 1, "Игрок", [91, 92])
        self.store.transition(event, "completed")
        self.store.bonus_export(100, event, 1, 250001, 70)
        with self.assertRaises(ValueError):
            self.store.trash_operation(100, [event, active], 1, "delete")
        self.assertIsNotNone(self.store.event(event))
        self.store.trash_operation(100, [event], 1, "delete")
        self.assertIsNone(self.store.event(event))
        self.assertTrue(self.store.event(active))
        with self.store.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM bonus_exports").fetchone()[0], 1)
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
        backup = sorted(self.path.parent.glob("*.before-delete-*.sqlite3"))[-1]
        restored = Store(backup)
        self.assertIsNotNone(restored.event(event))

    def test_interview_completion_and_archive_keep_decision_statistics(self):
        answers = {q["id"]: "321" if q["type"] == "number" else "Кандидат" for q in QUESTIONS}
        self.store.recruitment_draft(100, 13, QUESTIONS, answers)
        number = self.store.recruitment_submit(100, 13, b"fixture", "photo.png")
        self.store.recruitment_action(100, number, 1, "interview")
        self.store.recruitment_lifecycle(100, number, 1, "finish_interview")
        with self.assertRaises(ValueError):
            self.store.recruitment_lifecycle(100, number, 1, "finish_interview")
        self.store.recruitment_action(100, number, 2, "rejected", "Проверка")
        self.store.recruitment_lifecycle(100, number, 1, "archive")
        self.assertEqual(self.store.recruitment_row(100, number)["archived"], 1)
        self.store.recruitment_lifecycle(100, number, 1, "delete")
        self.assertIsNone(self.store.recruitment_row(100, number))
        report = self.store.recruitment_report(100, 0, 2**62)
        self.assertEqual((report["overall"]["interviews"], report["overall"]["finished"],
                          report["overall"]["rejected"]), (1, 1, 1))
