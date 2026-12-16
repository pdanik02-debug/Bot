"""Capture RC.6 Windows views with an isolated financial fixture."""
import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QApplication, QScrollArea, QPushButton

from majestic.app import configure_fonts
from majestic.store import Store
from majestic.ui import GarpiWindow, STYLE


def capture(destination,width,height):
    app = QApplication([])
    configure_fonts(app)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    destination.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory() as folder:
        path = Path(folder)
        store = Store(path/"test.sqlite")
        guild = 100
        store.remember_guild(guild,"Семья · TEST")
        store.update_settings(guild,family_roles=[91],capt_review_roles=[92])
        store.update_directory(guild,[(1,"Алекс","Лидер","",True,True),(2,"Север","Участник","",False,True)],
            profiles=[(1,"Алекс","423305","",{91:["Семья",""],92:["Лидер",""]},"Алекс | 423305",""),
                      (2,"Север","604057","",{91:["Семья",""]},"Север | 604057","")])
        start = int(time.time())+60
        def event(title,outcome=None):
            item = store.create(guild=guild,channel=20,organizer=1,role=0,title=title,description="",
                               starts=start,place="",kind="Капт",mandatory=False,emergency=False,
                               members=[(1,"Алекс"),(2,"Север")],event_type="capt")
            for player in (1,2):
                store.signup(item,player,str(player),[91])
                store.checkin(item,player,now=start)
            if outcome:
                results={1:(3,900),2:(0,1500)}
                draft=store.capt_finish_preview(guild,item,outcome,results)
                store.complete_capt_results(guild,item,1,outcome,results,digest=draft["digest"])
            return item
        win = event("Вечерний капт","win")
        loss = event("Дневной капт","loss")
        active = event("Капт №3")
        window = GarpiWindow(store,path,smoke=True)
        window.timer.stop()
        window.resize(width,height)
        window.receive_inventory([dict(id=guild,name="Семья · TEST",available=True,channels=[],voice=[],
                                       roles=[(91,"Семья"),(92,"Лидер")],owner_access=True)])
        if app.platformName()=="windows":
            window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        window.show()

        def screenshot(widget,filename):
            app.processEvents()
            for area in widget.findChildren(QScrollArea):
                if area.isVisible():
                    assert area.horizontalScrollBar().maximum()==0,filename
            assert widget.grab().save(str(destination/f"{filename}.png")),filename

        def modal(filename, callback, setup=None):
            captured = []
            def save():
                dialog = app.activeModalWidget()
                if dialog:
                    if setup:
                        setup(dialog)
                    screenshot(dialog,filename)
                    captured.append(True)
                    dialog.reject()
            QTimer.singleShot(140,save)
            callback()
            assert captured,filename
        window.go("Финансы")
        modal("01-daily-payments",window.capt_day_dialog)
        modal("02-finish",lambda:window.capt_finish_dialog(guild,active))
        modal("09-enter-results",lambda:window.capt_finish_results(guild,active,store.capt_finish_preview(guild,active,"win"),lambda:None))
        modal("03-review",lambda:window.capt_review_dialog(guild,win))
        window.go("Статистика")
        window.stats_event_type.setCurrentIndex(1)
        screenshot(window,"04-capt-statistics")
        window.go("Настройки")
        modal("05-capt-settings",window.capt_settings)
        window.go("Подключения")
        screenshot(window,"06-vps")
        day = window.local_date(time.time()).date().isoformat()
        modal("07-statement-preview",lambda:window.capt_preview_dialog(store.capt_preview(guild,day,[win,loss]),None))
        def select_people(dialog):
            next(b for b in dialog.findChildren(QPushButton) if b.text()=="Выбрать всех").click()
        modal("08-calculator",window.payout_calculator,select_people)
        regular=store.create(guild=guild,channel=20,organizer=1,role=0,title="Ограбление банка",
                             description="",starts=start,place="",kind="Сбор",mandatory=False,emergency=False,
                             members=[],registration={"capacity":20,"extras":{"rc4_finish_minutes":5}})
        store.signup(regular,1,"Алекс",[91])
        store.signup(regular,2,"Север",[91])
        store.transition(regular,"completed")
        modal("10-event-payout",lambda:window.mp_settlement(guild,regular))
        store.settlement_export(guild,1,regular,"a"*32,[1,2],mode="premium",profit=1000000,percent=35)
        modal("11-finance-history",window.finance_history_dialog)
        window.close()
        print(f"PASS: {app.platformName()} DPR={window.devicePixelRatioF():.2f}")


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    parser.add_argument("--width",type=int,default=1440)
    parser.add_argument("--height",type=int,default=900)
    options = parser.parse_args()
    capture(options.output,options.width,options.height)
