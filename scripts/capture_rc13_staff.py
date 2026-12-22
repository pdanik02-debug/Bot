"""Capture the actual Staff Qt pages with synthetic API responses."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication
from majestic.staff_ui import PAGES, StaffWindow


def main(output):
    output.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    window = StaffWindow()
    window.resize(1280, 800)
    window.show()

    def capture(name):
        app.processEvents()
        if not window.grab().save(str(output / name)):
            raise RuntimeError(f"Could not save {name}")

    capture("00-login.png")
    window.token = "local-visual-fixture"
    window.request = lambda path, done, **options: None
    window.load_guilds([{"id": "11", "name": "CRAMER · TEST"}])
    sample = {"id": 25, "title": "Сбор семьи", "nickname": "Игрок тестовой семьи", "nick": "Кандидат",
              "member": "11223344556677889", "static_id": "1475", "starts": 1781000000,
              "stamp": 1780981000, "created": 1780981000, "ends": 1781300000, "registered": 9,
              "event_count": 5, "open_applications": 2, "members": 31, "promotions": 2, "sanctions": 3, "leave": 1,
              "events": [{"title": "Сбор семьи", "starts": 1781000000}], "status": "pending", "state": "pending",
              "reason": "Учебный сценарий приёмки", "note": "Скриншот тестовой передачи", "action": "Подана заявка",
              "actor": 123, "area": "Отпуска", "detail": "Решение ожидается", "rank": 5, "duties": "Коллер",
              "confirmed": 20, "amount": 40, "rate": "80%", "visits": 8, "eligible": 10,
              "accrued": 160000, "paid": 120000, "reserved": 40000, "unpriced": 0,
              "kind": "Сборы", "previous": 41, "channel": 42, "duration": 854, "sanction": 18}
    window.request = lambda path, done, **options: done(sample if path.endswith("/overview") else [sample])
    for index, page in enumerate(PAGES, 1):
        window.select(page)
        capture(f"{index:02d}-{PAGES[page][0].replace('/', '-')}.png")
    window.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
