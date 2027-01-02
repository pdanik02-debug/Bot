"""Separate Windows UI for maintenance over the Server Manager SSH protocol."""
import logging
from logging.handlers import RotatingFileHandler
from time import perf_counter, time
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from .manager_release import ReleaseFailure, SKIPPED, verify_release

from PySide6.QtCore import QSettings, QStandardPaths, Qt, QTimer
from PySide6.QtWidgets import (QApplication, QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QListWidget, QMainWindow, QMessageBox, QPushButton, QStackedWidget,
    QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget, QHeaderView)

from .app import Job, configure_fonts
from . import journal
from .latency import network_sample
from .manager_protocol import ManagerConnection, ssh_arguments
from .maintenance_ui import Maintenance
from .maintenance import record_event
from .server_api import VERSION
from .ui import STYLE, frame, label
from .widgets import ChoiceBox


class ManagerWindow(QMainWindow):
    def __init__(self, *, auto_connect=True):
        super().__init__()
        self.setWindowTitle("Cramer Server Manager")
        self.resize(1100,720)
        self.settings=QSettings("Cramer","CramerServerManager")
        if geometry:=self.settings.value("window/geometry"):
            self.restoreGeometry(geometry)
        self.job=None
        self.buttons=[]
        self.last_plan=None
        self.verified_copies={}
        self.connection_factory=ManagerConnection
        outer=QWidget()
        self.setCentralWidget(outer)
        shell=QHBoxLayout(outer)
        side=QVBoxLayout()
        shell.addLayout(side)
        side.addWidget(QLabel("CRAMER",objectName="title"))
        side.addWidget(QLabel("Server Manager",objectName="muted"))
        self.nav=QListWidget(objectName="managerNavigation")
        self.nav.setStyleSheet("#managerNavigation::item {padding: 9px 8px;} "
                               "#managerNavigation::item:selected {background: #3e2430; color: #ff7487;}")
        self.nav.setFixedWidth(175)
        names=("Обзор","Обновления","Резервные копии","Откат","Диагностика","Журналы","Обслуживание")
        self.nav.addItems(names)
        side.addWidget(self.nav)
        body=QVBoxLayout()
        shell.addLayout(body,1)
        bar=QHBoxLayout()
        body.addLayout(bar)
        self.target=QLineEdit(self.settings.value("target",""))
        self.target.setPlaceholderText("Пользователь@VPS")
        self.port=QLineEdit(str(self.settings.value("port","22")))
        self.port.setMaximumWidth(75)
        bar.addWidget(self.target,1)
        bar.addWidget(self.port)
        self.overview_button=self.button("Обновить обзор", self.overview, True)
        bar.addWidget(self.overview_button)
        self.profiles=ChoiceBox()
        self.profiles.setAccessibleName("Сохранённые профили SSH")
        self.profiles.activated.connect(self.select_profile)
        body.addWidget(self.profiles)
        self.load_profiles()
        self.stack=QStackedWidget()
        body.addWidget(self.stack,1)
        self.status=QLabel("Введите SSH-адрес и порт. Используется ключ из OpenSSH.",objectName="muted")
        self.status.setWordWrap(True)
        body.addWidget(self.status)
        self.pages={}
        for name in names:
            widget=QWidget()
            column=QVBoxLayout(widget)
            column.addWidget(QLabel("Диагностика и обслуживание сервера" if name=="Обслуживание" else name,objectName="title"))
            self.stack.addWidget(widget)
            self.pages[name]=column
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)
        cards=QGridLayout()
        self.pages["Обзор"].addLayout(cards)
        self.overview_cards={}
        for index,(key,title) in enumerate((("ssh","SSH"),("service","Служба"),("version","Версия"),
                                            ("backup","Последняя копия"))):
            card,column=frame()
            column.addWidget(label(title,"muted"))
            self.overview_cards[key]=label("—","title")
            column.addWidget(self.overview_cards[key])
            cards.addWidget(card,index//2,index%2)
        self.overview_table=self.table(self.pages["Обзор"],("Показатель","Значение"))

        update=self.pages["Обновления"]
        update.addWidget(QLabel("Тег опубликованного релиза GitHub"))
        self.tag=QLineEdit(self.settings.value("tag",f"v{VERSION}"))
        update.addWidget(self.tag)
        self.update_checks={}
        self.verified_release = self.staged_release = None
        self.check_table=self.table(update,("Проверка","Статус"))
        self.check_table.verticalHeader().setDefaultSectionSize(26)
        self.check_table.setFixedHeight(196)
        (self.release_button, self.stage_button, self.plan_update_button,
         self.confirm_update_button) = self.add_buttons(update,
            ("Проверить релиз",self.check_release),("Проверить в staging",self.stage),
            ("Подготовить план",lambda:self.plan("activate")),
            ("Подтвердить обновление",lambda:self.confirm_plan("activate")))
        self.paint_checks()
        self.release_notes=QTextEdit(readOnly=True)
        update.addWidget(self.release_notes,1)
        self.update_plan=QTextEdit(readOnly=True)
        update.addWidget(self.update_plan,1)

        backup=self.pages["Резервные копии"]
        backup_row=QHBoxLayout()
        backup_row.addWidget(self.button("Создать копию",self.create_backup,True))
        self.verify_button=self.button("Проверить",self.verify_backup)
        self.download_button=self.button("Скачать в формате age",self.download_backup)
        backup_row.addWidget(self.verify_button)
        backup_row.addWidget(self.download_button)
        backup_row.addWidget(self.button("Обновить",self.backups))
        backup.addLayout(backup_row)
        self.backup_table=self.table(backup,("Архив","Размер","Восстановление"))
        self.backup_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.backup_table.itemSelectionChanged.connect(self.backup_selection_changed)
        self.backup_note=QLabel("Выберите копию для проверки или скачивания.")
        self.backup_note.setWordWrap(True)
        backup.addWidget(self.backup_note)
        self.backup_controls()

        rollback=self.pages["Откат"]
        form=QFormLayout()
        self.previous=QLineEdit(placeholderText="v4.0.0-rc.6")
        self.archive=QLineEdit(placeholderText="Выберите файл на вкладке резервных копий",readOnly=True)
        form.addRow("Проверенная версия",self.previous)
        form.addRow("Резервная копия",self.archive)
        rollback.addLayout(form)
        self.add_buttons(rollback,("План отката",lambda:self.plan("rollback")),
                         ("Подтвердить откат",lambda:self.confirm_plan("rollback")))
        self.plan_text=QTextEdit(readOnly=True)
        rollback.addWidget(self.plan_text,1)

        diagnostics=self.pages["Диагностика"]
        self.add_buttons(diagnostics,("Проверить сеть и службы",self.diagnostics))
        self.diagnosis=self.table(diagnostics,("Метрика","Значение"))

        logs=self.pages["Журналы"]
        filters=QFormLayout()
        self.minutes=QLineEdit("60")
        self.level=QLineEdit("6")
        filters.addRow("Последние минуты",self.minutes)
        filters.addRow("Уровень 0–7 (7 · все)",self.level)
        logs.addLayout(filters)
        self.load_logs, self.retry_logs = self.add_buttons(logs,("Загрузить журнал",self.logs),("Повторить",self.logs))
        self.log_table=self.table(logs,("Время","Уровень","Событие"))
        self.log_table.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.ResizeToContents)
        self.log_table.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.ResizeToContents)
        self.log_empty = QLabel()
        self.log_empty.setTextFormat(Qt.TextFormat.PlainText)
        self.log_empty.setWordWrap(True)
        self.log_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logs.addWidget(self.log_empty,1)
        self.log_details = QTextEdit(readOnly=True)
        self.log_details.setMaximumHeight(145)
        logs.addWidget(self.log_details)
        self.copy_logs = self.button("Копировать подробности ошибки",self.copy_log_error)
        logs.addWidget(self.copy_logs)
        self.reset_log_view()
        self.target.textChanged.connect(self.reset_log_view)
        self.port.textChanged.connect(self.reset_log_view)
        self.maintenance = Maintenance(self,self.pages["Обслуживание"])
        self.target.textEdited.connect(self.invalidate_profile)
        self.port.textEdited.connect(self.invalidate_profile)
        self.tag.textChanged.connect(self.invalidate_release)
        self.previous.textEdited.connect(lambda _:self.invalidate_plan())
        self.auto_connect=auto_connect
        self.nav.currentRowChanged.connect(self.tab_refresh)
        self.timer=QTimer(self,interval=45000)
        self.timer.timeout.connect(self.auto_refresh)
        if auto_connect:
            if self.maintenance.host.text().startswith("root@"):
                self.nav.setCurrentRow(6)
            self.timer.start()
            QTimer.singleShot(0,self.auto_refresh)

    def invalidate_plan(self):
        self.last_plan=None
        if hasattr(self, "confirm_update_button"):
            self.confirm_update_button.setEnabled(False)

    def load_profiles(self):
        self.profiles.clear()
        self.profiles.addItem("Сохранённые профили SSH")
        for entry in self.settings.value("ssh_profiles",[],type=list):
            if isinstance(entry,list) and len(entry)==2:
                host,port=entry
                self.profiles.addItem(f"{host} · порт {port}",(host,port))

    def select_profile(self,index):
        if profile:=self.profiles.itemData(index):
            self.target.setText(profile[0])
            self.port.setText(str(profile[1]))
            self.invalidate_profile()
            self.auto_refresh()

    def invalidate_release(self,*_):
        self.invalidate_plan()
        self.verified_release = self.staged_release = None
        for key in ("GitHub Release","Пакет Ubuntu","SHA-256","Staging"):
            self.update_checks.pop(key,None)
        self.paint_checks()
        self.release_notes.clear()
        self.update_plan.clear()

    def paint_checks(self):
        keys = ("GitHub Release", "Пакет Ubuntu", "SHA-256", "Подключение", "Копия и восстановление", "Staging")
        self.rows(self.check_table,[("VPS по SSH" if key == "Подключение" else key,
                                     self.update_checks.get(key,"Ожидает проверки")) for key in keys])
        self.update_controls()
        for row in range(self.check_table.rowCount()):
            item=self.check_table.item(row,1)
            if item.text()=="PASS":
                from PySide6.QtGui import QColor
                item.setForeground(QColor("#7ee0a4"))

    def invalidate_profile(self,*_):
        self.verified_copies.clear()
        self.update_checks.clear()
        self.verified_release = self.staged_release = None
        self.paint_checks()
        self.invalidate_plan()
        self.backup_table.clearSelection()
        self.backup_table.setRowCount(0)
        self.archive.clear()
        self.release_notes.clear()
        self.update_plan.clear()
        self.plan_text.clear()
        self.overview_table.setRowCount(0)
        for card in self.overview_cards.values():
            card.setText("—")

    def auto_refresh(self):
        if not self.auto_connect or self.job or not self.target.text().strip() or "--smoke-test" in sys.argv:
            return
        if self.nav.currentRow()==6:
            return
        if self.nav.currentRow()==2:
            self.backups()
        elif self.nav.currentRow()==4:
            self.diagnostics()
        elif self.nav.currentRow()==5:
            if not self.log_failed:
                self.logs()
        else:
            self.overview()

    def tab_refresh(self,index):
        for widget in (self.target,self.port,self.overview_button,self.profiles):
            widget.setVisible(index!=6)
        if index==6:
            self.status.setText("Административный профиль · подтверждение требуется для каждого изменения.")
        if index in (0,2,4,5):
            self.auto_refresh()

    def button(self, text, action, primary=False):
        button=QPushButton(text)
        button.clicked.connect(action)
        if primary:
            button.setObjectName("primary")
        self.buttons.append(button)
        return button

    def add_buttons(self,column,*operations):
        row=QGridLayout()
        buttons = []
        for index,(name, action) in enumerate(operations):
            button = self.button(name, action)
            buttons.append(button)
            row.addWidget(button,index//2,index%2)
        column.addLayout(row)
        return buttons

    @staticmethod
    def table(column, headings):
        widget=QTableWidget(0,len(headings))
        widget.setHorizontalHeaderLabels(headings)
        widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        widget.verticalHeader().hide()
        widget.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        column.addWidget(widget,1)
        return widget

    @staticmethod
    def rows(widget, rows):
        widget.setRowCount(len(rows))
        for i,row in enumerate(rows):
            for j,value in enumerate(row):
                widget.setItem(i,j,QTableWidgetItem(str(value) if value is not None else "Нет данных"))

    @staticmethod
    def size(value):
        return f"{value/1024**2:,.0f} МиБ" if value is not None else "Нет данных"

    def destination(self):
        return self.target.text().strip(),int(self.port.text())

    def task(self, name, perform, done, *, local=False, failed=None):
        if self.job:
            return
        if local:
            connection = target = port = None
        else:
            try:
                target,port=self.destination()
                connection=self.connection_factory(target,port)
            except ValueError as error:
                self.status.setText(str(error))
                if failed:
                    failed(str(error))
                return
            self.settings.setValue("target",target)
            self.settings.setValue("port",port)
            self.settings.setValue("ssh_user",target.split("@",1)[0])
            self.settings.setValue("ssh_host",target.split("@",1)[1])
            self.settings.setValue("tag",self.tag.text().strip())
            profile=[target,port]
            previous=self.settings.value("ssh_profiles",[],type=list)
            self.settings.setValue("ssh_profiles",[profile,*[item for item in previous if item!=profile]][:12])
            self.load_profiles()
        self.status.setText(f"{name} · выполняется…")
        for button in self.buttons:
            button.setEnabled(False)
        self.target.setEnabled(False)
        self.port.setEnabled(False)
        self.profiles.setEnabled(False)
        self.maintenance.lock(True)
        def execute():
            if name!="Создание копии":
                return perform(connection,target,port)
            try:
                result = perform(connection,target,port)
            except Exception:
                record_event(target,port,"backup",False)
                raise
            record_event(target,port,"backup",True)
            return result
        job=self.job=Job(execute,name)
        self.done_callback=done
        job.result.connect(self.complete, Qt.ConnectionType.QueuedConnection)
        job.error.connect(self.status.setText, Qt.ConnectionType.QueuedConnection)
        if failed:
            job.error.connect(failed, Qt.ConnectionType.QueuedConnection)
        job.finished.connect(self.idle)
        job.finished.connect(job.deleteLater)
        job.start()

    def complete(self,result):
        self.status.setText("Операция выполнена.")
        try:
            self.done_callback(result)
        except (ValueError,OSError,KeyError,TypeError):
            self.status.setText("Сервер вернул данные, которые не удалось отобразить.")

    def idle(self):
        self.job=None
        for button in self.buttons:
            button.setEnabled(True)
        self.update_controls()
        self.target.setEnabled(True)
        self.port.setEnabled(True)
        self.profiles.setEnabled(True)
        self.maintenance.lock(False)
        self.copy_logs.setEnabled(self.log_failed)
        self.minutes.setEnabled(True)
        self.level.setEnabled(True)
        self.backup_controls()

    def closeEvent(self,event):
        if self.job:
            self.status.setText("Дождитесь ответа VPS. Закрытие окна не отменяет команду на сервере.")
            event.ignore()
        else:
            self.settings.setValue("window/geometry",self.saveGeometry())
            event.accept()

    def request(self, operation, message, done, *, failed=None, **kwargs):
        def run(peer,target,port):
            started=perf_counter()
            outcome="PASS"
            try:
                result = peer.request(operation,**kwargs)
                if operation=="logs":
                    return journal.rows(result)
                return result
            except Exception as error:
                outcome=type(error).__name__
                if operation=="stage" and str(error)=="Некорректное значение поля «tag».":
                    outcome="tag_rejected"
                if operation=="logs" and not isinstance(error,journal.JournalError):
                    raise journal.JournalError(f"LOG_CLIENT · {type(error).__name__} при чтении журнала. "
                                               "Проверьте совместимость клиента и помощника.") from None
                raise
            finally:
                if operation=="logs":
                    self.log_context.extend(getattr(peer,"log_details",[]))
                try:
                    record_event(target,port,"tag_rejected" if outcome=="tag_rejected" else operation,outcome=="PASS")
                    logging.getLogger("cramer.manager").info("%s · %s · %.0f мс",
                        operation,outcome,(perf_counter()-started)*1000)
                except Exception as audit_error:
                    # A failed audit sink must never replace the transport result.
                    if operation=="logs":
                        self.log_context.append(f"Локальный аудит недоступен · {type(audit_error).__name__}")
        self.task(message,run,done,failed=failed)


    @classmethod
    def overview_rows(cls, result):
        health=result.get("health",{})
        backups=result.get("last_backup",[])
        ms=lambda x:f"{x:.2f} мс" if x is not None else "Нет данных"
        return [("VPS по SSH","Доступен"),("Активная версия",result["active"]),("systemd · cramer.service",result["systemd"]),
                ("API · полное время на VPS",ms(health.get("api_ms"))),("API · обработка",ms(health.get("server_ms"))),
                ("Discord",health.get("discord")),("Discord Gateway",ms(health.get("gateway_ms"))),
                ("Свободно на диске",cls.size(result.get("disk_free"))),
                ("Последняя копия Server Manager",backups[0]["file"] if backups else "Нет данных"),
                ("Переключение версии","Разрешено на VPS" if result["switch_enabled"] else "Отключено на VPS")]

    def overview(self):
        def show(result):
            self.update_checks["Подключение"]="PASS"
            self.paint_checks()
            self.display_overview(result)
        self.request("overview","Обзор",show)

    def display_overview(self,result):
        backups=result.get("last_backup",[])
        values={"ssh":self.target.text(),"service":result["systemd"],"version":result["active"],
                "backup":backups[0]["file"] if backups else "Нет данных"}
        for key,value in values.items():
            self.overview_cards[key].setText(value)
        self.rows(self.overview_table,self.overview_rows(result))

    def package_ready(self):
        proof = self.verified_release
        return bool(proof and proof.tag == self.tag.text().strip() and not proof.missing
                    and all(self.update_checks.get(key) == "PASS"
                            for key in ("GitHub Release", "Пакет Ubuntu", "SHA-256")))

    def stage_ready(self):
        return (self.package_ready() and self.staged_release is self.verified_release
                and self.update_checks.get("Staging") == "PASS"
                and self.update_checks.get("Подключение") == "PASS")

    def update_controls(self):
        self.stage_button.setEnabled(not self.job and self.package_ready())
        self.plan_update_button.setEnabled(not self.job and self.stage_ready())
        self.confirm_update_button.setEnabled(not self.job and self.activation_ready())

    def activation_ready(self):
        return bool(self.stage_ready() and self.last_plan and self.last_plan[0]["mode"] == "activate"
                    and self.last_plan[0]["tag"] == self.tag.text().strip()
                    and self.last_plan[0].get("valid_until", 0) > time()
                    and self.last_plan[1] == (self.target.text().strip(), self.port.text())
                    and all(self.update_checks.get(key) == "PASS" for key in
                            ("Подключение", "SHA-256", "Staging", "Копия и восстановление")))

    def check_release(self):
        if self.job:
            return
        self.invalidate_release()
        tag = self.tag.text().strip()

        self.update_checks["GitHub Release"] = "Проверка…"
        self.paint_checks()

        def verify(*_):
            try:
                return verify_release(tag)
            except ReleaseFailure as exc:
                return exc

        def failed(message, *, published=False, checksum=SKIPPED):
            if tag != self.tag.text().strip():
                return
            self.update_checks.update({"GitHub Release":"PASS" if published else "FAIL",
                                       "Пакет Ubuntu":"FAIL" if published else SKIPPED,
                                       "SHA-256":checksum, "Staging":"Заблокировано"})
            self.paint_checks()
            self.status.setText("Обновление заблокировано. Подробности в разделе «Обновления».")
            self.release_notes.setPlainText(str(message))
            self.update_plan.setPlainText("Для обновления нужен опубликованный Release с пакетом Ubuntu и "
                                          "подтверждёнными контрольными суммами. Повторите проверку после исправления.")

        def show(result):
            if tag != self.tag.text().strip():
                return
            if isinstance(result, ReleaseFailure):
                failed(result, published=result.published, checksum=result.checksum)
                return
            self.verified_release = result
            metadata = result.metadata
            self.update_checks.update({"GitHub Release":"PASS", "SHA-256":"PASS",
                                       "Пакет Ubuntu":"FAIL" if result.missing else "PASS"})
            if result.missing:
                self.update_checks["Staging"] = "FAIL"
                self.update_plan.setPlainText(
                    "STAGING_SCRIPT_MISSING: отсутствуют " + ", ".join(result.missing))
            self.paint_checks()
            self.status.setText("SHA-256 Ubuntu: PASS." if not result.missing else "SHA-256 Ubuntu: PASS. Staging: FAIL.")
            assets = "\n".join(f"{asset['name']} · {self.size(asset['bytes'])}" for asset in metadata["assets"])
            self.release_notes.setPlainText(f"{tag} · SHA-256 Ubuntu: PASS\n"
                f"{metadata['manifest']} → {metadata['package']}\n"
                f"SHA-256 загрузки: {result.outer}\nSHA-256 tar.gz: {result.inner}\n"
                f"Файлы GitHub:\n{assets}\n\n{metadata['notes']}")

        self.task("Локальная проверка GitHub", verify, show, local=True, failed=failed)

    def stage(self):
        if self.job:
            return
        if not self.package_ready():
            self.status.setText("Сначала проверьте опубликованный пакет GitHub и его SHA-256.")
            return
        self.invalidate_plan()
        proof = self.verified_release
        self.staged_release = None
        self.update_checks.pop("Staging", None)
        self.paint_checks()

        def staged(item):
            if proof is not self.verified_release:
                return
            if not proof.matches_stage(item):
                failed("STAGING_MISMATCH: сервер не подтвердил тег, схему, статус или обе суммы SHA-256 "
                       "проверенного пакета. Обновление заблокировано.")
                return
            self.staged_release = proof
            self.update_checks.update({"Подключение":"PASS","Staging":"PASS"})
            self.paint_checks()
            self.update_plan.setPlainText(f"{proof.tag} · staging PASS\n"
                f"Схема SQLite {item['schema']}\nSHA-256  {item['sha256']}")

        def failed(message):
            if proof is self.verified_release:
                if message == "Некорректное значение поля «tag».":
                    message += " Серверный помощник не поддерживает формат тега. Установка заблокирована."
                self.update_checks["Staging"] = "FAIL"
                self.paint_checks()
                self.status.setText("Staging: FAIL. Обновление заблокировано.")
                self.update_plan.setPlainText(message)

        self.request("stage","Проверки staging",staged,tag=proof.tag,failed=failed)

    def render_backups(self,items,selected=None):
        selected=selected or self.selected_archive()
        self.rows(self.backup_table,[(row["file"],self.size(row["bytes"]),
                   row.get("restore") or self.verified_copies.get(row["file"],"Не проверено")) for row in items])
        self.backup_table.clearSelection()
        for index,row in enumerate(items):
            if row["file"]==selected:
                self.backup_table.selectRow(index)
                break
        self.backup_controls()

    def backups(self):
        self.request("backups","Резервные копии",self.render_backups)

    def create_backup(self):
        def run(peer,*_):
            result=peer.request("backup")
            try:
                items=peer.request("backups")
            except ValueError:
                items=None
            return result,items
        def done(data):
            result,items=data
            self.backup_result(result)
            if items is None:
                self.backup_note.setText("Копия создана и проверена. Обновите список после восстановления связи.")
                return
            self.render_backups(items,result["file"])
        self.task("Создание копии",run,done)

    def backup_selection_changed(self):
        selection=self.selected_archive()
        if selection and selection!=self.archive.text():
            self.archive.setText(selection)
            self.invalidate_plan()
        self.backup_controls()

    def backup_controls(self):
        available=bool(self.selected_archive()) and self.job is None
        self.verify_button.setEnabled(available)
        self.download_button.setEnabled(available)

    def selected_archive(self):
        selected=self.backup_table.selectedItems()
        return self.backup_table.item(selected[0].row(),0).text() if selected else ""

    def backup_result(self, result):
        filename=result["file"]
        self.archive.setText(filename)
        self.verified_copies[filename]=result["restore"]
        self.update_checks["Копия и восстановление"]=result["restore"]
        self.paint_checks()
        for index in range(self.backup_table.rowCount()):
            if self.backup_table.item(index,0).text()==filename:
                self.backup_table.item(index,2).setText(result["restore"])
                break
        details=f"{filename} · Схема {result['schema']} · Восстановление {result['restore']}"
        if "bytes" in result and "sha256" in result:
            details+=f"\nРазмер: {result['bytes']:,} байт\nSHA-256: {result['sha256']}"
        self.backup_note.setText(details)
        self.backup_note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

    def verify_backup(self):
        selected=self.selected_archive()
        if not selected:
            self.status.setText("Выберите копию в списке резервных копий.")
            return
        self.request("verify","Проверка копии",self.backup_result,backup=selected)

    def download_backup(self):
        archive=self.selected_archive()
        if not archive:
            self.status.setText("Выберите резервную копию.")
            return
        recipient,accepted=QInputDialog.getText(self,"Шифрование","Открытый ключ получателя age (age1…)")
        if not accepted:
            return
        path,_=QFileDialog.getSaveFileName(self,"Сохранить зашифрованную копию",archive+".age","Архив age (*.age)")
        if not path:
            return
        def save(peer,*_):
            destination=Path(path)
            with NamedTemporaryFile(dir=destination.parent,delete=False) as stream:
                temp=Path(stream.name)
                try:
                    peer.verified_download(stream,backup=archive,recipient=recipient.strip())
                except Exception:
                    stream.close()
                    temp.unlink(missing_ok=True)
                    raise
            try:
                os.replace(temp,destination)
            finally:
                temp.unlink(missing_ok=True)
            return destination.name
        self.task("Зашифрованная выгрузка",save,lambda name:self.status.setText(f"Сохранено · {name}"))

    def plan(self, mode):
        if mode == "activate" and not self.stage_ready():
            self.status.setText("Сначала завершите проверку подключения, SHA-256 и staging.")
            return
        self.invalidate_plan()
        tag=self.tag.text().strip() if mode=="activate" else self.previous.text().strip()
        archive=self.selected_archive() if mode=="activate" else self.archive.text().strip()
        if not archive:
            self.status.setText("Сначала создайте или выберите проверенную копию.")
            return
        requested=self.target.text().strip(),self.port.text()
        def show(item):
            if item.get("tag") != tag or item.get("mode") != mode:
                self.status.setText("План сервера не соответствует запросу.")
                return
            self.last_plan=(item,requested)
            if mode=="activate":
                self.update_checks["Копия и восстановление"]=item["backup"]["restore"]
                self.paint_checks()
            output=self.update_plan if mode=="activate" else self.plan_text
            output.setPlainText(f"{item['current']} → {item['tag']}\n"
                f"Резервная копия {item['backup']['file']}\nSHA-256  {item['backup']['sha256']}\n"
                f"Схема SQLite {item['current_schema']} → {item['target_schema']}\n"
                "Discord временно отключится. Сервер создаст и проверит финальный снимок.\n"
                + ("Выбранная копия заменит текущую базу и вложения. Последующие изменения останутся в финальном снимке.\n"
                   if mode=="rollback" else "База сохранится. При неуспешной проверке сервер восстановит прежнюю версию и финальный снимок.\n")
                + "Подтверждение действует 5 минут.")
        self.request("plan","Проверка плана",show,tag=tag,backup=archive,mode=mode)

    def confirm_plan(self,mode):
        if mode == "activate" and not self.activation_ready():
            self.status.setText("Обновление заблокировано до прохождения всех обязательных проверок.")
            return
        if not self.last_plan or self.last_plan[1]!=(self.target.text().strip(),self.port.text()):
            self.status.setText("Сначала получите план для текущего VPS.")
            return
        plan,_=self.last_plan
        if plan["mode"]!=mode:
            self.status.setText("Сначала подготовьте план для этой операции.")
            return
        output=self.update_plan if mode=="activate" else self.plan_text
        typed,ok=QInputDialog.getText(self,"Подтвердить остановку службы",
                                     f"VPS {self.target.text()}\nВведите целевой тег {plan['tag']}")
        if not ok:
            return
        if typed.strip()!=plan["tag"]:
            self.status.setText("Введённый тег не совпадает с планом.")
            return
        self.last_plan=None
        self.request(plan["mode"],"Переключение версии",
                     lambda row:output.setPlainText(f"Работает {row['active']}\nПроверка {row['health']}\n"
                                   f"Финальная копия {row['final_backup']['file']}"),
                     receipt=plan["receipt"],confirm=plan["tag"])

    def diagnostics(self):
        def measure(peer,target,port):
            return peer.request("overview"),network_sample(target.split("@",1)[1],port)
        def show(result):
            overview, network=result
            rows=self.overview_rows(overview)
            if "icmp" in network:
                rows.append(("Сетевой RTT ICMP",f"{network['icmp']:.2f} мс"))
            elif "network_tcp" in network:
                rows.append(("TCP к порту SSH",f"{network['network_tcp']:.2f} мс"))
            rows.extend([("Нагрузка CPU за 1 минуту",overview.get("cpu_load_1m")),
                         ("Доступная RAM", self.size(overview.get("ram_available"))),
                         ("Объём диска",self.size(overview.get("disk_total")))])
            self.update_checks["Подключение"] = "PASS"
            self.paint_checks()
            self.rows(self.diagnosis,rows)
        self.task("Диагностика",measure,show)

    def reset_log_view(self,*_):
        self.log_failed = False
        self.log_context = []
        self.copy_logs.setEnabled(False)
        self.log_table.setRowCount(0)
        self.log_table.hide()
        self.log_empty.setStyleSheet("")
        self.log_empty.setText("Выберите период и загрузите журнал cramer.service.")
        self.log_empty.show()
        self.log_details.setPlainText("Журнал cramer.service читается от имени выбранного оператора через logs. "
                                      "Нажмите «Загрузить журнал».")

    def copy_log_error(self):
        if self.log_failed:
            QApplication.clipboard().setText(self.log_details.toPlainText())
            self.status.setText("Подробности скопированы. Содержимое ключей и исходный вывод SSH исключены.")

    def log_result(self, message, failed=False):
        self.log_failed = failed
        self.copy_logs.setEnabled(failed and not self.job)
        empty = not self.log_table.rowCount()
        self.log_table.setVisible(not empty)
        self.log_empty.setVisible(empty)
        self.log_empty.setStyleSheet("color: #ff8799; font-weight: 600;" if failed else "")
        self.log_empty.setText(message)
        self.log_details.setPlainText("\n".join([message,*self.log_context]))
        self.status.setText(message)

    def logs(self):
        if self.job:
            return
        self.reset_log_view()
        try:
            minutes,level=int(self.minutes.text()),int(self.level.text())
            if not 1<=minutes<=10080 or not 0<=level<=7:
                raise ValueError
        except ValueError:
            self.log_result("FILTER · Укажите период от 1 до 10080 минут и уровень от 0 до 7.",True)
            return
        try:
            target,port=self.destination()
        except ValueError:
            self.log_result("SSH_PORT · Укажите числовой порт SSH от 1 до 65535.",True)
            return
        if target.startswith("root@"):
            self.log_result("SSH_PROFILE · Для «Журналов» нужен профиль оператора. "
                            "Для root используйте «Обслуживание» → «Журналы». Пользователь не изменён.",True)
            return
        try:
            ssh_arguments(target,port)
        except ValueError as exc:
            self.log_result("SSH_PROFILE · "+str(exc),True)
            return
        self.log_context = journal.local_details(target,port,minutes,level)
        self.log_result("Загрузка событий cramer.service…")

        def show(rows):
            try:
                self.rows(self.log_table,rows)
                self.log_table.resizeRowsToContents()
            except Exception as exc:
                self.log_result(f"LOG_DISPLAY · {type(exc).__name__} при отображении событий.",True)
                return
            self.log_result(f"Получено событий · {len(rows)}. Операция logs доступна." if rows else
                            "Журнал прочитан. За выбранный период нет событий этого уровня. "
                            "Увеличьте период или выберите уровень 7.")

        self.request("logs","Журнал systemd",show,minutes=minutes,level=level,
                     failed=lambda message:self.log_result(message,True))
        if self.job:
            self.minutes.setEnabled(False)
            self.level.setEnabled(False)


def main():
    app=QApplication(sys.argv)
    configure_fonts(app)
    app.setStyleSheet(STYLE)
    app.setApplicationName("CramerServerManager")
    patch_smoke = "--smoke-test-release-rc131" in sys.argv
    missing_smoke = "--smoke-test-release-missing" in sys.argv
    release_smoke = missing_smoke or patch_smoke or "--smoke-test-release" in sys.argv
    maintenance_smoke = "--smoke-test-maintenance" in sys.argv
    journal_smoke = "--smoke-test-journal" in sys.argv
    plan_smoke = "--smoke-test-plan" in sys.argv
    smoke = plan_smoke or journal_smoke or maintenance_smoke or release_smoke or "--smoke-test" in sys.argv
    if not smoke:
        directory=Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
        try:
            directory.mkdir(parents=True,exist_ok=True)
            handler=RotatingFileHandler(directory/"manager.log",maxBytes=512*1024,backupCount=2,encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
            root=logging.getLogger()
            root.addHandler(handler)
            root.setLevel(logging.INFO)
        except OSError:
            pass
    window=ManagerWindow(auto_connect=not smoke)
    window.show()
    if plan_smoke:
        from scripts.plan_smoke import check
        return check(app,window)
    if journal_smoke:
        window.nav.setCurrentRow(5)
        window.target.setText("root@lab.example")
        window.load_logs.click()
        if "SSH_PROFILE" not in window.log_details.toPlainText() or not window.copy_logs.isEnabled():
            return 1
        window.minutes.setText("0")
        window.retry_logs.click()
        if not window.log_empty.isVisible() or "FILTER" not in window.log_empty.text():
            return 1
        QTimer.singleShot(250,app.quit)
    elif maintenance_smoke:
        from .maintenance import ROOT, candidate
        window.nav.setCurrentRow(6)
        candidate()
        inspect = (ROOT/"manager_inspect.py").read_text(encoding="utf8")
        replace = (ROOT/"manager_replace.py").read_text(encoding="utf8")
        compile(inspect+"\n"+replace,"maintenance","exec")
        window.maintenance.host.clear()
        window.maintenance.start()
        view = window.maintenance
        if not view.report or view.report[0][1]!="FAIL" or view.install.isEnabled() or view.undo.isEnabled():
            return 1
        QTimer.singleShot(250,app.quit)
    elif release_smoke:
        window.nav.setCurrentRow(1)
        window.tag.setText("v4.2.0-rc.13.1" if missing_smoke else
                           "v4.1.0-rc.13.1" if patch_smoke else "v4.1.0-rc.13")

        def forbid_ssh(*_):
            raise AssertionError("Local release verification must not use SSH.")

        def finish_release_smoke():
            if window.job is not None:
                return
            poll.stop()
            if not window.grab().save(f"release-{window.tag.text()}.png"):
                app.exit(1)
                return
            if missing_smoke:
                blocked = (window.update_checks.get("GitHub Release") == "FAIL"
                           and window.update_checks.get("SHA-256") == SKIPPED
                           and "GITHUB_HTTP_404" in window.release_notes.toPlainText()
                           and not window.stage_button.isEnabled()
                           and not window.plan_update_button.isEnabled()
                           and not window.confirm_update_button.isEnabled()
                           and not window.activation_ready())
                app.exit(0 if blocked else 1)
                return
            if patch_smoke:
                app.exit(0 if window.update_checks.get("SHA-256") == "PASS"
                         and window.package_ready() and window.stage_button.isEnabled()
                         and not window.confirm_update_button.isEnabled() else 1)
                return
            if (window.update_checks.get("SHA-256") != "PASS"
                    or window.update_checks.get("Staging") != "FAIL"
                    or "scripts/check_staging_rc13.py" not in window.update_plan.toPlainText()
                    or window.confirm_update_button.isEnabled()):
                app.exit(1)
                return
            window.stage()
            app.exit(0 if window.job is None and not window.activation_ready() else 1)

        window.connection_factory = forbid_ssh
        poll = QTimer(window, interval=100)
        poll.timeout.connect(finish_release_smoke)
        QTimer.singleShot(0, window.release_button.click)
        QTimer.singleShot(0, poll.start)
    elif smoke:
        QTimer.singleShot(250,app.quit)
    return app.exec()
