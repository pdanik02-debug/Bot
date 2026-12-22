from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from majestic.store import Store


class VoiceAuditTests(TestCase):
    def test_join_move_leave_dedup_and_unknown_duration_after_restart(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "voice.db"
            store = Store(path)
            self.assertIsNone(store.voice_transition(10, 30, None, 41, 1))
            store.save_voice_route(10, 99, 11)
            store.voice_transition(10, 30, None, 41, 10)
            self.assertIsNone(store.voice_transition(10, 30, None, 41, 10))
            store.voice_transition(10, 30, 41, 42, 25)
            self.assertIsNone(store.voice_transition(10, 30, 41, 42, 25))
            store = Store(path)
            store.voice_reconcile(10, {30: 42})
            store.voice_transition(10, 30, 42, None, 40)
            self.assertIsNone(store.voice_transition(10, 30, 42, None, 40))
            self.assertEqual(store.voice_logs(20), [])
            rows = list(reversed(store.voice_logs(10, 30)))
            self.assertEqual([(r["previous"], r["channel"], r["duration"]) for r in rows],
                             [(None, 41, None), (41, 42, 15), (42, None, None)])
            number = rows[-1]["id"]
            self.assertFalse(store.voice_delivery(20, number, "pending", "uncertain"))
            self.assertTrue(store.voice_delivery(10, number, "pending", "uncertain"))
            self.assertFalse(Store(path).voice_delivery(10, number, "pending", "uncertain"))
