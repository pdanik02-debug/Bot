"""Exercise the Rev2 workspace against isolated SQLite data and a native Qt event loop."""
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QDialog, QLabel, QLineEdit, QPushButton, QTableWidget, QTextEdit

from majestic.family_features import QUESTIONS
from majestic.question_builder import QuestionBuilder
from majestic.rc12_navigation import SECTIONS
from majestic.store import Store
from majestic.navigation import DESTINATIONS, PARENT
from majestic.ui import GarpiWindow, PAGES
from majestic.widgets import MultiChoice, PageDateTimeEdit


class RC12WorkspaceAcceptance(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.db = Store(self.root / "test.sqlite3")
        for guild in (11, 22):
            self.db.update_settings(guild, family_roles=[30], channels={"public": 61})
            self.db.save_people_config(guild, 1, "promotion", {"ranks": {str(n): 100 + n for n in range(1, 10)}}, 0)
        self.db.update_directory(11,[(85,"Участник","Семья","",False,True)],
            profiles=[(85,"Участник","14851","",{30:["CRAMER",""]},"Участник","")])
        self.window = GarpiWindow(self.db, self.root, smoke=True)
        self.window.timer.stop()
        self.window.receive_inventory([
            {"id": guild, "name": f"TEST {guild}", "owner_access": True, "available": True,
             "channels": [(61, "мероприятия", True, [])], "voice": [(64, "Переговорная")],
             "roles": [(30, "CRAMER"), *((i, f"Ранг {i}") for i in range(101, 112))]}
            for guild in (11, 22)
        ])
        self.window.resize(1280, 720)
        self.window.show()
        self.app.processEvents()
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.hide)

    def route(self, group, tab):
        self.window.open_rc12_route(group, tab)
        self.app.processEvents()
        return self.window.stack.currentWidget()

    def click(self, parent, text):
        self.app.processEvents()
        button = next(widget for widget in parent.findChildren(QPushButton)
                      if widget.text() == text and widget.isVisible())
        button.click()
        self.app.processEvents()

    def in_dialog(self, title, action, open_dialog):
        calls = []
        errors = []

        def respond():
            dialog = QApplication.activeModalWidget()
            calls.append(dialog.windowTitle() if dialog else None)
            try:
                self.assertIsInstance(dialog, QDialog)
                self.assertEqual(dialog.windowTitle(), title)
                action(dialog)
            except Exception as error:
                errors.append(error)
                if dialog is not None:
                    dialog.reject()

        QTimer.singleShot(10, respond)
        open_dialog()
        self.assertEqual(calls, [title])
        if errors:
            raise errors[0]

    def test_a01_routes_and_inline_calculator_rates_history_and_permissions(self):
        window = self.window
        self.assertEqual([len(SECTIONS[section]) for section in SECTIONS], [1, 6, 3, 4, 6, 5, 4, 3, 8, 5, 4, 2, 5, 5, 4])
        for group, tabs in SECTIONS.items():
            for tab, target in tabs.items():
                self.route(group, tab)
                self.assertEqual(PAGES[window.stack.currentIndex()], target)
                self.assertEqual(window.rc12_nav_items[PARENT[group,tab]], window.nav.currentItem())
                self.assertIsNone(QApplication.activeModalWidget())
        for section, tab, expected in (
            ("Финансы", "Калькулятор", "Параметры выплаты"),
            ("Финансы", "Ставки каптов", "Глобальные ставки"),
            ("Роли и права", "Доступ к финансам", "Исключаемые участники"),
            ("Discord", "Family Hub", "Проверка от лица участника"),
            ("Рекрутинг", "Анкета и панель", "Вопросы анкеты"),
        ):
            page = self.route(section, tab)
            captions = [widget.text() for widget in page.findChildren(QLabel) if widget.isVisible()]
            self.assertTrue(any(expected in title for title in captions), (section, tab, expected, captions))
            self.assertIsNone(QApplication.activeModalWidget())

    def test_a07_tab_backtab_escape_and_combo_keyboard(self):
        page = self.route("Публикации", "Создать сообщение")
        kind = self.window.rc12_compose["kind"]
        kind.setFocus()
        QTest.keyClick(kind, Qt.Key.Key_Tab)
        self.assertNotEqual(self.app.focusWidget(), kind)
        QTest.keyClick(self.app.focusWidget(), Qt.Key.Key_Backtab)
        self.assertEqual(self.app.focusWidget(), kind)
        QTest.keyClick(kind, Qt.Key.Key_Down)
        self.assertEqual(kind.currentData(), "embed")
        self.assertTrue(page.isVisible())
        self.in_dialog("Запустить проверку", lambda dialog: QTest.keyClick(dialog, Qt.Key.Key_Escape),
                       lambda: self.assertFalse(self.window.confirm_dialog("Запустить проверку", "Проверить отмену?")))

    def test_a05_navigation_geometry_and_active_icon_after_restart(self):
        self.window.toggle_rc12_sidebar()
        self.window.resize(780,520)
        self.assertTrue(self.window.rc12_collapsed)
        self.assertFalse(self.window.nav.currentItem().icon().isNull())
        self.assertTrue(self.window.server.isVisible())
        self.window.close()
        self.window.preferences.sync()
        reopened=GarpiWindow(self.db,self.root,smoke=True)
        reopened.timer.stop()
        self.addCleanup(reopened.deleteLater)
        self.addCleanup(reopened.hide)
        self.assertTrue(reopened.rc12_collapsed)
        self.assertEqual((reopened.width(),reopened.height()),(780,520))
        self.assertFalse(reopened.nav.currentItem().icon().isNull())

    def test_a10_e08_automation_draft_stays_then_persists_per_server(self):
        page = self.route("Автоматизация", "Напоминания")
        interval = next(widget for widget in page.findChildren(QLineEdit) if widget.text() == "60, 30, 15, 5, 0")
        interval.setText("45, 0")
        self.in_dialog("Несохранённые изменения", lambda dialog: QTest.keyClick(dialog, Qt.Key.Key_Escape),
                       lambda: self.window.open_rc12_route("Обзор"))
        self.assertEqual(self.window.rc12_tab, "Напоминания")
        self.assertEqual(interval.text(), "45, 0")
        self.click(self.window, "Сохранить настройки")
        self.assertEqual(Store(self.db.path).settings(11)["intervals"], [45, 0])
        self.assertEqual(self.db.settings(22)["intervals"], [60, 30, 15, 5, 0])
        interval.setText("13")
        self.in_dialog("Несохранённые изменения", lambda dialog: self.click(dialog, "Отменить изменения"),
                       lambda: self.window.open_rc12_route("Обзор"))
        self.assertEqual(self.window.rc12_section, "Обзор")
        self.assertEqual(self.db.settings(11)["intervals"], [45, 0])

    def test_b04_b05_selected_day_utc_midnight_and_preview_without_publication(self):
        class Frozen(datetime):
            @classmethod
            def now(cls,tz=None):
                moment=cls(2030,1,2,23,58,tzinfo=timezone.utc)
                return moment.astimezone(tz) if tz is not None else moment.replace(tzinfo=None)

        self.db.update_settings(11,zone="UTC")
        with patch("datetime.datetime",Frozen):
            self.window.event_form({"event_type":"regular","title":"Проверка предпросмотра","roles":[30]},day=date(2030,1,5))
            editor=self.window.stack.currentWidget()
            clock=editor.findChild(PageDateTimeEdit)
            self.assertEqual(clock.date().toPython(),date(2030,1,5))
            for amount in (5,10,15,30):
                self.click(editor,f"+{amount} мин")
                self.assertEqual(clock.date().toPython(),date(2030,1,3))
                self.assertEqual((clock.time().hour(),clock.time().minute()),(0,amount-2))
            self.click(self.window,"Предпросмотр")
        captions=[field.text() for field in editor.findChildren(QLabel) if field.isVisible()]
        self.assertTrue(any("Проверка предпросмотра" in line for line in captions),captions)
        self.assertTrue(any("CRAMER" in line for line in captions),captions)
        self.assertFalse(self.db.event_cards(11))
        self.window.rc12_editor["timer"].stop()
        self.window.rc12_editor=None

    def test_g16_closed_rank_rule_crud_and_persisted_order(self):
        window = self.window
        self.route("Роли и права", "Ранги")

        def request(capability, operation, done, status=None):
            class Worker:
                def rc12_rank_catalog(self, guild):
                    return self_db.rank_catalog(guild)

                def rc12_rank_save(self, guild, snapshot, replacements, revision, *, operation=None, digest=None):
                    if operation is None:
                        return {"catalog": snapshot, "changes": [], "digest": "fixture"}
                    version=self_db.people_config(guild,"promotion")["revision"]
                    self_db.prepare_rank_operation(guild, 1, operation, revision, version, snapshot, [])
                    self_db.finish_rank_operation(guild, operation)
                    return {"status": "saved"}

            done(operation(Worker(), 11))

        def rank_form(dialog):
            dialog.findChild(QLineEdit).setText("Координатор")
            role = dialog.findChild(QComboBox)
            role.setCurrentIndex(role.findData(110))
            self.click(dialog, "Сохранить")

        def condition(caption):
            def edit(dialog):
                dialog.findChildren(QLineEdit)[0].setText(caption)
                self.click(dialog, "Сохранить")
            return edit

        self_db = self.db
        with patch.object(window, "rc12_request", side_effect=request):
            window.rc12_load_catalog("Ранги")
            self.in_dialog("Ранг", rank_form, lambda: window.rc12_catalog_edit("Ранги", True))
            self.route("Правила семьи", "Повышения")
            _, view, _, picker = window.rc12_views["Требования"]
            picker.setCurrentIndex(picker.findText("Координатор"))
            for item in ("Условие A", "Условие B", "Условие C"):
                self.in_dialog("Требование к повышению", condition(item), lambda: window.rc12_catalog_edit("Требования", True))
            view.selectRow(1)
            self.in_dialog("Требование к повышению", condition("Правка B"),
                           lambda: window.rc12_catalog_edit("Требования", False))
            window.rc12_catalog_move("Требования", -1)
            window.rc12_toggle_criterion()
            view.selectRow(2)
            self.in_dialog("Удалить", lambda dialog: self.click(dialog, "Подтвердить"),
                           lambda: window.rc12_catalog_delete("Требования"))
            self.in_dialog("Подтвердить изменения каталога", lambda dialog: self.click(dialog, "Сохранить"),
                           lambda: window.rc12_catalog_save("Требования"))
        stored = Store(self.db.path).rank_catalog(11)
        self.assertEqual(window.rc12_views["Требования"][2].text(),
                         f"Сохранение подтверждено · редакция {stored['revision']}")
        self.assertEqual(window.rc12_catalog_session["source"], stored)
        row = next(item for item in stored["rows"] if item["id"] == 10)
        self.assertFalse(row["application"])
        self.assertEqual(row["role"], 110)
        self.assertEqual([(item["title"], item["enabled"]) for item in row["rules"]], [("Правка B", False), ("Условие A", True)])
        self.assertEqual(self.db.rank_catalog(22)["revision"], 0)

    def test_w13_edits_existing_record_and_discard_preserves_revision(self):
        window = self.window
        page = self.route("Публикации", "История")
        for text in ("Первая карточка", "Вторая карточка"):
            draft = self.db.publication_draft(11, 1, 61, {"kind": "text", "text": text})
            self.db.publication_begin(11, draft["id"], 1, draft["revision"])
            self.db.publication_delivered(11, draft["id"], 200 + draft["id"])
        actions = []

        class Transport:
            def rc12_publication(inner, guild, action, options):
                if action == "history":
                    return self.db.publication_history(guild, 1, query=options["query"], offset=options["offset"])
                actions.append((guild, action, options))
                number = options["id"]
                changed = self.db.publication_mutation(guild, number, 1, options["revision"], options["content"])
                return self.db.publication_mutated(guild, number, changed["revision"])

        with patch.object(window, "rc12_request", side_effect=lambda cap, operation, done, status=None: done(operation(Transport(), 11))):
            window.rc12_publication_history_load()
            listing, _, _ = window.rc12_publications_history_widgets
            self.assertEqual(listing.rowCount(), 2)
            listing.selectRow(0)
            self.click(page, "Редактировать")
            editor = next(widget for widget in page.findChildren(QTextEdit) if widget.isVisible())
            editor.setPlainText("Новый текст")
            self.in_dialog("Несохранённые изменения", lambda dialog: self.click(dialog, "Остаться"), lambda: listing.selectRow(1))
            self.assertEqual(listing.currentRow(), 0)
            self.assertEqual(editor.toPlainText(), "Новый текст")
            self.click(page, "Сохранить правку")
        guild, action, options = actions[0]
        self.assertEqual((guild, action), (11, "edit"))
        saved = Store(self.db.path).publication(11, options["id"])
        self.assertEqual(saved["content"]["text"], "Новый текст")
        self.assertEqual(saved["message"], 200 + options["id"])
        self.assertGreater(saved["revision"], options["revision"])
        self.assertEqual(len(self.db.publication_history(11, 1)), 2)

    def test_d05_d08_calculator_and_financial_scope_survive_restart(self):
        self.db.save_service_options(11,"finance",{"channel":61,"roles":[30],"exclude_users":[800]},1)
        page = self.route("Роли и права", "Доступ к финансам")
        choice = next(item for item in page.findChildren(MultiChoice)
                      if item.title == "Исключаемые участники")
        self.assertEqual(choice.selected, [800])
        with patch("majestic.service_ui.QInputDialog.getText",return_value=("85",True)):
            self.click(page, "Добавить Discord ID вручную")
        self.assertEqual(choice.selected, [800,85])
        transport = type("Transport", (), {"configure_service": lambda _,g,k,o,expected:
                     self.db.save_service_options(g,k,o,1,expected=expected)})()
        with patch.object(self.window,"network",side_effect=lambda task,done,*a,**kw:done(task(transport))):
            self.click(self.window, "Сохранить настройки")
        self.assertEqual(Store(self.db.path).settings(11)["finance"]["exclude_users"], [800,85])
        self.assertNotIn("exclude_users",self.db.settings(22).get("finance",{}))
        page = self.route("Финансы", "Калькулятор")
        recipients = [item for item in page.findChildren(QCheckBox) if item.isVisible()]
        self.assertEqual(len(recipients),1)
        recipients[0].setChecked(True)
        self.click(self.window, "Предпросмотр расчёта")
        shown = [item.text() for item in page.findChildren(QLabel) if item.isVisible()]
        self.assertTrue(any("Фонд 350000" in item and "Каждому 350000" in item for item in shown),shown)
        self.assertFalse(self.db.payout_history(11))

    def test_payout_preview_does_not_read_after_window_is_hidden(self):
        page = self.route("Финансы", "Калькулятор")
        recipient = next(item for item in page.findChildren(QCheckBox) if item.isVisible())
        with patch.object(self.window, "read_for_dialog", wraps=self.window.read_for_dialog) as read:
            recipient.setChecked(True)
            QTest.qWait(420)
            self.assertEqual([call.args[0] for call in read.call_args_list], ["payout_preview"])
            read.reset_mock()
            recipient.setChecked(False)
            recipient.setChecked(True)
            self.window.hide()
            QTest.qWait(420)
            read.assert_not_called()

    def test_c02_inline_question_edit_and_publication_preview_use_saved_channel(self):
        self.db.save_service_options(11,"recruitment",{"public":61,"questions":QUESTIONS},1)
        page = self.route("Рекрутинг","Анкета и панель")
        builder=page.findChild(QuestionBuilder)
        self.assertIsNotNone(builder)
        original=builder.questions[0]

        def edit(dialog):
            dialog.findChildren(QLineEdit)[0].setText("Ник в игре")
            self.click(dialog,"Применить")

        self.in_dialog("Редактировать вопрос",edit,lambda:builder.edit(original))
        transport = type("Transport", (), {"configure_service": lambda _,g,k,o,expected:
                     self.db.save_service_options(g,k,o,1,expected=expected)})()
        with patch.object(self.window,"network",side_effect=lambda task,done,*a,**kw:done(task(transport))):
            self.click(self.window,"Сохранить настройки")
        self.assertEqual(Store(self.db.path).settings(11)["recruitment"]["questions"][0]["label"],"Ник в игре")
        with patch.object(self.window,"confirm_dialog",return_value=False) as preview:
            self.click(self.window,"Опубликовать панель")
        self.assertIn("Канал: мероприятия",preview.call_args.args[1])
        self.assertIsNone(self.db.service_panel(11,"recruitment"))


    def test_channel_footer_saves_only_changed_groups_in_order(self):
        from types import SimpleNamespace

        self.db.save_service_options(11,"finance",{"channel":0,"roles":[30],"exclude_users":[800]},1)
        page=self.route("Discord","Каналы")
        actions=[area for area in self.window.rc12_form_guards if area.settings_action]
        self.assertEqual(len(actions),5)
        recruitment,promotion,_,_,finance=actions
        for area in (recruitment,promotion,finance):
            picker=next(widget for widget in area.findChildren(QComboBox)
                        if widget.isVisible() and widget.findData(61)>=0)
            picker.setCurrentIndex(picker.findData(61))
        self.assertEqual([area.changed() for area in actions],[True,True,False,False,True])
        calls=[]
        db=self.db

        class Transport:
            def configure_service(self,guild,kind,data,expected):
                calls.append((guild,kind))
                db.save_service_options(guild,kind,data,1,expected=expected)

            def personnel_settings(self,guild,kind,data,revision,*,save):
                calls.append((guild,kind))
                return db.save_people_config(guild,1,kind,data,revision)

        self.window.worker=SimpleNamespace(bot=True,loop=True)
        self.addCleanup(setattr,self.window,"worker",None)
        with patch.object(self.window,"network",side_effect=lambda task,done,*a,**kw:done(task(Transport()))):
            self.click(self.window,"Сохранить настройки")
        self.assertEqual(calls,[(11,"recruitment"),(11,"promotion"),(11,"finance")])
        self.assertEqual(self.window.stack.currentWidget(),page)
        self.assertEqual([area.changed() for area in actions],[False]*5)
        self.assertEqual(self.db.settings(11)["finance"],{"channel":61,"roles":[30],"exclude_users":[800]})

    def test_w17_saves_local_window_preferences_without_touching_guild(self):
        page=self.route("Приложение","Интерфейс")
        controls={widget.text():widget for widget in page.findChildren(QCheckBox) if widget.isVisible()}
        controls["Запоминать размер окна"].setChecked(False)
        controls["Свернуть боковое меню"].setChecked(True)
        before=self.db.settings(11)
        self.click(self.window,"Сохранить настройки")
        self.assertFalse(self.window.preferences.value("window/remember",True,type=bool))
        self.assertTrue(self.window.preferences.value("rc12/sidebar_collapsed",False,type=bool))
        self.assertEqual(self.db.settings(11),before)

    def test_v42_automation_conflict_preserves_form_and_database(self):
        page = self.route("Автоматизация", "Напоминания")
        intervals = next(w for w in page.findChildren(QLineEdit) if w.text()=="60, 30, 15, 5, 0")
        intervals.setText("20, 10")
        Store(self.db.path).update_settings(11,intervals=[25],unknown={"legacy":1})
        self.click(self.window,"Сохранить настройки")
        self.assertTrue(any("уже изменились" in w.text() for w in page.findChildren(QLabel)))
        self.assertEqual(intervals.text(),"20, 10")
        self.assertEqual(self.db.settings(11)["intervals"],[25])
        self.assertTrue(any(a.changed() and not a.pending for a in self.window.rc12_form_guards))
        self.assertEqual(self.db.settings(11)["unknown"],{"legacy":1})

    def test_v42_automation_invalid_receipt_and_retry(self):
        page = self.route("Автоматизация", "Напоминания")
        intervals = next(w for w in page.findChildren(QLineEdit) if w.text()=="60, 30, 15, 5, 0")
        intervals.setText("20, 10")
        with patch.object(self.db,"save_automation",return_value=None):
            self.click(self.window,"Сохранить настройки")
        self.assertTrue(any("не подтвердил" in w.text() for w in page.findChildren(QLabel)))
        self.db.update_settings(11,auto_finish_capt=True)
        self.click(self.window,"Сохранить настройки")
        current = Store(self.db.path).settings(11)
        self.assertTrue(current["auto_finish_capt"])
        self.assertEqual(current["intervals"],[20,10])
        self.assertFalse(any(a.changed() or a.pending for a in self.window.rc12_form_guards))
        for bad in ({"capt_rate": 1},{"test":True}):
            with self.assertRaises(ValueError):
                self.db.save_automation(11,bad,bad)

    def test_v42_publish_requires_current_preview(self):
        self.window.event_form({"title":"Проверка","channel":61,"roles":[30]})
        editor = self.window.stack.currentWidget()
        self.addCleanup(self.window.rc12_editor["timer"].stop)
        def status(part):
            texts=[w.text() for w in editor.findChildren(QLabel)]
            self.assertTrue(any(part in t for t in texts),texts)
        with patch.object(self.window,"network") as network:
            self.click(self.window,"Опубликовать сбор")
            status("Перед публикацией")
            self.click(self.window,"Предпросмотр")
            status("Предпросмотр проверен")
            self.click(self.window,"Опубликовать сбор")
            status("Discord отключён")
            next(w for w in editor.findChildren(QLineEdit) if w.text()=="Проверка").setText("Изменён")
            self.click(self.window,"Опубликовать сбор")
            status("Перед публикацией")
            network.assert_not_called()
        self.assertFalse(self.db.event_cards(11))
        self.window.rc12_editor=None

    def test_v42_recruitment_panel_shortcut_keeps_offline_draft(self):
        self.route("Рекрутинг","Заявки")
        self.click(self.window,"Панель Discord")
        self.assertEqual((self.window.rc12_section,self.window.rc12_tab),("Discord","Конструктор"))
        page=self.window.stack.currentWidget()
        self.assertIn("Заявки на вступление",[w.text() for w in page.findChildren(QLineEdit)])
        self.click(page,"Сохранить черновик")
        self.assertFalse(self.db.custom_panels(11))
