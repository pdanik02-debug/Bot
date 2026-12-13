"""Separate Windows UI for maintenance over the Server Manager SSH protocol."""
from datetime import datetime
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtWidgets import (QApplication, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QListWidget, QMainWindow, QMessageBox, QPushButton, QStackedWidget,
    QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget, QHeaderView)

from .app import Job, configure_fonts
from .latency import network_sample
from .manager_protocol import ManagerConnection
from .server_api import VERSION
from .ui import STYLE


class ManagerWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Cramer Server Manager")
        self.resize(1100,720)
        self.settings=QSettings("Cramer","CramerServerManager")
        self.job=None
        self.buttons=[]
        self.last_plan=None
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
        names=("Обзор","Обновления","Резервные копии","Откат","Диагностика","Журналы")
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
        bar.addWidget(self.button("Обновить обзор", self.overview, True))
        self.stack=QStackedWidget()
        body.addWidget(self.stack,1)
        self.status=QLabel("Введите SSH-адрес и порт. Используется ключ из OpenSSH.",objectName="muted")
        self.status.setWordWrap(True)
        body.addWidget(self.status)
        self.pages={}
        for name in names:
            widget=QWidget()
            column=QVBoxLayout(widget)
            column.addWidget(QLabel(name,objectName="title"))
            self.stack.addWidget(widget)
            self.pages[name]=column
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)
        self.overview_table=self.table(self.pages["Обзор"],("Показатель","Значение"))

        update=self.pages["Обновления"]
        update.addWidget(QLabel("Тег опубликованного релиза GitHub"))
        self.tag=QLineEdit(f"v{VERSION}")
        update.addWidget(self.tag)
        self.add_buttons(update,("Проверить релиз",self.check_release),("Проверить в staging",self.stage),
                         ("План переключения",lambda:self.plan("activate")))
        self.release_notes=QTextEdit(readOnly=True)
        update.addWidget(self.release_notes,1)

        backup=self.pages["Резервные копии"]
        self.add_buttons(backup,("Показать копии",self.backups),("Создать снимок",self.create_backup),
                         ("Проверить восстановление",self.verify_backup),("Скачать в формате age",self.download_backup))
        self.backup_table=self.table(backup,("Архив","Размер"))
        self.backup_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)

        rollback=self.pages["Откат"]
        form=QFormLayout()
        self.previous=QLineEdit(placeholderText="v4.0.0-rc.6")
        self.archive=QLineEdit(placeholderText="Имя файла из списка резервных копий")
        form.addRow("Проверенная версия",self.previous)
        form.addRow("Резервная копия",self.archive)
        rollback.addLayout(form)
        self.add_buttons(rollback,("План отката",lambda:self.plan("rollback")),
                         ("Подтвердить план",self.confirm_plan))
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
        self.add_buttons(logs,("Загрузить журнал",self.logs))
        self.log_table=self.table(logs,("Время","Уровень","Событие"))

    def button(self, text, action, primary=False):
        button=QPushButton(text)
        button.clicked.connect(action)
        if primary:
            button.setObjectName("primary")
        self.buttons.append(button)
        return button

    def add_buttons(self,column,*operations):
        row=QHBoxLayout()
        for name, action in operations:
            row.addWidget(self.button(name,action))
        column.addLayout(row)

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

    def task(self, name, perform, done):
        if self.job:
            return
        try:
            target,port=self.destination()
            connection=self.connection_factory(target,port)
        except ValueError as error:
            self.status.setText(str(error))
            return
        self.settings.setValue("target",target)
        self.settings.setValue("port",port)
        self.status.setText(f"{name} · выполняется…")
        for button in self.buttons:
            button.setEnabled(False)
        self.target.setEnabled(False)
        self.port.setEnabled(False)
        job=self.job=Job(lambda:perform(connection,target,port),name)
        self.done_callback=done
        job.result.connect(self.complete, Qt.ConnectionType.QueuedConnection)
        job.error.connect(self.status.setText, Qt.ConnectionType.QueuedConnection)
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
        self.target.setEnabled(True)
        self.port.setEnabled(True)

    def closeEvent(self,event):
        if self.job:
            self.status.setText("Дождитесь ответа VPS. Закрытие окна не отменяет команду на сервере.")
            event.ignore()
        else:
            event.accept()

    def request(self, operation, message, done, **kwargs):
        self.task(message,lambda peer,*_:peer.request(operation,**kwargs),done)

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
        self.request("overview","Обзор",lambda result:self.rows(self.overview_table,self.overview_rows(result)))

    def check_release(self):
        def show(metadata):
            signature="Подпись проверена" if metadata["signed"] else "Опубликован SHA-256"
            self.release_notes.setPlainText(f"{metadata['tag']} · {signature}\nSHA-256  {metadata['sha256']}\n\n{metadata['notes']}")
        self.request("release","Релиз GitHub",show,tag=self.tag.text().strip())

    def stage(self):
        self.request("stage","Проверки staging",
                     lambda item:self.release_notes.setPlainText(f"{item['tag']} · staging {item['staging']}\n"
                         f"Схема SQLite {item['schema']}\nSHA-256  {item['sha256']}"),tag=self.tag.text().strip())

    def backups(self):
        self.request("backups","Резервные копии",lambda items:self.rows(self.backup_table,
                     [(row["file"],self.size(row["bytes"])) for row in items]))

    def create_backup(self):
        self.request("backup","Создание копии",self.backup_result)

    def selected_archive(self):
        item=self.backup_table.item(self.backup_table.currentRow(),0)
        return item.text() if item else self.archive.text().strip()

    def backup_result(self, result):
        self.archive.setText(result["file"])
        QMessageBox.information(self,"Резервная копия",f"{result['file']}\nСхема SQLite {result['schema']}\n"
                                f"Проверочное восстановление {result['restore']}\nSHA-256 {result['sha256']}")

    def verify_backup(self):
        self.request("verify","Проверка копии",self.backup_result,backup=self.selected_archive())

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
                    peer.request("download",output=stream,backup=archive,recipient=recipient.strip())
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
        tag=self.tag.text().strip() if mode=="activate" else self.previous.text().strip()
        archive=self.selected_archive() if mode=="activate" else self.archive.text().strip()
        if not archive:
            self.status.setText("Сначала создайте или выберите проверенную копию.")
            return
        requested=self.target.text().strip(),self.port.text()
        def show(item):
            self.last_plan=(item,requested)
            self.nav.setCurrentRow(3)
            self.plan_text.setPlainText(f"{item['current']} → {item['tag']}\n"
                f"Резервная копия {item['backup']['file']}\nSHA-256  {item['backup']['sha256']}\n"
                f"Схема SQLite {item['current_schema']} → {item['target_schema']}\n"
                "Discord временно отключится. Сервер создаст и проверит финальный снимок.\n"
                + ("Выбранная копия заменит текущую базу и вложения. Последующие изменения останутся в финальном снимке.\n"
                   if mode=="rollback" else "База сохранится. При неуспешной проверке сервер восстановит прежнюю версию и финальный снимок.\n")
                + "Подтверждение действует 5 минут.")
        self.request("plan","Проверка плана",show,tag=tag,backup=archive,mode=mode)

    def confirm_plan(self):
        if not self.last_plan or self.last_plan[1]!=(self.target.text().strip(),self.port.text()):
            self.status.setText("Сначала получите план для текущего VPS.")
            return
        plan,_=self.last_plan
        typed,ok=QInputDialog.getText(self,"Подтвердить остановку службы",
                                     f"VPS {self.target.text()}\nВведите целевой тег {plan['tag']}")
        if not ok:
            return
        if typed.strip()!=plan["tag"]:
            self.status.setText("Введённый тег не совпадает с планом.")
            return
        self.last_plan=None
        self.request(plan["mode"],"Переключение версии",
                     lambda row:self.plan_text.setPlainText(f"Работает {row['active']}\nПроверка {row['health']}\n"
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
            self.rows(self.diagnosis,rows)
        self.task("Диагностика",measure,show)

    def logs(self):
        try:
            minutes,level=int(self.minutes.text()),int(self.level.text())
        except ValueError:
            self.status.setText("Укажите время и уровень целыми числами.")
            return
        self.request("logs","Журнал systemd",
            lambda items:self.rows(self.log_table,[(datetime.fromtimestamp(row["timestamp"]).strftime("%d.%m.%Y %H:%M:%S"),
                  row["level"],row["message"]) for row in items]),minutes=minutes,level=level)


def main():
    app=QApplication(sys.argv)
    configure_fonts(app)
    app.setStyleSheet(STYLE)
    window=ManagerWindow()
    window.show()
    if "--smoke-test" in sys.argv:
        QTimer.singleShot(250,app.quit)
    return app.exec()
