"""Capture RC12's native Qt routes using a temporary SQLite database."""
import argparse
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QCoreApplication,QEvent
from PySide6.QtWidgets import QApplication,QScrollArea
from majestic.app import configure_fonts
from majestic.rc12_navigation import SECTIONS
from majestic.store import Store
from majestic.ui import GarpiWindow,STYLE


def fixtures(store):
    store.update_settings(11,zone="Europe/Moscow",family_roles=[30],
                          channels={"public":61,"capt":62,"dashboard":63,"voice":64},access={"lead":[109]})
    people=[(member,f"Игрок {member:02d}","Участник","",member<4,True) for member in range(1,32)]
    store.update_directory(11,people,profiles=[
        (key,name,str(124000+key),"",{30:["CRAMER",""],**({109:["Руководитель",""]} if key<4 else {101:["Новичок",""]})},name,"")
        for key,name,*_ in people])
    for index,(title,kind) in enumerate((("Сбор семьи","regular"),("Капт за район","capt"),("Патруль","regular"))):
        start=int(time.time())+(index+1)*3600
        event=store.create(guild=11,channel=61,organizer=1,role=0,title=title,description="Учебный сценарий",
                           starts=start,place="Офис семьи",kind=title,event_type=kind,mandatory=False,emergency=False,
                           members=[],registration={"capacity":20 if kind=="capt" else 30,"roles":[30],
                                                      "extras":{"rc4_finish_minutes":5}})
        for member in range(1,16 if kind=="capt" else 9):
            store.signup(event,member,f"Игрок {member}",[30])
    store.save_people_config(11,1,"promotion",{"ranks":{str(n):100+n for n in range(1,10)}},0)
    store.save_discord_routes(11,1,{},{"membership_log":71,"recruitment_log":72})


def capture(folder,width,height):
    folder.mkdir(parents=True,exist_ok=True)
    app=QApplication([])
    configure_fonts(app)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp)
        store=Store(root/"fixture.sqlite")
        fixtures(store)
        window=GarpiWindow(store,root,smoke=True)
        window.timer.stop()
        window.resize(width,height)
        window.show()
        window.receive_inventory([{"id":11,"name":"Cramer · тестовая база","owner_access":True,"available":True,
            "channels":[(61,"сборы",True,[]),(62,"капты",True,[]),(63,"family-hub",True,[]),
                        (71,"входы-выходы",True,[]),(72,"рекрутинг",True,[])],
            "voice":[(64,"Переговорная")],"roles":[(30,"CRAMER"),*((100+i,f"Ранг {i}") for i in range(1,10))],
            "member_joined":{}}])
        from majestic.rank_catalog import catalog_of
        import copy
        baseline=catalog_of(store.people_config(11,"promotion"))
        window.rc12_catalog_session=dict(guild=11,source=baseline,data=copy.deepcopy(baseline),replacements={})
        files=[]
        def grab(group,tab):
            QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
            app.processEvents()
            identifier=f"{len(files)+1:02d}-{group}-{tab}".replace("/","-")
            if not window.grab().save(str(folder/f"{identifier}.png")):
                raise RuntimeError(identifier)
            overflow=[scroll.horizontalScrollBar().maximum() for scroll in window.findChildren(QScrollArea)
                      if scroll.isVisible() and scroll.horizontalScrollBarPolicy()!=__import__("PySide6").QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff]
            files.append(f"{identifier}: overflow={max(overflow,default=0)}")
        for group,tabs in SECTIONS.items():
            for tab in tabs:
                window.open_rc12_route(group,tab)
                if (group,tab)==("Состав семьи","Профиль"):
                    window.open_family_member(0)
                grab(group,tab)
        for kind,caption in (("regular","Создать сбор"),("capt","Создать капт")):
            window.event_form({"event_type":kind, "title":"Семейный сбор" if kind=="regular" else "Капт за территорию",
                               "place":"Офис семьи","description":"Сбор состава у входа.",
                               "roles":[30],"voice":64,"capacity":30 if kind=="regular" else 20})
            grab("Мероприятия",caption)
        window.rc12_editor=None
        window.hide()
        (folder/"capture-results.txt").write_text("\n".join(files)+"\n",encoding="utf-8")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    parser.add_argument("--width",type=int,default=1420)
    parser.add_argument("--height",type=int,default=900)
    arguments=parser.parse_args()
    capture(arguments.output,arguments.width,arguments.height)
