"""Capture the desktop using an isolated SQLite database with synthetic fixtures."""
import argparse
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QCoreApplication, QEvent, QTimer, Qt
from PySide6.QtWidgets import QApplication, QScrollArea, QWidget

from majestic.app import configure_fonts
from majestic.store import Store
from majestic.ui import GarpiWindow, STYLE

PAGES = (
    ("01-dashboard", "Главная"), ("02-calendar", "Календарь"), ("03-members", "Состав семьи"),
    ("05-callers", "Коллеры"), ("07-permissions", "Каналы и права"),
    ("08-design", "Оформление"), ("09-logs", "Журнал действий"), ("12-history", "История"),
    ("13-events", "Сборы"), ("14-statistics", "Статистика"), ("15-settings", "Настройки"),
    ("16-connections", "Подключения"), ("21-finance", "Финансы"),
    ("22-settings-center", "Центр настроек"), ("24-data", "Управление данными"), ("23-diagnostics", "Диагностика"), ("17-recruitment", "Рекрутинг"),
)


def capture(folder,width=1280,height=820,*,rc6=False,rc8=False):
    app = QApplication([])
    configure_fonts(app)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as local:
        directory = Path(local)
        store = Store(directory / "garpi.sqlite3")
        store.update_settings(11, family_roles=[101,102])
        log_inventory=[]
        if rc8:
            store.save_discord_routes(11,1,{},{"membership_log":221,"recruitment_log":222})
            log_inventory=[(221,"логи-входа",True,[]),(222,"логи-рекрутинга",True,[])]
        store.update_directory(11, [(member, f"Игрок {member}", "Участник", "", member <= 2)
                                    for member in range(1,13)])
        for title, kind, limit, count, offset in (("БАНК · тест", "regular", 20, 12, 3600),
                                                  ("КАПТ · тест", "capt", 10, 8, 5400)):
            event = store.create(guild=11, channel=220, organizer=1, role=0, title=title, description="",
                                 starts=int(time.time()) + offset, place="", kind=title, mandatory=False,
                                 emergency=False, members=[], event_type=kind, registration={"capacity": limit})
            for member in range(1, count+1):
                store.signup(event, member, f"Игрок {member}", [101])
        window = GarpiWindow(store, directory, smoke=True)
        window.timer.stop()
        if app.platformName() == "windows":
            window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        window.show()
        window.resize(width,height)
        window.receive_inventory([{"id": 11, "name": "Тестовый сервер", "available": True,
                                   "channels": log_inventory, "voice": [], "roles": []}])
        for name, page in PAGES:
            window.go(page)
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()
            for scroll in window.findChildren(QScrollArea):
                if scroll.isVisible():
                    if scroll.horizontalScrollBar().maximum():
                        dimensions=[(widget.objectName(),type(widget).__name__,widget.minimumSizeHint().width())
                                    for widget in scroll.widget().findChildren(QWidget) if widget.isVisible()]
                        raise RuntimeError((page,scroll.viewport().width(),scroll.widget().width(),
                                            sorted(dimensions,key=lambda item:item[2],reverse=True)[:8]))
            image = window.grab()
            if image.isNull() or not image.save(str(folder / f"{name}.png")):
                raise RuntimeError(f"Не удалось снять {page}")
        roles = [(100+i, f"{i} | Роль тестового сервера") for i in range(1, 16)]
        store.update_settings(11, family_roles=[101,102], finance={"channel": 220, "roles": [101], "exclude_roles": [103]})
        window._channel_guild = None
        window.receive_inventory([{"id": 11, "name": "Тестовый сервер", "available": True,
                                   "channels": [(220, "выплаты", True, []),*log_inventory], "voice": [], "roles": roles,
                                   "channel_groups": {220: "Финансы"}, "role_colors": {101: "#ff5365", 102: "#72dba0"}}])
        window.go("Каналы и права")

        def modal(fn, filename):
            output = []
            def take():
                dialog = app.activeModalWidget()
                if dialog is None:
                    output.append(False)
                    return
                output.append(dialog.grab().save(str(folder / filename)))
                dialog.reject()
            QTimer.singleShot(50, take)
            fn()
            if output != [True]:
                raise RuntimeError(f"Не удалось снять {filename}")

        modal(window.role_pickers["family"].edit, "18-role-selector.png")
        modal(lambda: window.service_settings("finance"), "19-finance-settings.png")
        modal(lambda: window.service_settings("recruitment"), "20-question-builder.png")
        if rc8:
            from majestic.family_features import QUESTIONS
            answers={q["id"]:"123456" if q["type"]=="number" else "Кандидат TEST" for q in QUESTIONS}
            store.recruitment_draft(11,50,QUESTIONS,answers)
            application=store.recruitment_submit(11,50)
            window.go("Рекрутинг")
            app.processEvents()
            if not window.grab().save(str(folder/"25-recruitment-with-application.png")):
                raise RuntimeError("Не удалось снять рекрутинг с заявкой")
            modal(lambda:window.recruit_application(11,application),"26-candidate.png")
            modal(lambda:window.event_form({"event_type":"regular"}),"27-create-regular.png")
            modal(lambda:window.event_form({"event_type":"capt","capt_rates":(25000,6000)}),"28-create-capt.png")
            modal(lambda:window.event_preview(11,{"event_type":"capt","title":"КАПТ · тест","guild":11,
                "description":"Тестовая карточка","starts":int(time.time())+600,"place":"","role":101,
                "voice":0,"capacity":20,"roles":[101]},None),"29-discord-preview.png")
            modal(window.backup_settings,"30-backup.png")
        if rc6:
            import asyncio
            from types import SimpleNamespace
            from PySide6.QtWidgets import QLabel, QLineEdit, QPushButton
            store.update_settings(11,channels={"dashboard":220,"audit":220})
            window._channel_guild = None
            window.go("Центр настроек")
            window.go("Каналы и права")
            app.processEvents()
            if not window.grab().save(str(folder/"M02-каналы.png")):
                raise RuntimeError("Не удалось снять настройки каналов RC6")
            plan=store.statistics_reset_plan(11,"all")
            modal(lambda:window.full_reset_dialog(11,plan),"M03-сброс-до-проверки.png")
            async def fake_server(guild, action, **options):
                return store.prepare_full_reset(guild,1,options["receipt"],options["digest"])
            original_network=window.network
            window.network=lambda request,done,*args,**kwargs:done(asyncio.run(request(
                SimpleNamespace(statistics_reset=fake_server))))
            def verified():
                dialog=app.activeModalWidget()
                buttons={button.text():button for button in dialog.findChildren(QPushButton)}
                apply=buttons["Сбросить статистику"]
                assert not apply.isEnabled()
                buttons["Проверить резервную копию"].click()
                assert not apply.isEnabled()
                dialog.findChild(QLineEdit).setText("СБРОС")
                assert apply.isEnabled()
            def capture_verified():
                QTimer.singleShot(20,verified)
                window.full_reset_dialog(11,plan)
            modal(capture_verified,"M03-полный-сброс.png")
            window.network=original_network
            window.go("Рекрутинг")
            app.processEvents()
            if not any(widget.isVisible() and widget.text()=="Нет заявок" for widget in window.findChildren(QLabel)):
                raise RuntimeError("Отсутствует пустое состояние заявок RC6")
            if not window.grab().save(str(folder/"M04-рекрутинг.png")):
                raise RuntimeError("Не удалось снять пустое состояние рекрутинга RC6")
        window.hide()


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("folder",type=Path)
    parser.add_argument("--width",type=int,default=1280)
    parser.add_argument("--height",type=int,default=820)
    parser.add_argument("--rc6",action="store_true")
    parser.add_argument("--rc8",action="store_true")
    args=parser.parse_args()
    capture(args.folder,args.width,args.height,rc6=args.rc6,rc8=args.rc8)
