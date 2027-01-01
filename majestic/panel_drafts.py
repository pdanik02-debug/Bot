"""Explicit, local drafts. Published revisions always come from the operator service."""
import hashlib
import json
from pathlib import Path

from PySide6.QtCore import QIODevice, QLockFile, QSaveFile


def _valid(config):
    from .custom_panels import ADAPTERS

    return (isinstance(config, dict) and isinstance(config.get("title"), str)
            and isinstance(config.get("description", ""), str)
            and isinstance(config.get("color", ""), str)
            and type(config.get("channel", 0)) is int
            and isinstance(config.get("roles", []), list)
            and all(type(role) is int for role in config.get("roles", []))
            and isinstance(config.get("buttons", []), list) and len(config.get("buttons", [])) <= 5
            and all(isinstance(item, dict) and isinstance(item.get("label"), str)
                    and isinstance(item.get("roles", []), list)
                    and all(type(role) is int for role in item.get("roles", []))
                    and isinstance(item.get("adapter"), str)
                    and (not item["adapter"] or item["adapter"] in ADAPTERS)
                    for item in config.get("buttons", [])))


class PanelDrafts:
    def __init__(self, directory, profile, guild):
        key = hashlib.sha256(f"{profile}|{guild}".encode()).hexdigest()
        self.path = Path(directory) / "panel-drafts" / (key + ".json")

    def read(self):
        try:
            records = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            raise ValueError("Не удалось прочитать черновики. Файл оставлен без изменений.") from exc
        if not isinstance(records, dict) or not all(
                isinstance(row, dict) and row.get("id") == key and _valid(row.get("config"))
                and "revision" in row for key, row in records.items()):
            raise ValueError("Неизвестный формат черновиков. Файл оставлен без изменений.")
        return records

    def change(self, key, expected, replacement):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(self.path) + ".lock")
        if not lock.tryLock(100):
            raise ValueError("Черновик открыт для записи в другом окне.")
        try:
            records = self.read()
            if records.get(key) != expected:
                raise ValueError("Черновик изменён в другом окне. Сравните версии перед сохранением.")
            if replacement is None:
                records.pop(key, None)
            else:
                if replacement["id"] != key or not _valid(replacement.get("config")):
                    raise ValueError("Проверьте поля черновика.")
                records[key] = replacement
            stream = QSaveFile(str(self.path))
            payload = json.dumps(records, ensure_ascii=False).encode()
            if (not stream.open(QIODevice.OpenModeFlag.WriteOnly)
                    or stream.write(payload) != len(payload) or not stream.commit()):
                raise ValueError("Не удалось записать черновик. Проверьте доступ к папке.")
            if self.read() != records:
                raise ValueError("Не удалось подтвердить сохранение черновика.")
        finally:
            lock.unlock()
