"""Desktop settings and reporting for recruitment and finance."""
import json

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QLineEdit, QTabWidget, QTextEdit, QVBoxLayout, QWidget

from .family_features import QUESTIONS, validate_questions
from .workspace import month_window

STATUS = {"pending": "На рассмотрении", "processing": "Принятие начато", "interview": "Собеседование",
          "accepted": "Принят", "rejected": "Отказано"}


class ServicePages:
    def setup_recruitment(self):
        from .ui import horizontal
        body = self.bodies["Рекрутинг"]
        toolbar = horizontal(body)
        self.recruit_period = self.combo([("Этот месяц", 0), ("Прошлый месяц", -1), ("Вся история", None)])
        toolbar.addWidget(self.recruit_period)
        self.recruit_search = QLineEdit()
        self.recruit_search.setPlaceholderText("Ник, Static ID, Discord ID или номер заявки")
        toolbar.addWidget(self.recruit_search, 1)
        self.recruit_filter = self.combo([("Все статусы", None), *((value, key) for key, value in STATUS.items())])
        toolbar.addWidget(self.recruit_filter)
        toolbar.addWidget(self.button("Настройки рекрутинга", lambda: self.service_settings("recruitment")))
        self.recruit_period.currentIndexChanged.connect(self.draw_recruitment)
        self.recruit_search.textChanged.connect(self.draw_recruitment)
        self.recruit_filter.currentIndexChanged.connect(self.draw_recruitment)
        tabs = QTabWidget()
        self.recruit_lists = {}
        for name in ("Заявки", "Рекрутеры", "Статистика"):
            widget = QWidget()
            self.recruit_lists[name] = QVBoxLayout(widget)
            self.recruit_lists[name].setAlignment(Qt.AlignmentFlag.AlignTop)
            tabs.addTab(widget, name)
        body.addWidget(tabs)

    def draw_recruitment(self):
        from .ui import clear, horizontal, label
        for layout in self.recruit_lists.values():
            clear(layout)
        guild = self.current_guild()
        apps, recruiters, summary = self.recruit_lists.values()
        if not guild or not self.owner_access():
            apps.addWidget(label("Выберите сервер с доступом владельца Cramer.", "muted"))
            return
        zone = self.store.settings(guild)["zone"]
        period = self.recruit_period.currentData()
        start, end = month_window(zone, period) if period is not None else (0, 2**62)
        status = self.recruit_filter.currentData()
        query = self.recruit_search.text().strip().casefold()
        rows = self.store.recruitment_rows(guild)
        visible = [row for row in rows if (not status or status == row["status"])
                   and start <= (row["decided"] or row["created"]) < end
                   and query in f"{row['id']} {row['nick']} {row['static']} {row['member']}".casefold()]
        metrics = horizontal(apps)
        period_rows = [row for row in rows if start <= (row["decided"] or row["created"]) < end]
        for title, count in (
            ("Ожидают", sum(row["status"] in ("pending", "interview", "processing") for row in period_rows)),
            ("Принято", sum(row["status"] == "accepted" for row in period_rows)),
            ("Отказано", sum(row["status"] == "rejected" for row in period_rows)),
        ):
            self.metric_card(metrics, title, count)
        if not visible:
            apps.addWidget(label("Заявки не найдены.", "muted"))
        for row in visible:
            self.row_card(apps, f"№{row['id']} · {row['nick']} | {row['static']}", STATUS[row["status"]], None,
                          lambda number=row["id"]: self.recruit_application(guild, number))
        stats = self.store.recruiter_stats(guild, start, end)
        for item in sorted(stats, key=lambda row: row["name"].casefold()):
            details = f"Принято: {item['accepted']} · Отказано: {item['rejected']} · Собеседования: {item['interviews']} · Остались: {item['retained']}"
            self.row_card(recruiters, item["name"], details, None,
                          lambda item=item: self.recruiter_profile(guild, item, start, end))
        for text, key in (("Принято", "accepted"), ("Отказано", "rejected"),
                          ("Собеседования", "interviews"), ("Остались", "retained")):
            self.metric_card(summary, text, sum(row[key] for row in stats))

    def recruit_application(self, guild, number):
        from .ui import label
        if guild != self.current_guild() or not self.owner_access():
            return
        row = self.store.recruitment_row(guild, number)
        dialog, form = self.form_dialog(f"Заявка №{number}", size=(660, 620))
        answers = json.loads(row["answers"])
        form.addRow("Статус", label(STATUS[row["status"]]))
        form.addRow("Discord ID", label(str(row["member"])))
        for item in json.loads(row["questions"]):
            form.addRow(item["label"], label(answers.get(item["id"]) or "—"))
        if row["actor"]:
            form.addRow("Рекрутер", label(str(row["actor"])))
        if row["reason"]:
            form.addRow("Причина отказа", label(row["reason"]))
        image = QPixmap()
        if image.loadFromData(row["photo"]):
            widget = label("")
            widget.setPixmap(image.scaled(480, 270, Qt.AspectRatioMode.KeepAspectRatio,
                                          Qt.TransformationMode.SmoothTransformation))
            form.addRow("Фото персонажа", widget)
        dialog.exec()

    def recruiter_profile(self, guild, item, start, end):
        from .ui import label
        if guild != self.current_guild() or not self.owner_access():
            return
        dialog, form = self.form_dialog(item["name"], size=(650, 540))
        for title, key in (("Принял", "accepted"), ("Отказал", "rejected"),
                           ("Собеседования", "interviews"), ("Принятые остаются в семье", "retained")):
            form.addRow(title, label(str(item[key])))
        for row in self.store.recruitment_rows(guild):
            decision = row["actor"] == item["member"] and row["decided"] and start <= row["decided"] < end
            interview = row["interviewer"] == item["member"] and row["interview_at"] and start <= row["interview_at"] < end
            if decision or interview:
                form.addRow(self.button(f"№{row['id']} · {row['nick']}", lambda number=row["id"]: self.recruit_application(guild, number)))
        dialog.exec()

    def service_settings(self, kind):
        from .ui import label
        guild = self.current_guild()
        if not guild or not self.owner_access():
            return self.warn("Настройки доступны владельцу Cramer.")
        options = self.store.settings(guild).get(kind, {})
        inventory = self.inventory.get(guild, {})
        dialog, form = self.form_dialog("Финансы Discord" if kind == "finance" else "Настройки рекрутинга", size=(760, 720))
        if kind == "finance":
            channels = (("channel", "Закрытый канал выплат"),)
            roles = (("roles", "Доступ к выплатам"), ("exclude_roles", "Исключаемые роли"))
        else:
            channels = (("public", "Канал набора"), ("review", "Закрытый канал заявок"), ("voice", "Войс собеседований"))
            roles = (("recruiter_roles", "Рекрутеры"), ("lead_roles", "Руководство"), ("grant_roles", "Роли при принятии"))
        pickers, role_lists = {}, {}
        for key, title in channels:
            inventory_key = "voice" if key == "voice" else "channels"
            groups = inventory.get("channel_groups", {})
            pairs = [(f"{groups[entry[0]]} / {entry[1]}" if groups.get(entry[0]) else entry[1], entry[0])
                     for entry in inventory.get(inventory_key, [])]
            previous = options.get(key, 0)
            if previous and previous not in {value for _, value in pairs}:
                pairs.append((f"Недоступный канал · ID {previous}", previous))
            picker = pickers[key] = self.combo([("Не выбран", 0), *pairs])
            picker.setEditable(True)
            picker.setInsertPolicy(picker.InsertPolicy.NoInsert)
            picker.completer().setFilterMode(Qt.MatchFlag.MatchContains)
            picker.setCurrentIndex(max(0, picker.findData(previous)))
            form.addRow(title, picker)
        for key, title in roles:
            role_lists[key] = self.role_picker(inventory.get("roles", []), options.get(key, []))
            form.addRow(title, role_lists[key])
        if kind == "finance":
            excluded = QLineEdit(", ".join(map(str, options.get("exclude_users", []))))
            form.addRow("Исключаемые Discord ID", excluded)
        else:
            description = QLineEdit(options.get("description",""))
            description.setMaxLength(1500)
            form.addRow("Текст карточки", description)
            questions = QTextEdit(json.dumps(options.get("questions", QUESTIONS), ensure_ascii=False, indent=2))
            form.addRow("Вопросы", questions)
            form.addRow(label("Порядок вопросов соответствует списку. Фото запрашивается после всех вопросов.", "muted"))
        publish = self.button("Сохранить и опубликовать", lambda: apply(True), True)
        action = self.button("Сохранить настройки", lambda: apply(False))
        form.addRow(action, publish)

        def apply(post):
            try:
                if any(picker.currentText() != picker.itemText(picker.currentIndex()) for picker in pickers.values()):
                    raise ValueError("Выберите канал из результатов поиска.")
                data = {key: picker.currentData() for key, picker in pickers.items()}
                data.update({key: self.checked_roles(widget) for key, widget in role_lists.items()})
                if kind == "finance":
                    ids = excluded.text().replace(",", " ").split()
                    if any(not value.isascii() or not value.isdecimal() or not 0 < int(value) < 2**63 for value in ids):
                        raise ValueError("Введите числовые Discord ID через пробел или запятую.")
                    data["exclude_users"] = sorted(set(map(int, ids)))
                else:
                    data.update(description=description.text().strip(),
                                questions=validate_questions(json.loads(questions.toPlainText())))
            except ValueError as error:
                return self.warn(error)
            def saved(_):
                dialog.accept()
                self.refresh()
            self.network(lambda worker: worker.configure_service(guild, kind, data, post), saved, self.warn,
                         operation="Настройки Discord")

        dialog.exec()
