from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from majestic.leave import day_window
from majestic.rank_catalog import criterion_progress, normalize_rule
from majestic.store import Store


def stamp(day, hour=0):
    return int(datetime(2030, 1, day, hour, tzinfo=timezone.utc).timestamp())


class LeaveTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "leave.sqlite3"
        self.store = Store(self.path)
        self.store.update_settings(10, zone="UTC")

    def submit(self, first="2030-01-04", last="2030-01-10"):
        return self.store.leave_submit(10, 15, first, last, "Тестовая заявка", now=stamp(1))

    def test_approved_leave_pauses_cycle_and_retains_attendance(self):
        number = self.submit()
        rule = normalize_rule({"title": "Явка", "kind": "visits", "period": "cycle", "days": 7, "threshold": 3})
        self.store.leave_action(10, number, 99, "approve", 1, "Согласовано", staff=True, now=stamp(2))
        self.assertEqual(self.store.leave_rows(10, 15, now=stamp(3))[0]["status"], "scheduled")
        self.assertEqual(self.store.leave_rows(10, 15, now=stamp(7))[0]["status"], "active")

        def visits(_, guild, member, kind, period, start, now):
            return sum(start <= value <= now for value in [stamp(2), stamp(3), stamp(6)])

        reopened = Store(self.path)
        with reopened.db() as db, patch("majestic.rank_catalog.attendance_requirement", side_effect=visits):
            paused = criterion_progress(db, 10, 15, rule, since=stamp(1), joined=None, blocks=0, now=stamp(7))
            resumed = criterion_progress(db, 10, 15, rule, since=stamp(1), joined=None, blocks=0, now=stamp(11))
        self.assertTrue(paused["cycle_paused"])
        self.assertEqual((paused["value"], paused["status"]), (3, "passed"))
        self.assertEqual(paused["cycle_remaining"], 4 * 86400)
        self.assertFalse(resumed["cycle_paused"])
        self.assertEqual((resumed["value"], resumed["cycle_deadline"]), (3, stamp(15)))
        self.assertEqual(reopened.leave_expire(10, stamp(11)), 1)
        self.assertEqual(Store(self.path).leave_expire(10, stamp(11)), 0)

    def test_revision_scope_overlap_and_early_finish(self):
        number = self.submit()
        with self.assertRaises(ValueError):
            self.submit("2030-01-10", "2030-01-12")
        for guild, actor, staff in ((11, 99, True), (10, 15, True), (10, 99, False)):
            with self.assertRaises(ValueError):
                self.store.leave_action(guild, number, actor, "approve", 1, "Проверено", staff=staff, now=stamp(2))
        self.store.leave_action(10, number, 99, "approve", 1, "Проверено", staff=True, now=stamp(2))
        with self.assertRaises(ValueError):
            self.store.leave_action(10, number, 15, "finish", 1, now=stamp(7))
        self.store.leave_action(10, number, 99, "extend", 2, "Продление",
                                staff=True, end_date="2030-01-12", now=stamp(7))
        self.store.leave_action(10, number, 15, "finish", 3, now=stamp(8))
        row = self.store.leave_rows(10, 15, now=stamp(8))[0]
        self.assertEqual((row["status"], row["ends"]), ("completed", stamp(8)))

    def test_calendar_day_includes_dst_day_end(self):
        first, end, days = day_window("Europe/Berlin", "2030-03-31", "2030-03-31")
        self.assertEqual((end - first, days), (23 * 3600, 1))

    def test_missed_excused_attendance_drops_denominator_but_voluntary_visit_stays(self):
        from majestic.attendance_scope import scope_totals

        first = self.submit()
        second = self.store.leave_submit(10, 16, "2030-01-04", "2030-01-10", "Тестовая", now=stamp(1))
        for number in (first, second):
            self.store.leave_action(10, number, 99, "approve", 1, "Проверено", staff=True, now=stamp(2))
        event = self.store.create(guild=10, channel=20, organizer=99, role=0, title="МП",
                                  description="", starts=stamp(6), place="", kind="МП", mandatory=False,
                                  emergency=False, members=[(15, "Первый"), (16, "Второй"), (17, "Третий")])
        self.store.transition(event, "completed")
        with self.store.db() as db:
            db.execute("UPDATE attendance_capture SET state='known' WHERE event=?", (event,))
            db.execute("DELETE FROM attendance_scope WHERE event=?", (event,))
            db.executemany("INSERT INTO attendance_scope VALUES(?,?,'[]')",
                           [(event, member) for member in (15, 16, 17)])
            db.execute("INSERT OR IGNORE INTO completed_lineup VALUES(?,?)", (event, 15))
            db.execute("INSERT INTO checkins VALUES(?,?,'attendance',?)", (event, 15, stamp(6)))
            self.assertEqual(scope_totals(db, event, statistics=True), (2, 1, {15}))
            self.assertEqual(scope_totals(db, event, statistics=False), (3, 1, {15}))

    def test_leave_notification_history_handles_repeated_startup(self):
        number = self.submit()
        self.store.leave_action(10, number, 99, "approve", 1, "Одобрено", staff=True, now=stamp(2))
        self.store.leave_expire(10, stamp(4))
        restarted = Store(self.path)
        restarted.leave_expire(10, stamp(5))
        restarted.leave_action(10, number, 99, "extend", 2, "Продлено",
                               staff=True, end_date="2030-01-12", now=stamp(5))
        restarted.leave_expire(10, stamp(13))
        notifications = restarted.leave_dm_pending(10)
        self.assertEqual([row["action"] for row in notifications], ["approve", "started", "extend", "completed"])
        event = notifications[0]["id"]
        self.assertFalse(restarted.leave_dm_transition(11, event, "pending", "uncertain"))
        self.assertTrue(restarted.leave_dm_transition(10, event, "pending", "uncertain"))
        self.assertFalse(Store(self.path).leave_dm_transition(10, event, "pending", "uncertain"))
        self.assertEqual(len(Store(self.path).leave_dm_pending(10)), 3)
