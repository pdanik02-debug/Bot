"""Capture RC12's native Qt routes using a temporary SQLite database."""
import argparse
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QCoreApplication,QEvent,QTimer,Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QDialog,QPushButton,QScrollArea,QTableWidget
from majestic.app import configure_fonts
from majestic.family_features import QUESTIONS
from majestic.rc12_navigation import SECTIONS
from majestic.question_builder import QuestionBuilder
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
    store.save_service_options(11,"recruitment",{"public":72,"questions":QUESTIONS,"recruiter_roles":[30]},1)
    for member in (82,83):
        answers={row["id"]:str(member) if row["type"]=="number" else f"Кандидат {member}" for row in QUESTIONS}
        store.recruitment_draft(11,member,QUESTIONS,answers)
        number=store.recruitment_submit(11,member)
        if member==82:
            store.recruitment_action(11,number,1,"interview")
            store.recruitment_action(11,number,1,"rejected","Приёмочный сценарий")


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
            "assignable_roles":[30,*range(101,110)],"member_joined":{}}])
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
        player=dict(store.directory(11)[0])
        window.open_rc12_route("Управление данными","Статистика")
        dialogs=[]
        def capture_dialog(name,invoke):
            def snapshot():
                dialog=QApplication.activeModalWidget()
                if not isinstance(dialog,QDialog):
                    dialogs.append(f"{name}: NOT RUN (диалог не открыт)")
                    return
                screen=dialog.screen().availableGeometry()
                size=dialog.frameGeometry().size()
                visible=[button for button in dialog.findChildren(QPushButton) if not button.visibleRegion().isEmpty()]
                actions=[button.text() for button in visible]
                inside=all(dialog.rect().contains(button.mapTo(dialog,button.rect().bottomRight()))
                           for button in visible)
                if not dialog.grab().save(str(folder/f"D{len(dialogs)+1:02d}-{name}.png")):
                    raise RuntimeError(name)
                if name=="карточка сбора":
                    # A partially visible row at the fold is distinct from an unreachable action.
                    area=dialog.findChild(QScrollArea,"dialog-scroll")
                    table=dialog.findChild(QTableWidget)
                    reached=0
                    for row in range(table.rowCount()):
                        button=table.cellWidget(row,table.columnCount()-1)
                        table.scrollToItem(table.item(row,1),table.ScrollHint.PositionAtCenter)
                        app.processEvents()
                        area.ensureWidgetVisible(button,0,0)
                        app.processEvents()
                        if button.visibleRegion().contains(button.rect().center()):
                            reached+=1
                    print(f"::notice::Доступность действий после прокрутки {reached}/{table.rowCount()}",flush=True)
                    if not reached or reached!=table.rowCount():
                        dialog.reject()
                        return
                QTest.keyClick(dialog,Qt.Key.Key_Escape)
                escaped=not dialog.isVisible()
                dialogs.append(f"{name}: {dialog.windowTitle()} · {size.width()}×{size.height()} "
                               f"в {screen.width()}×{screen.height()} · действия {actions} · "
                               f"fit={size.width()<=screen.width() and size.height()<=screen.height() and inside} · Esc={escaped}")
                if not escaped:
                    dialog.reject()
            QTimer.singleShot(55,snapshot)
            invoke()
            if len(dialogs)==0 or not dialogs[-1].startswith(name+":"):
                app.processEvents()
                raise RuntimeError(f"Не зафиксирован диалог: {name}")
        capture_dialog("шаблон",window.template_dialog)
        capture_dialog("личное дело",lambda:window.family_identity_dialog(player))
        capture_dialog("роли участника",lambda:window.family_role_dialog(player))
        capture_dialog("история изменений",lambda:window.family_log_dialog(player))
        capture_dialog("история участия",lambda:window.profile_history(player))
        events=store.event_cards(11)
        capture_dialog("карточка сбора",lambda:window.event_dialog(events[0]["id"]))
        capture_dialog("дневные выплаты",window.capt_day_dialog)
        capture_dialog("история выплат",lambda:window.payout_history_dialog(11,rows=[]))
        capture_dialog("владелец системы",window.system_owner_dialog)
        window.open_rc12_route("Роли и права","Ранги")
        capture_dialog("ранг",lambda:window.rc12_catalog_edit("Ранги",True))
        window.open_rc12_route("Правила семьи","Повышения")
        capture_dialog("критерий",lambda:window.rc12_catalog_edit("Требования",True))
        window.open_rc12_route("Рекрутинг","Анкета и панель")
        app.processEvents()
        builder=window.stack.currentWidget().findChild(QuestionBuilder)
        if builder:
            capture_dialog("вопрос",builder.add_question.click)
        else:
            dialogs.append("вопрос: NOT RUN (кнопка не найдена)")
        capture_dialog("карточка заявки",lambda:window.recruit_application(11,2))
        report=store.recruitment_report(11,0,2**62)
        capture_dialog("личное дело рекрутера",lambda:window.recruiter_profile(11,report["people"][0],0,2**62))
        capture_dialog("выбор категории очистки",lambda:window.statistics_player(11,store.directory(11)))
        capture_dialog("архив тестовых записей",lambda:window.draw_test_archive(11,events,[]))
        # Keep the real Qt calendar and SQLite filtering, with only the Discord transport isolated.
        from datetime import timedelta
        from PySide6.QtCore import QDate
        from PySide6.QtWidgets import QCalendarWidget, QTabBar
        from unittest.mock import patch
        first = window.local_date(int(time.time())).date() + timedelta(days=2)
        store.leave_submit(11,1,first.isoformat(),(first+timedelta(days=3)).isoformat(),"Тестовая заявка")
        def leave_snapshot(capability, task, done, *args, **kwargs):
            if capability != "rc13-leave":
                raise RuntimeError("Unexpected service during calendar capture")
            done((store.leave_policy(11),store.leave_rows(11)))
        with patch.object(window,"rc12_request",leave_snapshot):
            window.open_rc12_route("Персонал","Отпуска")
            page=window.stack.currentWidget()
            page.findChild(QTabBar).setCurrentIndex(1)
            calendar=page.findChild(QCalendarWidget)
            calendar.setSelectedDate(QDate(first))
            app.processEvents()
            if calendar.locale().name()!="ru_RU" or not any(
                    table.accessibleName()=="Заявки на отпуск" and table.rowCount()==1 and table.isVisible()
                    for table in page.findChildren(QTableWidget)):
                raise RuntimeError("Leave calendar did not show the selected request")
            grab("Отпуска","Календарь")
        window.open_rc12_route("Discord","Конструктор",panel="Мероприятия")
        grab("Discord","Черновик мероприятий")
        window.hide()
        (folder/"capture-results.txt").write_text("\n".join([*files,*dialogs])+"\n",encoding="utf-8")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    parser.add_argument("--width",type=int,default=1420)
    parser.add_argument("--height",type=int,default=900)
    arguments=parser.parse_args()
    capture(arguments.output,arguments.width,arguments.height)
