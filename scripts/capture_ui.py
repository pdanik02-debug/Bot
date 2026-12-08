"""Capture the desktop using an isolated SQLite database without seeded data."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QApplication

from majestic.app import configure_fonts
from majestic.store import Store
from majestic.ui import GarpiWindow, STYLE

PAGES = (
    ("01-dashboard", "Главная"), ("02-calendar", "Календарь"), ("03-members", "Состав семьи"),
    ("05-callers", "Коллеры"), ("06-templates", "Шаблоны"), ("07-permissions", "Каналы и права"),
    ("08-design", "Оформление"), ("09-logs", "Журнал действий"), ("12-history", "История"),
    ("13-events", "Сборы"), ("14-statistics", "Статистика"), ("15-settings", "Настройки"),
    ("16-connections", "Подключения"), ("17-recruitment", "Рекрутинг"),
)


def capture(folder):
    app = QApplication([])
    configure_fonts(app)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as local:
        directory = Path(local)
        store = Store(directory / "garpi.sqlite3")
        window = GarpiWindow(store, directory, smoke=True)
        window.timer.stop()
        if app.platformName() == "windows":
            window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        window.show()
        window.resize(1280, 820)
        for name, page in PAGES:
            if page == "Рекрутинг":
                window.receive_inventory([{"id": 11, "name": "Тестовый сервер", "available": True,
                                           "channels": [], "voice": [], "roles": []}])
            window.go(page)
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()
            image = window.grab()
            if image.isNull() or not image.save(str(folder / f"{name}.png")):
                raise RuntimeError(f"Не удалось снять {page}")
        window.hide()


if __name__ == "__main__":
    capture(Path(sys.argv[1]))
