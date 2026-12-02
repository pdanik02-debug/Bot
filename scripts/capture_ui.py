"""Capture the desktop using an isolated, populated SQLite database."""
import sys
import tempfile
import time
from datetime import datetime, timedelta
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
    ("16-connections", "Подключения"),
)


def seed(store):
    people = [(301, "Garpi", "Руководство"), (302, "Karamelka", "Коллер"), (303, "Alex", "Основной состав"),
              (304, "Max", "Основной состав"), (305, "Mira", "Основной состав")]
    store.update_settings(101, channels={"public": 201, "control": 202, "history": 203,
                          "stats": 204, "audit": 205, "voice": 206},
                          family_roles=[401], access={"caller": [402], "lead": [403], "admin": [404]})
    store.update_directory(101, [(member, name, rank, "", int(member in (301,302))) for member,name,rank in people])
    for member, name, _ in people:
        store.profile(101, member, name, str(21400 + member))
    now = int(time.time())
    for index, title in enumerate(("Капт", "Тренировка", "Война семей", "Капт", "Общий сбор",
                                   "Захват территории", "Тренировка", "Капт", "Общий сбор")):
        event = store.create(guild=101, channel=201, organizer=301+index%2, role=0, title=title,
                             description="Проверьте экипировку и будьте на связи.", starts=now+3600,
                             place="Особняк семьи", kind=title, mandatory=False, emergency=False,
                             members=[(member,name) for member,name,_ in people])
        store.set_registration(event, 301, capacity=30 if index%2 == 0 else 40)
        for member,name,_ in people[:3+index%3]:
            store.signup(event, member, name, [401])
        stamp = now + (index-6)*86400 + 3600
        with store.db() as db:
            db.execute("UPDATE events SET starts=? WHERE id=?", (stamp,event))
        if index < 7:
            finished = "cancelled" if index == 2 else "completed"
            with store.db() as db:
                for member, _, _ in people[:2+index%3]:
                    db.execute("INSERT INTO attendance VALUES(?,?,?)", (event,member,301))
            store.transition(event, finished)
    return [{"id": 101, "name": "Garpi Family", "channels": [
        (201, "сборы", False, []), (202, "управление-сборами", True, []),
        (203, "история", True, []), (204, "статистика", True, []), (205, "журнал", True, [])],
        "voice": [(206, "Штаб")], "roles": [(401,"Основной состав"),(402,"Коллер"),
                                            (403,"Руководство"),(404,"Администратор")]}]


def capture(folder):
    app = QApplication([])
    configure_fonts(app)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as local:
        directory = Path(local)
        store = Store(directory / "garpi.sqlite3")
        inventory = seed(store)
        window = GarpiWindow(store, directory, smoke=True)
        window.timer.stop()
        window.receive_inventory(inventory)
        if app.platformName() == "windows":
            window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        window.show()
        window.resize(1280, 820)
        for name, page in PAGES:
            window.go(page)
            if page == "Календарь":
                window.choose_day(datetime.now(window.zone()).date()+timedelta(days=1))
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()
            image = window.grab()
            if image.isNull() or not image.save(str(folder / f"{name}.png")):
                raise RuntimeError(f"Не удалось снять {page}")
        window.go("Состав семьи")
        window.show_profile(dict(store.directory(101)[0]))
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
        if not window.grab().save(str(folder / "04-profile.png")):
            raise RuntimeError("Не удалось снять профиль")
        window.hide()


if __name__ == "__main__":
    capture(Path(sys.argv[1]))
