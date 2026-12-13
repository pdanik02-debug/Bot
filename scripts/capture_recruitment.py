"""Capture recruitment views from an isolated database without a Discord connection."""
import argparse
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QBuffer, QTimer, Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QApplication, QLineEdit, QScrollArea, QTableWidget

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
        players = [(21, "Garpi", "Руководство", "", True, True),
                   (22, "Zloy", "Участник семьи", "", False, True),
                   (23, "Arcen", "Участник семьи", "", False, True)]
        store.update_directory(guild, players, profiles=[
            (5, "Diana Cross", "428306", "", {1002: ["Рекрутер", "#fc4c67"]}, "", ""),
            (6, "Mira North", "604823", "", {1002: ["Рекрутер", "#fc4c67"]}, "", ""),
            *((identifier, name, str(423284+identifier), "", {1001: ["Семья", "#fc4c67"]}, name, "")
              for identifier, name, _, _, _, _ in players),
        ])
        now = int(time.time())
        events = []
        for title, kind in (("БАНК", "regular"), ("Капт", "capt"), ("Ящики", "regular")):
            event = store.create(guild=guild, channel=20, organizer=21, role=0, title=title, description="",
                                 starts=now+120, place="", kind=title, mandatory=False, emergency=False,
                                 members=[(player[0], player[1]) for player in players], event_type=kind)
            for identifier, name, *_ in players:
                store.signup(event, identifier, name, [1001])
            for identifier in (21, 22):
                store.checkin(event, identifier, now=now+120)
            if kind == "capt":
                store.finish_capt(guild,event,21,"win")
            else:
                store.transition(event,"completed")
            events.append(event)
        ids = []
        for member in range(21, 39):
            answers = {q["id"]: str(700000+member) if q["type"] == "number" else "Ответ тестового кандидата" for q in QUESTIONS}
            answers["nick"] = "Кандидат с длинным ник" if member == 38 else f"Кандидат {member}"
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
            if window.stack.currentWidget().isAncestorOf(window.recruit_tabs):
                window.fit_recruitment_tab()
            app.processEvents()
            tab = window.recruit_tabs.currentWidget()
            if tab.isVisible():
                assert tab.height() >= tab.layout().minimumSize().height(), name
            page = window.stack.currentWidget().findChild(QScrollArea)
            assert page.horizontalScrollBar().maximum() == 0, name
            assert window.grab().save(str(folder / f"{name}.png")), name

        shot("01-applications")
        window.recruit_tabs.setCurrentIndex(1)
        shot("02-recruiters")
        window.recruit_tabs.setCurrentIndex(2)
        shot("03-statistics")

        def modal(name, action, bottom=False, finance=False):
            result = []
            def save():
                dialog = app.activeModalWidget()
                if dialog is not None:
                    if finance:
                        inputs = dialog.findChildren(QLineEdit)
                        inputs[0].setText("100000")
                        inputs[1].setText("35")
                        recipients = dialog.findChild(QTableWidget)
                        for index in range(1, recipients.rowCount()):
                            recipients.item(index, 0).setCheckState(Qt.CheckState.Unchecked)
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
        window.go("Состав семьи")
        shot("07-family")
        player = list(store.directory(guild))[0]
        window.show_profile(player)
        shot("15-player-profile")
        modal("16-player-history", lambda: window.profile_history(player))
        window.close_profile()
        window.go("Статистика")
        shot("08-event-statistics")
        modal("17-statistics-detail", window.stats_detail)
        modal("09-event-detail", lambda: window.event_dialog(events[0]))
        modal("18-event-roster", lambda: window.event_dialog(events[0]), bottom=True)
        row = next(row for row in store.finance_events(guild)[0] if row["id"] == events[0])
        modal("10-finance", lambda: window.bonus_dialog(row), finance=True)
        window.go("История")
        shot("11-history")
        window.go("Коллеры")
        shot("12-callers")
        player = dict(store.directory(guild, callers=True)[0])
        history = []
        for event in store.analytics(guild):
            possible, attended, marks = store.event_scope(event["id"])
            history.append(dict(event) | dict(eligible=possible or 0, present=attended or 0,
                                              scope_known=possible is not None, marks=marks))
        modal("13-caller-profile", lambda: window.caller_dialog(player, history))
        window.go("Подключения")
        shot("14-server-connection")
        window.hide()
        print(f"PASS: {app.platformName()}, DPR {window.devicePixelRatio():.2f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--width", type=int, default=1440)
    parser.add_argument("--height", type=int, default=900)
    args = parser.parse_args()
    capture(args.folder, args.width, args.height)
