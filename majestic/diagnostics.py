"""Read-only diagnostics. Results contain no data rows or credentials."""
from tempfile import TemporaryDirectory
from pathlib import Path
import sqlite3
from contextlib import closing

from .workspace import month_window

CHECKS = ("Подключение Discord", "Права бота и каналы", "Синхронизация ролей", "Целостность базы",
          "Сборы, капты и таймеры", "Финансовый модуль", "Рекрутинг", "Статистические периоды",
          "Резервное копирование")


def local_diagnostics(store, guild):
    results = {}
    with store.db() as db:
        db.execute("PRAGMA query_only=ON")
        healthy = (db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
                   and db.execute("PRAGMA foreign_key_check").fetchone() is None)
        results[CHECKS[3]] = ("Проверено локально · SQLite и внешние ключи" if healthy
                              else "Ошибка локальной проверки целостности")
        overfilled = db.execute("""SELECT 1 FROM events e JOIN registration_config c ON c.event=e.id
            WHERE e.guild=? AND e.state='active' AND c.capacity<
            (SELECT COUNT(*) FROM signups s WHERE s.event=e.id AND s.reserved=0) LIMIT 1""", (guild,)).fetchone()
        results[CHECKS[4]] = ("Ошибка · превышен лимит основного состава" if overfilled
                              else "Проверено локально · вместимость. Таймер Discord не проверялся")
        db.execute("SELECT 1 FROM finance_lineup LIMIT 1").fetchone()
        db.execute("SELECT 1 FROM recruitment_drafts LIMIT 1").fetchone()
        results[CHECKS[5]] = "Проверено локально · хранилище итогового состава"
        results[CHECKS[6]] = "Проверено локально · хранилище анкет"
    try:
        month_window(store.settings(guild)["zone"])
        results[CHECKS[7]] = "Проверено локально · границы месяца в зоне сервера"
    except (ValueError, KeyError):
        results[CHECKS[7]] = "Ошибка · часовой пояс сервера недействителен"
    with TemporaryDirectory() as folder:
        target = Path(folder) / "check.sqlite3"
        store.backup(target)
        with closing(sqlite3.connect(target.as_uri()+"?mode=ro", uri=True)) as copy:
            healthy = copy.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        results[CHECKS[8]] = ("Проверено локально · временная копия SQLite" if healthy
                              else "Ошибка проверки временной копии")
    return results
