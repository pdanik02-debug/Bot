"""Recruitment pages built with the existing desktop cards and dialogs."""
import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from PySide6.QtCore import QDate, QTimer, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDateEdit, QFileDialog, QGridLayout, QInputDialog, QLabel, QLineEdit,
                              QTabWidget, QVBoxLayout, QWidget)

from .family_features import RECRUITMENT_EDITABLE_STATUSES, recruitment_questions
from .compact_stats import CompactTrend, RoundAvatar
from .recruitment_stats import UNKNOWN, ratio, statistics_csv
from .workspace import date_bounds, month_window

STATUS = {"pending": "На рассмотрении", "processing": "Принятие начато",
          "interview": "Приглашён на собеседование", "accepted": "Принята", "rejected": "Отклонена"}
MEMBERSHIP = {"retained": "В семье", "left": "Вне семьи", "unknown": "Нет подтверждения"}
COUNTS = (("Заявок подано", "total"), ("Ожидают", "waiting"), ("Рассмотрено", "decided"), ("Принято", "accepted"),
          ("Отказано", "rejected"), ("Назначено интервью", "interviews"), ("Остались в семье", "retained"),
          ("Вне семьи", "left"), ("Членство неизвестно", "unknown"))
PAGE_SIZE = 10


def application_status(row):
    return ("Интервью завершено · ждёт решения" if row["status"] == "interview" and row["interview_finished"]
            else STATUS[row["status"]])


def rate(value):
    return "Нет данных" if value is None else f"{value:.1%}"


class RecruitmentPages:
    def setup_recruitment(self):
        from .ui import horizontal
        from .widgets import PageDateEdit
        body = self.bodies["Рекрутинг"]
        row = horizontal(body)
        self.recruit_period = self.combo([("Этот месяц", 0), ("Прошлый месяц", -1),
                                         ("Сегодня", 1), ("Последние 7 дней", 7), ("Последние 30 дней", 30),
                                         ("Вся история", "all"), ("Свой период", "custom")])
        row.addWidget(self.recruit_period)
        row.addStretch()
        dates = horizontal(body)
        self.recruit_dates = [PageDateEdit(QDate.currentDate(), calendarPopup=True) for _ in range(2)]
        for field, name in zip(self.recruit_dates, ("Начало периода", "Конец периода")):
            field.setAccessibleName(name)
            field.setDisplayFormat("dd.MM.yyyy")
            field.hide()
            dates.addWidget(field)
            field.dateChanged.connect(self.reset_recruitment_lists)
        dates.addStretch()

        tabs = QTabWidget()
        self.recruit_lists = {}
        self.recruit_pages = {"Заявки": 0, "Рекрутеры": 0}
        for name in ("Заявки", "Рекрутеры", "Статистика"):
            widget = QWidget()
            layout = QVBoxLayout(widget)
            layout.setAlignment(Qt.AlignmentFlag.AlignTop)
            if name == "Заявки":
                toolbar = horizontal(layout)
                self.recruit_search = QLineEdit(placeholderText="Ник, Static ID, Discord ID или № заявки")
                self.recruit_filter = self.combo([("Активные", "active"), ("Завершённые", "done"), ("Архив", "archive")])
                toolbar.addWidget(self.recruit_search, 1)
                toolbar.addWidget(self.recruit_filter)
            if name == "Рекрутеры":
                self.recruit_people_search = QLineEdit(placeholderText="Поиск рекрутера по нику или Static ID")
                layout.addWidget(self.recruit_people_search)
            if name == "Статистика":
                grouping = horizontal(layout)
                self.recruit_group = self.combo([("По дням", "daily"), ("По месяцам", "monthly")])
                self.recruit_group.setAccessibleName("Группировка графиков")
                grouping.addWidget(self.recruit_group)
                grouping.addStretch()
            content = QVBoxLayout()
            layout.addLayout(content)
            self.recruit_lists[name] = content
            tabs.addTab(widget, name)
        body.addWidget(tabs)
        self.recruit_tabs = tabs
        self.recruit_export_rows=[]
        self.recruit_period.currentIndexChanged.connect(self.reset_recruitment_lists)
        self.recruit_search.textChanged.connect(self.reset_recruitment_lists)
        self.recruit_filter.currentIndexChanged.connect(self.reset_recruitment_lists)
        self.recruit_people_search.textChanged.connect(self.reset_recruitment_lists)
        tabs.currentChanged.connect(self.draw_recruitment)
        self.recruit_group.currentIndexChanged.connect(self.draw_recruitment)
        self.recruit_snapshot = None

    def fit_recruitment_tab(self):
        page = self.recruit_tabs.currentWidget()
        if page:
            page.layout().activate()
            height = page.layout().minimumSize().height() + 12
            self.recruit_tabs.setMinimumHeight(height)

    def reset_recruitment_lists(self):
        for name in self.recruit_pages:
            self.recruit_pages[name] = 0
        self.draw_recruitment()

    def recruit_range(self, zone):
        value = self.recruit_period.currentData()
        if value == "all":
            return 0, 2**62
        if value in (0, -1):
            return month_window(zone, value)
        if value == "custom":
            first, last = (field.date().toPython() for field in self.recruit_dates)
        else:
            last = datetime.now(ZoneInfo(zone)).date()
            first = last - timedelta(days=value-1)
        start, last_second = date_bounds(first, last, zone)
        return start, last_second + 1

    def draw_recruitment(self):
        from .ui import clear, label
        from .rc12_workspace import Columns
        name = self.recruit_tabs.tabText(self.recruit_tabs.currentIndex())
        layout = self.recruit_lists[name]
        QTimer.singleShot(0, self.fit_recruitment_tab)
        guild = self.current_guild()
        for date in self.recruit_dates:
            date.setVisible(self.recruit_period.currentData() == "custom")
        if not guild or not self.owner_access():
            clear(layout)
            self.recruit_snapshot = None
            layout.addWidget(label("Выберите сервер с доступом владельца Cramer.", "muted"))
            return
        zone = self.store.settings(guild)["zone"]
        try:
            start, end = self.recruit_range(zone)
        except ValueError as error:
            clear(layout)
            self.recruit_snapshot = None
            layout.addWidget(label(str(error), "muted"))
            return
        rows = self.store.recruitment_rows(guild)
        query = self.recruit_search.text().strip().casefold()
        people_query = self.recruit_people_search.text().strip().casefold()
        status = self.recruit_filter.currentData()
        # Keep a rendered page intact during unrelated periodic refreshes.
        group = self.recruit_group.currentData()
        monthly = group == "monthly"
        report = self.store.recruitment_report(guild, start, end, monthly=monthly)
        snapshot = (guild, name, start, end, monthly, query, people_query,
                    status, self.recruit_pages.get(name), rows, report)
        if self.recruit_snapshot == snapshot:
            return
        self.recruit_snapshot = snapshot
        clear(layout)

        if name == "Заявки":
            from .ui import horizontal
            terminal = ("accepted", "rejected")
            period_rows = [row for row in rows if any(stamp is not None and start <= stamp < end
                           for stamp in (row["created"], row["decided"], row["interview_at"])) or row["status"] not in terminal]
            metrics = QGridLayout()
            layout.addLayout(metrics)
            for title, states in (("Ожидают", ("pending", "processing")), ("Собеседование", ("interview",)),
                                  ("Принято", ("accepted",)), ("Отказано", ("rejected",))):
                index=metrics.count()
                total=sum(row["status"] in states for row in period_rows)
                self.metric_card(metrics,title,total,position=(0,index))
            visible = [row for row in period_rows
                       if (status == ("archive" if row["archived"] else "done" if row["status"] in terminal else "active"))
                       and query in f"{row['id']} {row['nick']} {row['static']} {row['member']}".casefold()]
            columns=Columns(layout,breakpoint=870)
            queue=columns.add({"active":"Очередь заявок","done":"История заявок","archive":"Архив заявок"}[status],3)
            summary=columns.add("Анкета кандидата",2)
            preview=label("Выберите заявку.","muted")
            summary.addWidget(preview)
            current=self.recruit_slice(queue,name,visible)
            if not current:
                queue.addWidget(label("Заявок по выбранным условиям пока нет.","muted"))
                return
            values=[]
            for row in current:
                values.append((row["nick"],row["static"],application_status(row),
                               self.local_date(row["created"]).strftime("%d.%m.%Y"),
                               self.button("Открыть",lambda n=row["id"]:self.recruit_application(guild,n))))
            table=self.detail_table(("Кандидат","Static ID","Статус","Дата",""),values,
                accessible_name="Очередь заявок",open_row=lambda index:self.recruit_application(guild,current[index]["id"]))
            queue.addWidget(table)
            open_candidate=self.button("Открыть анкету",lambda:self.recruit_application(guild,current[table.currentRow()]["id"]))
            open_candidate.setEnabled(False)
            summary.addWidget(open_candidate)
            def show_candidate():
                index=table.currentRow()
                open_candidate.setEnabled(index>=0)
                if index>=0:
                    row=current[index]
                    preview.setText(f"{row['nick']}\nStatic ID · {row['static']}\n{application_status(row)}")
            table.itemSelectionChanged.connect(show_candidate)
            return

        people = sorted(report["people"], key=lambda p: (-p["accepted"], -p["decided"], p["name"].casefold(), p["member"]))
        if name == "Рекрутеры":
            people = [p for p in people if people_query in f"{p['name']} {p.get('static') or ''}".casefold()]
            self.recruit_export_rows=people
            if not people:
                layout.addWidget(label("Рекрутеры не найдены.", "muted"))
            for p in self.recruit_slice(layout, name, people):
                detail = (f"Static ID: {p.get('static') or '—'} · {p.get('rank') or 'Должность не указана'}\n"
                          f"Рассмотрено: {p['decided']} · Принято: {p['accepted']} · Отказано: {p['rejected']}\n"
                          f"Интервью: {p['interviews']} · Принятие: {rate(p['acceptance'])}")
                self.row_card(layout, p["name"], detail, None,
                              lambda person=p: self.recruiter_profile(guild, person, start, end), p.get("avatar") or "")
        else:
            self.recruit_overview(layout, report, people)

    def recruit_slice(self, layout, name, rows):
        from .ui import horizontal, label
        pages = max(1, (len(rows)+PAGE_SIZE-1)//PAGE_SIZE)
        index = self.recruit_pages[name] = min(self.recruit_pages[name], pages-1)
        controls = horizontal(layout)
        controls.addWidget(label(f"Страница {index+1} из {pages} · {len(rows)} записей", "muted"), 1)
        for title, delta, enabled in (("Назад", -1, index > 0), ("Далее", 1, index+1 < pages)):
            def move(step=delta):
                self.recruit_pages[name] += step
                self.draw_recruitment()
            button = self.button(title, move)
            button.setEnabled(enabled)
            controls.addWidget(button)
        return rows[index*PAGE_SIZE:(index+1)*PAGE_SIZE]

    def recruit_overview(self, layout, report, people):
        from .ui import frame, horizontal, label
        values = report["overall"]
        groups = (("Заявки", ("total", "waiting", "decided")),
                  ("Результаты", ("accepted", "rejected", "interviews", "acceptance")),
                  ("Удержание", ("retained", "left", "unknown", "retention")))
        field_names = dict((key, title) for title, key in COUNTS) | {
            "acceptance": "Принятие", "retention": "Удержание"}
        for title, fields in groups:
            card, content = frame()
            content.addWidget(label(title, "title"))
            row = horizontal(content)
            for key in fields:
                item = label(f"{field_names[key]}\n{rate(values[key]) if key in ('acceptance', 'retention') else values[key]}")
                row.addWidget(item, 1)
            layout.addWidget(card)
        layout.addWidget(self.button("Экспорт CSV", lambda: self.export_recruiters(people)))
        from .compact_stats import RecruitmentTrend
        trend = report["trend"]
        card, chart = frame()
        chart.addWidget(label("Заявки по периодам", "title"))
        chart.addWidget(RecruitmentTrend([
            (period[2:] if len(period) == 7 else period[5:],
             (values["total"], values["accepted"], values["rejected"]))
            for period, values in trend.items()
        ]))
        layout.addWidget(card)
        retention = [(period[2:] if len(period) == 7 else period[5:], value)
                     for period, item in trend.items()
                     if (value := ratio(item["retained"], item["retained"] + item["left"])) is not None]
        if retention:
            card, chart = frame()
            chart.addWidget(label("Удержание по дате принятия", "title"))
            chart.addWidget(self.recruit_chart(retention, counts=False))
            layout.addWidget(card)
        card, box = frame()
        box.addWidget(label("Рейтинг по числу принятых", "title"))
        ranked = [p for p in people if p["decided"]][:10]
        if ranked:
            box.addWidget(self.detail_table(("Место", "Рекрутер", "Принято", "Принятие", "Удержание"),
                  [(place, p["name"], p["accepted"], rate(p["acceptance"]), rate(p["retention"]))
                   for place, p in enumerate(ranked, 1)], accessible_name="Рейтинг рекрутеров"))
        else:
            box.addWidget(label("Нет решений за выбранный период.", "muted"))
        layout.addWidget(card)

    @staticmethod
    def recruit_chart(values, *, counts=True):
        from .ui import Bars
        chart = Bars()
        chart.set_data(values, counts=counts)
        return chart

    def export_recruiters(self, people):
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт статистики", "recruitment.csv", "CSV (*.csv)")
        if path:
            data = statistics_csv(people)
            self.submit(lambda: Path(path).write_text(data, encoding="utf-8-sig", newline=""),
                        operation="Экспорт статистики рекрутеров")

    def recruit_application(self, guild, number):
        from .ui import label
        if guild != self.current_guild() or not self.owner_access():
            return
        row = self.store.recruitment_row(guild, number)
        if not row:
            return
        dialog, outer = self.form_dialog(f"Заявка · {row['nick']}", size=(800, 630))
        outer.addRow(label(row["nick"], "title"))
        outer.addRow(label(f"Static ID: {row['static']} · {application_status(row)}", "muted"))
        form = outer
        for title, value in (("Игровой ник", row["nick"]), ("Static ID", row["static"]), ("Discord ID", row["member"]),
                             ("Дата подачи", row["created"]), ("Назначение собеседования", row["interview_at"]),
                             ("Дата решения", row["decided"])):
            form.addRow(title, label(self.local_date(value).strftime("%d.%m.%Y %H:%M") if isinstance(value, int) and
                                     title not in ("Discord ID", "Static ID") else value or "—"))
        report = self.store.recruitment_report(guild, 0, 2**62)
        people = {p["member"]: p for p in report["people"]}
        for title, key in (("Рекрутер", "actor"), ("Интервьюер", "interviewer")):
            if row[key]:
                person = people.get(row[key]) or {"member": row[key], **report["profiles"].get(row[key], {})}
                person["name"] = person.get("name") or UNKNOWN
                form.addRow(title, self.button(person["name"], lambda p=person: self.recruiter_profile(guild, p, 0, 2**62,
                                                                                                      applications=False)))
        if row["reason"]:
            form.addRow("Причина решения", label(row["reason"]))
        answers = json.loads(row["answers"])
        for item in recruitment_questions(json.loads(row["questions"])):
            key = item["id"]
            if key in ("nick", "static") and answers.get(key) == row[key]:
                continue
            form.addRow(item["label"], label(answers.get(key) or "—"))
        actions = {"pending": ("accepted", "rejected", "interview"),
                   "interview": ("accepted", "rejected") if row["interview_finished"] else
                                ("accepted", "rejected", "finish_interview", "pending"),
                   "processing": ("accepted",)}.get(row["status"], ("delete",) if row["archived"] else ("archive", "delete"))
        captions = {"accepted": "Принять", "rejected": "Отказать",
                    "interview": "Назначить собеседование" if row["status"] == "pending" else "Пригласить повторно",
                    "pending": "Вернуть на рассмотрение", "finish_interview": "Завершить собеседование",
                    "archive": "Архивировать заявку", "delete": "Удалить заявку"}

        def decide(action):
            reason = ""
            if action == "rejected":
                from PySide6.QtWidgets import QPlainTextEdit
                reason_dialog,reason_form=self.form_dialog("Причина отказа",size=(510,285))
                field=QPlainTextEdit()
                reason_form.addRow("Причина",field)
                self.buttons(reason_dialog,reason_form,ok="Подтвердить отказ")
                while reason_dialog.exec():
                    reason=field.toPlainText().strip()
                    if 1<=len(reason)<=1000:
                        break
                    self.warn("Укажите причину отказа до 1000 символов.")
                else:
                    return
            notice = " Запись исключается из списка. Итог решения остаётся в статистике." if action == "delete" else ""
            if self.confirm_dialog("Подтвердите действие", f"{captions[action]} · заявка №{number}?{notice}"):
                def done(message):
                    dialog.accept()
                    self.refresh()
                    self.statusBar().showMessage(str(message),10000)
                self.network(lambda worker: worker.review_recruitment(guild, number, action, reason.strip()), done,
                             operation="Решение по заявке")
        footer = QGridLayout()
        for index, action in enumerate(actions):
            button = self.button(captions[action], lambda value=action: decide(value), action == "accepted")
            button.setEnabled(self.status == "Подключён")
            footer.addWidget(button, index//2, index % 2)
        index = len(actions)
        if row["status"] in RECRUITMENT_EDITABLE_STATUSES:
            def edit_identity():
                editor,fields=self.form_dialog("Изменить анкету",size=(530,280))
                nickname=QLineEdit(row["nick"],maxLength=28)
                static=QLineEdit(row["static"],maxLength=32)
                fields.addRow("Игровой ник",nickname)
                fields.addRow("Static ID",static)
                self.buttons(editor,fields,ok="Сохранить")
                if not editor.exec():
                    return
                def saved(_):
                    dialog.accept()
                    self.refresh()
                    self.statusBar().showMessage("Данные анкеты сохранены",10000)
                def reopen(error):
                    self.warn(error)
                    self.job_continuation=edit_again
                def edit_again():
                    if editor.exec():
                        save()
                def save():
                    identity=(nickname.text(),static.text(),row["nick"],row["static"])
                    self.network(lambda worker:worker.edit_recruitment_identity(guild,number,*identity),
                                 saved,reopen,operation="Редактирование анкеты")
                save()
            button=self.button("Изменить анкету",edit_identity)
            button.setEnabled(self.status=="Подключён")
            footer.addWidget(button,index//2,index%2)
            index+=1
        if row["channel"] and row["message"]:
            url = QUrl(f"https://discord.com/channels/{guild}/{row['channel']}/{row['message']}")
            footer.addWidget(self.button("Открыть в Discord", lambda: QDesktopServices.openUrl(url)),
                             index//2, index % 2)
        dialog.layout().addLayout(footer)
        dialog.exec()

    def recruiter_profile(self, guild, item, start, end, *, applications=True):
        from .ui import label
        if guild != self.current_guild() or not self.owner_access():
            return
        period = self.store.recruitment_report(guild, start, end)
        person = next((p for p in period["people"] if p["member"] == item["member"]), item)
        history = list(period["history"].get(item["member"], {}).values())
        dialog, form = self.form_dialog(person["name"], size=(660, 540))
        photo = RoundAvatar(person["name"][:2].upper(), objectName="avatar")
        photo.setFixedSize(40, 40)
        photo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.show_avatar(photo, person.get("avatar") or "")
        form.addRow(photo, label(person["name"], "title"))
        form.addRow(label(f"Static ID: {person.get('static') or '—'} · {person.get('rank') or 'Должность не указана'}", "muted"))
        form.addRow(self.button("Дополнительная информация",
                                lambda: self.warn(f"Discord ID: {item['member']}")))
        names = (("Рассмотрено", "decided"), ("Принято", "accepted"), ("Отказано", "rejected"),
                 ("Интервью", "interviews"), ("В семье", "retained"), ("Вне семьи", "left"),
                 ("Неизвестно", "unknown"), ("Принятие", "acceptance"), ("Удержание", "retention"))
        compact = QWidget()
        cells = QGridLayout(compact)
        cells.setContentsMargins(0, 0, 0, 0)
        from .ui import frame
        for idx, (title, key) in enumerate(names):
            card, box = frame()
            value = rate(person.get(key)) if key in ("acceptance", "retention") else person.get(key, 0)
            box.addWidget(label(title, "muted"))
            box.addWidget(label(str(value), "title"))
            cells.addWidget(card, idx//3, idx%3)
        form.addRow(compact)
        duration = person.get("mean_seconds")
        form.addRow("Среднее время рассмотрения", label(f"{duration/60:.1f} мин" if duration is not None else "Нет данных"))
        form.addRow("Проведено интервью", label(person.get("finished") or "Нет данных о завершении интервью"))
        timeline = {}
        for row in history:
            if row["actor"] == item["member"] and row["decided"] and start <= row["decided"] < end:
                date = self.local_date(row["decided"]).strftime("%Y-%m-%d")
                timeline[date] = timeline.get(date, 0) + 1
        form.addRow(label("Динамика · решения по датам", "title"))
        form.addRow(CompactTrend([(key[5:], val) for key, val in sorted(timeline.items())]))
        if applications and (start, end) != (0, 2**62):
            form.addRow(self.button("Вся история рекрутера",
                                    lambda: self.recruiter_profile(guild, item, 0, 2**62)))
        if history:
            records = []
            for row in history:
                decision = self.local_date(row["decided"]).strftime("%d.%m.%Y") if row["decided"] else "—"
                interview = self.local_date(row["interview_at"]).strftime("%d.%m.%Y") if row["interview_at"] else "—"
                state = MEMBERSHIP[period["membership"].get(row["member"], "unknown")] if row["status"] == "accepted" else "—"
                records.append((f"№{row['id']} · {row['nick']}", STATUS[row["status"]], decision,
                                interview, state,
                                self.button("Открыть", lambda n=row["id"]: self.recruit_application(guild, n))
                                if applications else "—"))
            form.addRow(self.detail_table(("Кандидат", "Статус", "Решение", "Приглашён", "В семье", ""),
                                          records, accessible_name="История заявок"))
        else:
            form.addRow(label("За выбранный период действий нет.", "muted"))
        dialog.exec()
