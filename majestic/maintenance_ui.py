"""Maintenance page within Server Manager, using its existing job and table controls."""
from datetime import datetime, timezone
import json
from pathlib import Path

from PySide6.QtCore import Qt, QStandardPaths, QObject, Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QHBoxLayout,
    QHeaderView, QInputDialog, QLabel, QLineEdit, QProgressBar, QPlainTextEdit, QTabWidget, QTextEdit, QVBoxLayout, QWidget)

from scripts.manager_inspect import CATEGORIES, REVISIONS, EXPECTED
from .maintenance import Admin, AUDIT, backup_state, discover_target, diagnose, history, record_event
from .maintenance_plan import run_preflight, actions
from scripts.manager_helper import version_key

COLORS = {"PASS":"#7ee0a4","WARNING":"#edbd74","FAIL":"#ff7487","SKIPPED":"#a2a8b3"}
ERRORS = {
    "policy":"Непроверенные пути или параметры. Изменения запрещены.",
    "lock":"Помощник занят или каталог Manager недоступен. Повторите позже.",
    "preflight":"Ошибка повторной проверки сервера.",
    "changed":"Файлы или состояние изменились. Получите новый план.",
    "compatibility":"Совместимость с приложением не подтверждена.",
    "backup":"Ошибка создания или проверки резервной копии.",
    "backup_conflict":"Найдена другая резервная копия. Перезапись запрещена.",
    "restore":"Копия не прошла проверку восстановления.",
    "install":"Ошибка атомарной установки. Проверьте текущую сумму.",
    "rollback":"Ошибка отката. Проверьте состояние помощника.",
    "postcheck":"После замены не подтверждены SHA-256, синтаксис или права.",
    "audit":"Не удалось записать административное действие.",
}


class Maintenance(QObject):
    observed = Signal(dict)
    plan_progress = Signal(int,str)

    def __init__(self, window, layout):
        super().__init__(window)
        self.observed.connect(self.observe, Qt.ConnectionType.QueuedConnection)
        self.plan_progress.connect(self.plan_step, Qt.ConnectionType.QueuedConnection)
        self.window = window
        self.factory = Admin
        saved = window.settings.value("maintenance/host","")
        self.host = QLineEdit(saved or window.target.text().strip() or discover_target())
        self.host.setPlaceholderText("пользователь@сервер")
        self.port = QLineEdit(str(window.settings.value("maintenance/port","22") if saved else window.port.text()))
        self.port.setMaximumWidth(70)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        bar.addWidget(QLabel("SSH"))
        bar.addWidget(self.host,1)
        bar.addWidget(self.port)
        bar.addWidget(window.button("Профиль оператора",self.use_operator))
        bar.addWidget(window.button("Запустить полную диагностику",self.start,True))
        layout.addWidget(QLabel("План · только чтение. Оператор — обзор. Для проверки файлов нужен профиль root с ключом ~/.ssh/cramer_helper.",
                                objectName="muted"))
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs,1)
        def page(title):
            panel = QWidget()
            self.tabs.addTab(panel,title)
            return QVBoxLayout(panel)
        summary = page("Проверки")
        self.summary = QLabel("Диагностика ещё не запускалась")
        summary.addWidget(self.summary)
        self.table = window.table(summary,("Проверка","Статус","Результат и рекомендация"))
        self.table.setSelectionBehavior(self.table.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.ResizeToContents)
        self.table.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.table.itemSelectionChanged.connect(self.show_detail)
        self.detail = QTextEdit(readOnly=True)
        self.detail.setMaximumHeight(68)
        summary.addWidget(self.detail)
        logs = page("Журналы")
        filters = QHBoxLayout()
        logs.addLayout(filters)
        self.kind = QComboBox()
        self.kind.addItems(["Все источники",*CATEGORIES])
        self.level = QComboBox()
        self.level.addItems(["Все уровни","Ошибки · 0–3","До предупреждений · 0–4","Информация · 0–6"])
        self.search = QLineEdit(placeholderText="Поиск по журналу")
        for item in (self.kind,self.level,self.search):
            filters.addWidget(item)
        self.kind.currentIndexChanged.connect(self.filter_logs)
        self.level.currentIndexChanged.connect(self.filter_logs)
        self.search.textChanged.connect(self.filter_logs)
        self.note = QLabel("До 600 событий за 7 дней · чувствительные поля исключены")
        logs.addWidget(self.note)
        self.logs = window.table(logs,("Время UTC","Источник","Уровень","Событие"))
        self.logs.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeMode.ResizeToContents)
        window.add_buttons(logs,("Обновить журналы",self.refresh),("Копировать видимые",self.copy))
        fix = page("Обслуживание")
        self.plan_status = QLabel()
        self.plan_status.setTextFormat(Qt.TextFormat.PlainText)
        self.plan_status.setWordWrap(True)
        fix.addWidget(self.plan_status)
        self.progress = QProgressBar()
        self.progress.setStyleSheet("QProgressBar {text-align:center; background:#232730; border-radius:5px;}"
                                    "QProgressBar::chunk {background:#773246; border-radius:5px;}")
        self.progress.setRange(0,7)
        self.progress.setFormat("Этап %v из %m")
        fix.addWidget(self.progress)
        self.instructions = QTextEdit(readOnly=True)
        fix.addWidget(self.instructions)
        self.operation_log = QPlainTextEdit(readOnly=True)
        self.operation_log.setMaximumHeight(152)
        self.operation_log.setPlaceholderText("Журнал подготовки плана")
        fix.addWidget(self.operation_log)
        self.install,self.undo = window.add_buttons(fix,("Установить исправление",lambda:self.change(False)),
                                                  ("Откатить помощник",lambda:self.change(True)))
        self.plan_button,self.retry_button,self.export_button = window.add_buttons(layout,
            ("Подготовить план",self.prepare),("Повторить",self.prepare),("Сохранить отчёт",self.export))
        self.plan_button.setObjectName("primary")
        self.folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
        self.reset()
        for field in (self.host,self.port,window.tag):
            field.textChanged.connect(self.reset)

    def lock(self, busy):
        self.host.setDisabled(busy)
        self.port.setDisabled(busy)
        self.window.tag.setDisabled(busy)
        self.install.setEnabled(not busy and False in self.plans)
        self.undo.setEnabled(not busy and True in self.plans)

    def reset(self):
        self.runs = []
        self.clear_view()

    @Slot(dict)
    def observe(self, info):
        self.info = info

    def clear_view(self):
        self.report, self.info, self.plans = [], {}, {}
        self.report_time = None
        self.plan_status.clear()
        self.plan_status.hide()
        self.operation_log.clear()
        self.operation_log.hide()
        self.progress.reset()
        self.progress.hide()
        self.retry_button.hide()
        self.events = []
        self.visible = []
        self.local = []
        self.table.setRowCount(0)
        self.logs.setRowCount(0)
        self.detail.clear()
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setText("Тег из раздела «Обновления» · "+self.window.tag.text().strip()[:50])
        self.instructions.setPlainText("Сначала запустите полную диагностику. Службы и база данных не изменяются.")
        self.lock(bool(self.window.job))

    def use_operator(self):
        target = self.window.target.text().strip()
        if not target or target.startswith("root@"):
            self.window.status.setText("Выберите профиль оператора на странице «Обзор».")
            return
        self.host.setText(target)
        self.port.setText(self.window.port.text())
        self.window.status.setText("Выбран оператор. Для проверки доступа нажмите «Подготовить план».")

    def connection(self):
        peer = self.factory(self.host.text().strip(), self.port.text().strip())
        self.window.settings.setValue("maintenance/host",peer.target)
        self.window.settings.setValue("maintenance/port",self.port.text())
        return peer

    def start(self):
        if self.window.job:
            return
        self.clear_view()
        self.tabs.setCurrentIndex(0)
        try:
            peer = self.connection()
        except ValueError as exc:
            self.present(([("SSH","FAIL",str(exc))],{}))
            return
        tag = self.window.tag.text().strip()
        port = self.port.text()
        def inspect(*_):
            result = diagnose(peer,tag)
            record_event(peer.target,port,"inspect",not any(row[1]=="FAIL" for row in result[0]))
            return result
        self.window.task("Диагностика · только чтение",inspect,self.present,local=True,
                         failed=lambda message:self.failure("inspect",message))

    def present(self,result):
        self.report,self.info = result
        self.report_time = datetime.now(timezone.utc).isoformat()
        self.plans = {}
        self.window.rows(self.table,self.report)
        for i,(_,status,text) in enumerate(self.report):
            self.table.item(i,1).setForeground(QColor(COLORS[status]))
            self.table.item(i,2).setToolTip(text)
        self.table.resizeRowsToContents()
        counts = [f"{s} {sum(row[1]==s for row in self.report)}" for s in COLORS]
        self.summary.setText("    ·    ".join(counts))
        if self.report:
            self.table.selectRow(next((i for i,r in enumerate(self.report) if r[1]=="FAIL"),0))
        self.receive_logs(self.info.get("events"))
        self.render_actions(*actions(self.info))
        rows = list(self.report)
        if "events" in self.info and self.info["events"] is None:
            rows.append(("Журнал","FAIL","Серверный журнал недоступен."))
        self.snapshot("inspect",rows,self.local+self.events)
        self.window.status.setText("Диагностика завершена. "+self.summary.text())

    def show_detail(self):
        index = self.table.currentRow()
        if 0 <= index < len(self.report):
            self.detail.setPlainText(self.report[index][2])

    def receive_logs(self,events):
        self.events = events or []
        self.local = history(self.folder,self.host.text().strip(),self.port.text())
        self.note.setText("Журнал сервера недоступен · показаны локальные события" if events is None else
                          f"Событий сервера {len(self.events)} · 7 дней · только безопасные категории")
        self.filter_logs()

    def filter_logs(self):
        limit = (7,3,4,6)[self.level.currentIndex()]
        rows = self.local + self.events
        self.visible = [r for r in rows if r[2]<=limit and
                        (not self.kind.currentIndex() or r[1]==self.kind.currentText())
                        and self.search.text().casefold() in " ".join(map(str,r)).casefold()]
        self.window.rows(self.logs,self.visible)
        self.logs.resizeRowsToContents()

    def refresh(self):
        try:
            peer = self.connection()
            tag = self.window.tag.text().strip()
            version_key(tag)
        except ValueError as exc:
            self.failure("logs",str(exc))
            return
        self.receive_logs(None)
        def received(events):
            if not isinstance(events,list) or not all(
                    isinstance(row,list) and len(row)==4 and type(row[2]) is int for row in events):
                self.failure("logs","INVALID_RESPONSE · Некорректный ответ журнала.")
                return
            self.receive_logs(events)
            self.snapshot("logs",[("Журнал","PASS",f"Событий сервера {len(events)}")],self.local+self.events)
        self.window.task("Чтение журналов",lambda *_:peer.call("logs",tag),received,local=True,
                         failed=lambda message:self.failure("logs",message))

    def copy(self):
        QApplication.clipboard().setText("\n".join("\t".join(map(str,row)) for row in self.visible))

    @Slot(int,str)
    def plan_step(self,stage,text):
        self.progress.setValue(stage)
        self.plan_status.setText(text)
        self.window.status.setText(text)
        now = datetime.now().strftime("%H:%M:%S")
        self.operation_log.appendPlainText(f"{now}  {stage}/7  {text}")
        try:
            AUDIT.info("plan-check %s/7 %s",stage,text)
        except Exception as exc:
            self.operation_log.appendPlainText(f"Локальный аудит недоступен · {type(exc).__name__}")

    @Slot()
    def prepare(self):
        if self.window.job:
            self.window.status.setText("Дождитесь завершения текущей операции.")
            return
        target = self.host.text().strip()
        port = self.port.text().strip()
        tag = self.window.tag.text().strip()
        factory = self.factory
        operator_factory = self.window.connection_factory
        self.clear_view()
        self.tabs.setCurrentIndex(2)
        self.plan_status.setStyleSheet("")
        self.plan_status.show()
        self.progress.show()
        self.operation_log.show()
        self.instructions.setPlainText("Проверка в режиме чтения. Файлы, службы и база не изменяются.")
        self.plan_step(1,"Подготовка плана · проверка SSH-профиля и тега")
        emit = self.plan_progress.emit
        observed = self.observed.emit

        def run(*_):
            return run_preflight(target,port,tag,factory,operator_factory,emit,observed)

        self.window.task("Подготовка плана · только чтение",run,self.plan_ready,
                         local=True,failed=self.plan_error)

    @Slot(str)
    def plan_error(self,message):
        self.plans.clear()
        self.report_time = datetime.now(timezone.utc).isoformat()
        self.plan_status.setStyleSheet("color:#ff8799;font-weight:600")
        self.plan_step(max(1,self.progress.value()),"План не подготовлен · "+message)
        self.instructions.setPlainText("Изменений нет. Устраните указанную причину и нажмите «Повторить».")
        self.failure("plan",message)
        self.retry_button.show()
        self.tabs.setCurrentIndex(2)
        self.summary.setText("План не подготовлен · откройте вкладку «Обслуживание»")

    def plan_ready(self,result):
        try:
            self.info,title,available,reasons = result
            self.render_actions(available,reasons)
            self.report_time = datetime.now(timezone.utc).isoformat()
            state, detail = backup_state(self.info)
            if state in ("missing","conflict"):
                self.plan_status.setStyleSheet("color:#ff8799;font-weight:600")
                title += " " + detail
            else:
                self.plan_status.setStyleSheet("color:#7ee0a4;font-weight:600")
            self.plan_step(7,title)
            self.snapshot("plan",[("План","PASS",title), ("Копия cramer-manager",
                {"planned":"SKIPPED","missing":"FAIL","conflict":"FAIL"}.get(state,"PASS"),detail)])
            self.summary.setText(title)
            self.tabs.setCurrentIndex(2)
        except Exception as exc:
            self.plan_error(f"DISPLAY_ERROR · {type(exc).__name__} при отображении плана.")

    def render_actions(self,available,reasons):
        self.plans = available
        lines = ["Только /usr/local/sbin/cramer-manager", "Без изменения приложения, базы, Discord и служб.", ""]
        lines.append("Копия · "+backup_state(self.info)[1])
        for rollback in (False,True):
            title = "Откат" if rollback else "Исправление"
            if rollback not in available:
                lines.append(title+" · "+reasons[rollback])
                continue
            old,new = available[rollback]
            lines.extend([title+" · "+REVISIONS[old]+" → "+REVISIONS[new],
                          "Сейчас · "+old,"Предлагается · "+new,""])
        if False in self.plans:
            lines.extend(["Причина · установлена более ранняя сборка помощника.",
                          "После подтверждения Manager повторно сверит версию, права и SHA-256.",
                          "1. Создаст или сверит .cramer-manager.previous и проверит восстановление во временном каталоге.",
                          "2. Атомарно заменит только помощник, проверит синтаксис, права root и контрольную сумму.",
                          "3. Повторит диагностику. Откат требует отдельного подтверждения."])
        if True in self.plans:
            lines.append("После подтверждения Manager проверит копию и атомарно вернёт прежний помощник. "
                         "Поддержка новых тегов может быть потеряна. Затем повторится диагностика.")
        self.instructions.setPlainText("\n".join(lines))
        self.lock(bool(self.window.job))

    def change(self,rollback):
        if self.window.job or rollback not in self.plans:
            return
        peer = self.connection()
        tag = self.window.tag.text().strip()
        old,new = self.plans[rollback]
        action = "rollback" if rollback else "install"
        title = "ОТКАТИТЬ" if rollback else "УСТАНОВИТЬ"
        phrase = title+" "+peer.target
        answer,ok = QInputDialog.getText(self.window,"Подтверждение изменения Production",
            f"{peer.target}:{self.port.text()} · /usr/local/sbin/cramer-manager\n"
            f"Версия {REVISIONS[new]}\nSHA-256 {new}\nВведите {phrase}")
        if not ok or answer != phrase or self.plans.get(rollback)!=(old,new):
            AUDIT.info("%s %s cancelled",peer.target,action)
            self.snapshot(action,[(action,"SKIPPED","Отменено пользователем")])
            self.window.status.setText("Операция отменена. Файлы не изменены.")
            return
        self.plans.clear()
        def apply(*_):
            failure = ""
            try:
                result = peer.call(action,tag,old,new)
                if result.get("installed")!=new:
                    failure = ERRORS.get(result.get("error"),"Нет подтверждения замены.")
            except (ValueError,OSError):
                failure = "Ответ потерян. Состояние операции неизвестно."
            rows,info = diagnose(peer,tag)
            if not failure and (info.get("helper",{}).get("sha")!=new or not info.get("api")
                                or (not rollback and any(s=="FAIL" and key=="Совместимость" for key,s,_ in rows))):
                failure = "Повторная проверка выявила ошибку. Проверьте возможность отката."
            message = failure or "Сумма и API подтверждены повторно."
            AUDIT.info("%s %s %s",peer.target,action,message)
            rows.insert(0,("Откат" if rollback else "Установка","FAIL" if failure else "PASS",message))
            return rows,info
        def done(result):
            row = result[0][0]
            record_event(peer.target,self.port.text(),action+"_helper",row[1]=="PASS")
            self.window.invalidate_profile()
            self.present(result)
            self.tabs.setCurrentIndex(0)
            if row[1]=="FAIL" and True in self.plans:
                self.window.status.setText("Ошибка. В «Обслуживании» доступен подтверждаемый откат.")
        self.window.task("Обслуживание и повторная диагностика",apply,done,local=True,
                         failed=lambda message:self.failure(action,message))

    def failure(self, operation, message):
        self.window.status.setText(message)
        self.snapshot(operation,[(operation,"FAIL",message)],self.local if operation=="logs" else [])

    def snapshot(self, operation, checks, events=()):
        self.report_time = datetime.now(timezone.utc).isoformat()
        run = dict(utc=self.report_time, operation=operation, checks=checks, events=list(events))
        if operation in ("inspect","plan"):
            run["plan"] = self.instructions.toPlainText()
            run["inspection"] = {key:self.info[key] for key in (
                "system","ubuntu","python","version","api","writable","recovery","backup_present",
                "probe_error","ssh","cramer","tags","order","copy","restore","verified","backup_error",
                "switching","stage","stage_hash") if key in self.info}
            run["actions"] = {"install":False in self.plans, "rollback":True in self.plans}
            run["files"] = {name:{k:v for k,v in self.info.get(name,{}).items()
                                  if k in ("sha","safe","time")}
                            for name in ("helper","dependency","previous")}
            run["backup_state"], run["backup_detail"] = backup_state(self.info)
        if operation=="plan":
            run["plan_log"] = self.operation_log.toPlainText()
        self.runs.append(run)

    def report_data(self):
        checks = [row for run in self.runs for row in run["checks"]]
        events = [row for run in self.runs for row in run["events"]]
        errors = [{"utc":run["utc"],"operation":run["operation"],"check":name,"detail":detail}
                  for run in self.runs for name,status,detail in run["checks"] if status=="FAIL"]
        errors.extend({"utc":stamp,"operation":"event","check":kind,"detail":message,"priority":level}
                      for stamp,kind,level,message in events if level<=3)
        return dict(utc=self.report_time, checks=checks, events=events, errors=errors, runs=self.runs,
                    target=dict(source="scripts/manager_helper.py",revision=REVISIONS[EXPECTED],sha=EXPECTED),
                    plan_log="\n".join(run["plan_log"] for run in self.runs if "plan_log" in run),
                    plan=self.instructions.toPlainText())

    def export(self):
        path,_ = QFileDialog.getSaveFileName(self.window,"Сохранить отчёт","Cramer-diagnostics.json","JSON (*.json)")
        if path:
            data = self.report_data()
            try:
                Path(path).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
                self.window.status.setText("Диагностический отчёт сохранён.")
            except OSError:
                self.failure("export","Не удалось сохранить отчёт. Проверьте права.")
