from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from majestic.store import Store
from majestic.work_journal import work_journal


class WorkJournalTests(TestCase):
    def test_private_history_separate_and_search_guild_scoped(self):
        with TemporaryDirectory() as folder:
            store = Store(Path(folder) / "test.sqlite3")
            store.save_leave_policy(10, 52, {"minimum": 2})
            store.audit(10, 32, 52, "Сбор завершён")
            store.audit(20, 77, 85, "Сбор завершён")
            store.audit(10, None, 52, "Изменены приоритеты рангов")
            allowed = work_journal(store, 10, {"events", "leave"}, "СБОР")
            self.assertEqual([(row["action"], row["detail"]) for row in allowed],
                             [("Сбор завершён", "Мероприятие №32")])
            administrative = work_journal(store, 10, {"administration"})
            self.assertEqual([row["action"] for row in administrative], ["Настройки отпуска изменены"])
