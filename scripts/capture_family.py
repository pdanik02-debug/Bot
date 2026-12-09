"""Capture the integrated family screens from an isolated SQLite fixture."""
import argparse
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QApplication, QLabel, QScrollArea

from majestic.app import configure_fonts
from majestic.store import Store
from majestic.ui import GarpiWindow, STYLE


def capture(folder, width, height):
    app = QApplication([])
    configure_fonts(app)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as local:
        directory = Path(local)
        store = Store(directory / "isolated.sqlite3")
        guild = 100
        store.update_settings(guild, family_roles=[101])
        players = [(1, "Diana Cross", "Руководство", "", True, True),
                   (2, "Arcen Vale", "Коллер", "", True, True),
                   (3, "Mira North", "Рекрутер", "", False, True),
                   (4, "Leon Hale", "", "", False, True),
                   (5, "Sofia Gray", "Участник семьи", "", False, True)]
        profiles = [(identifier, name, str(428305 + identifier), "", {101: ["Участник семьи", "#fc4c67"],
                     **({102: ["Коллер", "#9be1c3"]} if caller else {})}, name, "")
                    for identifier, name, _, _, caller, _ in players if identifier != 4]
        store.update_directory(guild, players, profiles=profiles)
        store.audit(guild, None, 1, "Участник 1 · Назначена роль «Коллер»")
        window = GarpiWindow(store, directory, smoke=True)
        window.timer.stop()
        if app.platformName() == "windows":
            window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        window.resize(width, height)
        window.show()
        window.receive_inventory([{"id": guild, "name": "Изолированный тестовый сервер",
                                   "available": True, "channels": [], "voice": [],
                                   "roles": [(101, "Участник семьи"), (102, "Коллер"), (103, "Рекрутер")],
                                   "assignable_roles": [101, 102, 103], "member_joined": {1: 1794500000}}])
        window.go("Состав семьи")

        def shot(name):
            app.processEvents()
            assert window.width() == width and window.height() == height
            area = window.stack.currentWidget().findChild(QScrollArea)
            assert area.horizontalScrollBar().maximum() == 0, name
            assert area.widget().minimumSizeHint().width() <= area.viewport().width(), name
            assert window.grab().save(str(folder / f"{name}.png")), name

        assert window.family_table.rowCount() == 5
        shot("01-directory")
        window.filters["Состав семьи"]["search"].setText("428306")
        assert window.family_table.rowCount() == 1
        window.open_family_member(0)
        app.processEvents()
        assert window.profile_key == (guild, 1)
        assert any("Вступление" in label.text() and "Нет данных" not in label.text()
                   for label in window.family_list_card.parentWidget().findChildren(QLabel))
        shot("02-profile")
        window.close_profile()
        window.filters["Состав семьи"]["search"].clear()
        window.toggle_family_management()
        window.family_table.selectRow(1)
        shot("03-management")
        result = []

        def close_role_dialog():
            dialog = app.activeModalWidget()
            if dialog:
                result.append(dialog.grab().save(str(folder / "04-role-dialog.png")))
                dialog.reject()

        QTimer.singleShot(100, close_role_dialog)
        window.manage_family_roles()
        assert result == [True]
        window.hide()
        print(f"PASS: {app.platformName()} {window.width()}x{window.height()}, DPR {window.devicePixelRatio():.2f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--width", type=int, default=1440)
    parser.add_argument("--height", type=int, default=900)
    args = parser.parse_args()
    capture(args.folder, args.width, args.height)
