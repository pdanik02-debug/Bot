from unittest import TestCase
from unittest.mock import patch

from majestic.rank_catalog import criterion_progress, normalize_rule


class CycleTests(TestCase):
    def test_incomplete_cycle_resets_at_deadline_without_shifting_prior_period(self):
        start = 2000000
        week = 7 * 86400
        rule = normalize_rule({"title": "Явка", "kind": "visits", "period": "cycle", "days": 7, "threshold": 3})
        with patch("majestic.rank_catalog.attendance_requirement", side_effect=[2, 0, 3]) as count:
            def progress(now):
                return criterion_progress(None, 10, 20, rule, since=start, joined=None, blocks=0, now=now)

            before, boundary, reached = map(progress, [start + week - 1, start + week, start + week + 5])
        self.assertEqual((before["status"], before["value"], before["cycle_deadline"]),
                         ("failed", 2, start + week))
        self.assertEqual((boundary["status"], boundary["value"], boundary["cycle_start"]),
                         ("failed", 0, start + week))
        self.assertEqual(reached["status"], "passed")
        self.assertEqual(count.call_args_list[1].args[-2:], (start + week, start + week))

    def test_unknown_anchor_and_unsupported_rules(self):
        prototype = {"title": "Явка", "kind": "visits", "period": "cycle", "days": 7, "threshold": 3}
        for changes in ({"days": 0}, {"threshold": 0}, {"kind": "rate"}, {"operator": "="}):
            with self.assertRaises(ValueError):
                normalize_rule(prototype | changes)
        result = criterion_progress(None, 10, 20, normalize_rule(prototype),
                                    since=None, joined=None, blocks=0, now=100)
        self.assertEqual(result["status"], "unknown")
        self.assertNotIn("cycle_deadline", result)

    def test_first_visit_starts_clock_and_completed_cycle_can_be_retained(self):
        start = 2000000
        week = 7 * 86400
        first = start + 54
        rule = normalize_rule({"title": "Явка", "kind": "visits", "period": "cycle_first",
                               "days": 7, "threshold": 2, "retain": True})
        with patch("majestic.rank_catalog.attendance_marks", return_value=[]):
            result = criterion_progress(None, 10, 20, rule, since=start, joined=None, blocks=0, now=start+40)
            self.assertTrue(result["cycle_waiting"])
        with patch("majestic.rank_catalog.attendance_marks", return_value=[first, first+10]):
            result = criterion_progress(None, 10, 20, rule, since=start, joined=None, blocks=0, now=first+week+1)
            self.assertTrue(result["cycle_retained"])
            self.assertEqual((result["value"], result["cycle_start"]), (2, first+week))
        with patch("majestic.rank_catalog.attendance_marks", return_value=[first]):
            result = criterion_progress(None, 10, 20, rule, since=start, joined=None, blocks=0, now=first+week+1)
            self.assertEqual((result["value"], result["status"]), (0, "failed"))

    def test_calendar_week_respects_local_midnight_across_dst(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from majestic.rank_catalog import calendar_cycle

        zone = ZoneInfo("Europe/Berlin")
        since = int(datetime(2030, 3, 27, 16, tzinfo=zone).timestamp())
        sunday = int(datetime(2030, 3, 31, 13, tzinfo=zone).timestamp())
        midnight = int(datetime(2030, 4, 1, tzinfo=zone).timestamp())
        start, deadline, paused, remaining, index = calendar_cycle(zone.key, since, 7, sunday, [])
        self.assertEqual((start, deadline, paused, remaining), (since, midnight, False, midnight-sunday))
        self.assertNotEqual(index(midnight-1), index(midnight))
