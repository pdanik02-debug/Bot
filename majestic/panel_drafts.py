"""Explicit, local drafts. Published revisions always come from the operator service."""
import hashlib
import json
from pathlib import Path

from PySide6.QtCore import QIODevice, QLockFile, QSaveFile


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
                isinstance(row, dict) and row.get("id") == key and isinstance(row.get("config"), dict)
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
