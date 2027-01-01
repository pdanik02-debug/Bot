"""Checked local writes. No credentials or business payloads in the worker command."""
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile


def sqlite_message(error):
    code = getattr(error, "sqlite_errorcode", 0) & 255
    reason = {
        sqlite3.SQLITE_BUSY: "база занята другим процессом",
        sqlite3.SQLITE_LOCKED: "запись заблокирована",
        sqlite3.SQLITE_READONLY: "база открыта только для чтения",
        sqlite3.SQLITE_FULL: "на диске недостаточно места",
        sqlite3.SQLITE_CANTOPEN: "не удалось открыть файл базы",
        sqlite3.SQLITE_CONSTRAINT: "нарушено ограничение целостности",
        sqlite3.SQLITE_IOERR: "ошибка чтения или записи диска",
    }.get(code, "ошибка SQLite")
    return f"Запись не подтверждена — {reason} ({getattr(error, 'sqlite_errorname', 'SQLite')})."


_FLAGS = {"tray", "autostart_bot", "reconnect", "daily_backup", "window/remember", "rc12/sidebar_collapsed"}


def preference_worker(mode, filename, payload):
    """Use a separate process on both sides of sync to avoid Qt's shared write cache."""
    from PySide6.QtCore import QSettings

    values = json.loads(payload)
    if mode not in ("write", "verify") or not isinstance(values, dict) or not values.keys() <= _FLAGS:
        return 2
    if any(type(value) is not bool for value in values.values()):
        return 2
    if filename:
        if not Path(filename).is_absolute() or not filename.lower().endswith(".ini"):
            return 2
        settings = QSettings(filename, QSettings.Format.IniFormat)
    else:
        settings = QSettings("Majestic", "FamilyControl")
    settings.setFallbacksEnabled(False)
    settings.sync()
    if settings.status() != QSettings.Status.NoError:
        return 3
    if mode == "write":
        for key, value in values.items():
            settings.setValue(key, value)
        if values.get("window/remember") is False:
            settings.remove("window/geometry")
        settings.sync()
        return 0 if settings.status() == QSettings.Status.NoError else 3
    if any(not settings.contains(key) or settings.value(key, type=bool) != value
           for key, value in values.items()):
        return 4
    if values.get("window/remember") is False and settings.contains("window/geometry"):
        return 4
    return 0


def save_preferences(settings, expected, values):
    """Check a form snapshot under a common per-profile lock. Only touch managed fields."""
    from PySide6.QtCore import QLockFile, QSettings

    path = settings.fileName()
    key = hashlib.sha256(path.encode()).hexdigest()
    lock = QLockFile(str(Path(tempfile.gettempdir()) / f"cramer-{key}.lock"))
    if not lock.tryLock(100):
        raise ValueError("Настройки заняты другим окном. Повторите сохранение.")
    try:
        settings.sync()
        if settings.status() != QSettings.Status.NoError:
            raise ValueError("Не удалось прочитать настройки. Проверьте файл и права доступа.")
        for field, old in expected.items():
            actual = settings.value(field, old, type=bool)
            if actual != old and actual != values[field]:
                raise ValueError("Настройки изменены другим окном. Сравните значения перед записью.")
        filename = path if settings.format() == QSettings.Format.IniFormat else ""
        if not filename and (settings.organizationName(), settings.applicationName()) != ("Majestic", "FamilyControl"):
            raise ValueError("Неизвестный профиль настроек.")
        cmd = [sys.executable]
        if not getattr(sys, "frozen", False):
            cmd.append(str(Path(__file__).resolve().parents[1] / "run.py"))
        for phase in ("write", "verify"):
            try:
                result = subprocess.run([*cmd, "--cramer-preferences", phase, filename, json.dumps(values)],
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=10)
            except (OSError, subprocess.TimeoutExpired) as error:
                raise ValueError("Запись не подтверждена. Проверьте настройки перед повтором.") from error
            if result.returncode:
                raise ValueError("Не удалось подтвердить запись настроек. Проверьте путь и права доступа.")
        settings.sync()
        if settings.status() != QSettings.Status.NoError or any(
                not settings.contains(k) or settings.value(k, type=bool) != v for k, v in values.items()):
            raise ValueError("Настройки после записи отличаются. Перечитайте данные.")
    finally:
        lock.unlock()
