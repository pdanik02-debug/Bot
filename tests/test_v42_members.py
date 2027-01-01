import asyncio
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock

from PySide6.QtCore import QDate, QTimer
from PySide6.QtWidgets import (QApplication, QCalendarWidget, QLineEdit, QPushButton,
                               QTableWidget, QTextEdit, QTabBar)

from majestic.desktop_actions import DesktopActions
from majestic.store import Store
from majestic.ui import GarpiWindow


class Members(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = Store(self.root/"family.sqlite")
        self.db.update_settings(11, family_roles=[30],zone="UTC")
        self.db.update_directory(11,[(85,"Игорь","Тест","",False,True)])
        self.service = DesktopActions()
        self.service.resolve_guild = lambda gid: SimpleNamespace(id=gid)
        self.actor = SimpleNamespace(id=85,bot=False,pending=False,roles=[SimpleNamespace(id=30)])
        self.service.operator = AsyncMock(return_value=(self.actor,3))
        async def local(method,*args,**kwargs):
            return getattr(self.db,method)(*args,**kwargs)
        self.service.bot = SimpleNamespace(call=local,loop=True)
        self.service.loop = True

    def window(self):
        w = GarpiWindow(self.db,self.root,smoke=True)
        w.selected = 11
        w.timer.stop()
        w.worker = self.service
        def network(make, done, error, **kw):
            try:
                done(asyncio.run(make(self.service)))
            except ValueError as exc:
                error(str(exc))
        w.network = network
        w.resize(1280,820)
        w.show()
        self.addCleanup(w.deleteLater)
        self.addCleanup(w.hide)
        return w

    def test_preserve_old_note_and_reject_outdated_edit(self):
        self.db.notes(11,85,"До обновления")
        old = dict(version=0,text="До обновления")
        snapshot = self.db.member_note(11,85,90,text="Закрытый текст",expected=old)
        self.assertEqual(snapshot["history"][-1]["actor"], None)
        self.assertEqual(snapshot["history"][0]["actor"],90)
        with self.assertRaises(ValueError):
            self.db.member_note(11,85,91,text="Проигравшая запись",expected=old)
        with self.assertRaises(ValueError):
            self.db.member_note(12,85,90)
        self.assertEqual(Store(self.db.path).notes(11,85),"Закрытый текст")
        self.assertNotIn("Закрытый текст",str([dict(r) for r in self.db.audit_details(11)]))
        self.db.notes(11,85,"Из старой версии")
        with self.assertRaises(ValueError):
            self.db.member_note(11,85,90,text="new",expected={"text":snapshot["text"],"version":snapshot["version"]})

    def test_note_editor_saves_to_sqlite_and_checks_owner_again(self):
        w = self.window()
        w.open_rc12_route("Состав семьи","Все участники")
        seen=[]
        def enter():
            dialog = QApplication.activeModalWidget()
            try:
                editor = next(e for e in dialog.findChildren(QTextEdit) if not e.isReadOnly())
                editor.setPlainText("Уточнить расписание")
                next(b for b in dialog.findChildren(QPushButton) if b.text()=="Сохранить заметку").click()
                seen.append(editor.isEnabled())
            finally:
                dialog.accept()
        QTimer.singleShot(60, enter)
        w.edit_member_note(w.family_table_rows[0])
        self.assertEqual(seen,[True])
        self.assertEqual(self.service.operator.await_count,2)
        self.assertTrue(all(call.kwargs["administrator"] for call in self.service.operator.await_args_list))
        self.assertEqual(Store(self.db.path).notes(11,85),"Уточнить расписание")
        self.service.operator.side_effect = ValueError("Нет права")
        with self.assertRaisesRegex(ValueError,"Нет права"):
            asyncio.run(self.service.desktop_member_note(11,85))

    def test_personal_leave_uses_actor_and_rechecks_membership(self):
        day = (date.today()+timedelta(days=3)).isoformat()
        row = asyncio.run(self.service.desktop_own_leave(11,day,day,"Переезд"))
        self.assertEqual((row["member"],row["days"],row["state"]), (85,1,"pending"))
        with self.assertRaises(ValueError):
            asyncio.run(self.service.desktop_own_leave(11,day,day,"Повтор"))
        self.actor.roles=[]
        with self.assertRaisesRegex(ValueError,"роль семьи"):
            asyncio.run(self.service.desktop_own_leave(11,day,day,"Нет ролей"))
        self.assertEqual(len(self.db.leave_rows(11)),1)

    def test_leave_calendar_uses_same_dates_and_member_filter(self):
        first = date.today()+timedelta(days=2)
        last = first + timedelta(days=4)
        self.db.leave_submit(11,85,first.isoformat(),last.isoformat(),"Тест")
        w = self.window()
        w.open_rc12_route("Персонал","Отпуска")
        page = w.stack.currentWidget()
        tabs = page.findChild(QTabBar)
        tabs.setCurrentIndex(1)
        calendar=page.findChild(QCalendarWidget)
        self.assertEqual(calendar.locale().name(), "ru_RU")
        header=calendar.headerTextFormat()
        self.assertGreater(header.foreground().color().lightness() - header.background().color().lightness(), 140)
        self.assertEqual(calendar.verticalHeaderFormat(), QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        def rows():
            self.app.processEvents()
            return [t.rowCount() for t in page.findChildren(QTableWidget)
                    if t.isVisible() and t.accessibleName()=="Заявки на отпуск"]
        calendar.setSelectedDate(QDate(last))
        self.assertEqual(rows(),[1])
        calendar.setSelectedDate(QDate(last).addDays(1))
        self.assertEqual(rows(),[])
        calendar.setSelectedDate(QDate(first))
        self.assertEqual(rows(),[1])
        search = next(e for e in page.findChildren(QLineEdit) if "Поиск по Discord" in e.placeholderText())
        search.setText("86")
        self.assertEqual(rows(),[])

    def test_identity_conflict_does_not_replace_static_id(self):
        self.db.update_directory(11,[(86,"Второй","Тест","",False,True)],replace=False)
        self.db.save_family_identity(11,86,1,"Второй","222")
        expected = {"nickname":"", "static_id":""}
        with self.assertRaisesRegex(ValueError, "другим участником"):
            self.db.save_family_identity(11,85,1,"Первый","222",expected=expected)
        self.db.save_family_identity(11,85,1,"Первый","111",expected=expected)
        with self.assertRaisesRegex(ValueError,"изменено"):
            self.db.save_family_identity(11,85,2,"Первый","333",expected=expected)
        self.assertEqual(Store(self.db.path).directory(11,member=85)[0]["static_id"], "111")

    def test_private_owner_inbox_preserves_answer_and_rejects_replay(self):
        from PySide6.QtWidgets import QPlainTextEdit
        from majestic.request_ui import review_requests
        number=self.db.request_create(11,"discipline",86,777,"private question")
        self.assertEqual(number,self.db.request_create(11,"discipline",86,778,"private question"))
        w=self.window()
        w.confirm_dialog=lambda *a:True
        seen=[]
        def enter():
            dialog=QApplication.activeModalWidget()
            try:
                btn={b.text():b for b in dialog.findChildren(QPushButton)}
                btn["Взять в работу"].click()
                edit=dialog.findChild(QPlainTextEdit)
                edit.setPlainText("private reply")
                btn["Ответить и закрыть"].click()
                seen.append(edit.isEnabled())
            finally:
                dialog.accept()
        QTimer.singleShot(80,enter)
        review_requests(w,"discipline")
        self.assertEqual(seen,[False])
        row=Store(self.db.path).request_list(11,"discipline",86)[0]
        self.assertEqual((row["state"],row["response"],row["revision"]),("closed","private reply",3))
        self.assertTrue(all(call.kwargs["administrator"] for call in self.service.operator.await_args_list))
        for topic,rev in (("finance",2),("discipline",2),("discipline",3)):
            with self.assertRaises(ValueError):
                self.db.request_review(11,topic,85,number,rev,"new")
        self.service.operator.side_effect=ValueError("Нет права")
        with self.assertRaisesRegex(ValueError,"Нет права"):
            asyncio.run(self.service.desktop_inbox(11,"discipline"))
        with self.db.db() as conn:
            self.assertFalse(conn.execute("SELECT 1 FROM action_log WHERE action LIKE '%private%'").fetchall())
