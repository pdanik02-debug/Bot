"""Capture recruitment views from an isolated database without a Discord connection."""
import argparse
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QBuffer, QTimer, Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QApplication, QScrollArea

from majestic.app import configure_fonts
from majestic.family_features import QUESTIONS
from majestic.store import Store
from majestic.ui import GarpiWindow, STYLE


def capture(folder, width, height):
    app = QApplication([])
    configure_fonts(app)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    folder.mkdir(parents=True, exist_ok=True)
    photo = QPixmap(1800, 900)
    photo.fill(QColor("#572c3b"))
    stream = QBuffer()
    stream.open(QBuffer.OpenModeFlag.WriteOnly)
    assert photo.save(stream, "PNG")
    with tempfile.TemporaryDirectory() as local:
        root = Path(local)
        store = Store(root / "test.sqlite3")
        guild = 100
        store.update_settings(guild, family_roles=[1001], recruitment={"recruiter_roles": [1002]})
        store.update_directory(guild, [(21, "Кандидат №21", "Семья", "", False, True)], profiles=[
            (5, "Diana Cross", "428306", "", {1002: ["Рекрутер", "#fc4c67"]}, "", ""),
            (6, "Mira North", "604823", "", {1002: ["Рекрутер", "#fc4c67"]}, "", ""),
        ])
        ids = []
        for member in range(21, 39):
            answers = {q["id"]: str(member) if q["type"] == "number" else "Ответ тестового кандидата" for q in QUESTIONS}
            answers["nick"] = "Кандидат с длинным именем" if member == 38 else f"Кандидат {member}"
            store.recruitment_draft(guild, member, QUESTIONS, answers)
            ids.append(store.recruitment_submit(guild, member, bytes(stream.data()), "character.png"))
        store.recruitment_action(guild, ids[0], 5, "interview")
        store.recruitment_action(guild, ids[0], 6, "claim")
        store.recruitment_action(guild, ids[0], 6, "accepted")
        store.recruitment_action(guild, ids[1], 5, "rejected", "Тестовый отказ")
        window = GarpiWindow(store, root, smoke=True)
        window.timer.stop()
        if app.platformName() == "windows":
            window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        window.resize(width, height)
        window.show()
        window.go("Рекрутинг")

        def shot(name):
            app.processEvents()
            window.fit_recruitment_tab()
            app.processEvents()
            tab = window.recruit_tabs.currentWidget()
            assert tab.height() >= tab.layout().minimumSize().height(), name
            page = window.stack.currentWidget().findChild(QScrollArea)
            assert page.horizontalScrollBar().maximum() == 0, name
            assert window.grab().save(str(folder / f"{name}.png")), name

        shot("01-applications")
        window.recruit_tabs.setCurrentIndex(1)
        shot("02-recruiters")
        window.recruit_tabs.setCurrentIndex(2)
        shot("03-statistics")

        def modal(name, action, bottom=False):
            result = []
            def save():
                dialog = app.activeModalWidget()
                if dialog is not None:
                    area = dialog.findChild(QScrollArea)
                    if bottom and area:
                        area.verticalScrollBar().setValue(area.verticalScrollBar().maximum())
                    result.append(dialog.grab().save(str(folder / f"{name}.png")))
                    dialog.reject()
            QTimer.singleShot(110, save)
            action()
            assert result == [True], name

        modal("04-application", lambda: window.recruit_application(guild, ids[-1]))
        modal("05-photo", lambda: window.recruit_application(guild, ids[-1]), bottom=True)
        person = store.recruitment_report(guild, 0, 2**62)["people"][0]
        modal("06-recruiter-profile", lambda: window.recruiter_profile(guild, person, 0, 2**62))
        window.hide()
        print(f"PASS: {app.platformName()}, DPR {window.devicePixelRatio():.2f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--width", type=int, default=1440)
    parser.add_argument("--height", type=int, default=900)
    args = parser.parse_args()
    capture(args.folder, args.width, args.height)
