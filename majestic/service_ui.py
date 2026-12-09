"""Desktop settings and reporting for recruitment and finance."""
import json
from collections import Counter
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QHBoxLayout, QInputDialog, QLineEdit, QMessageBox, QTabWidget, QVBoxLayout, QWidget)

from .family_features import QUESTIONS
from .interviews import VOICE_FIELDS
from .question_builder import QuestionBuilder
from .workspace import month_window
from .widgets import MultiChoice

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
        from .ui import Bars, label
        if guild != self.current_guild() or not self.owner_access():
            return
        dialog, form = self.form_dialog(item["name"], size=(650, 590))
        decided = item["accepted"] + item["rejected"]
        for title, value in (
            ("Рассмотрено", decided), ("Принято", item["accepted"]), ("Отказано", item["rejected"]),
            ("Собеседования", item["interviews"]), ("Остались в семье", item["retained"]),
            ("Покинули семью", item["accepted"] - item["retained"]),
            ("Процент принятия", f"{item['accepted']/decided:.1%}" if decided else "Нет статистики"),
        ):
            form.addRow(title, label(str(value)))
        zone = ZoneInfo(self.store.settings(guild)["zone"])
        activity = Counter()
        history = []
        for row in self.store.recruitment_rows(guild):
            decision = row["actor"] == item["member"] and row["decided"] and start <= row["decided"] < end
            interview = row["interviewer"] == item["member"] and row["interview_at"] and start <= row["interview_at"] < end
            if decision:
                activity[datetime.fromtimestamp(row["decided"], zone).date()] += 1
            if decision or interview:
                history.append(row)
        chart = Bars()
        chart.set_data([(day.strftime("%d.%m"), count) for day, count in sorted(activity.items())], counts=True)
        form.addRow(chart)
        for row in history:
            form.addRow(self.button(f"№{row['id']} · {row['nick']}", lambda number=row["id"]: self.recruit_application(guild, number)))
        dialog.exec()

    def service_settings(self, kind):
        from .ui import label
        guild = self.current_guild()
        if not guild or not self.owner_access():
            return self.warn("Настройки доступны владельцу Cramer.")
        options = self.store.settings(guild).get(kind, {})
        inventory = self.inventory.get(guild, {})
        dialog, form = self.form_dialog("Финансы Discord" if kind == "finance" else "Настройки рекрутинга", size=(690, 440) if kind == "finance" else (760, 720))
        if kind == "finance":
            form.addRow(label("Финансы Discord", "title"))
            channels = (("channel", "Закрытый канал выплат"),)
            roles = (("roles", "Доступ к выплатам"), ("exclude_roles", "Исключаемые роли"))
        else:
            builder = QuestionBuilder(self, options.get("questions", QUESTIONS))
            form.addRow(builder)
            form = builder.settings_form
            channels = (("public", "Канал набора"), ("review", "Закрытый канал заявок"), *VOICE_FIELDS)
            roles = (("recruiter_roles", "Рекрутеры"), ("lead_roles", "Руководство"), ("grant_roles", "Роли при принятии"))
        pickers, role_lists = {}, {}
        for key, title in channels:
            inventory_key = "voice" if key in dict(VOICE_FIELDS) else "channels"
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
            people = self.store.payout_candidates(guild)
            names = {row["member"]: row["server_nickname"] or row["nickname"] for row in people}
            details = {row["member"]: " · ".join(value for value in (
                row["static_id"] if (row["server_nickname"] or "").rpartition("|")[2].strip() != row["static_id"] else "", " / ".join(role[0] for role in json.loads(row["roles"]).values()))
                if value) for row in people}
            avatars = {row["member"]: row["avatar"] for row in people}
            excluded = MultiChoice(names, options.get("exclude_users", []), details=details,
                                   avatars=avatars, avatar_loader=self.show_avatar,
                                   title="Исключаемые участники", noun="участников")
            form.addRow("Исключаемые участники", excluded)
            historical = set(excluded.selected) - set(names)
            if historical:
                form.addRow(label(f"Сохранённые исключения вне текущего состава: {len(historical)}. "
                                  "Их можно снять в списке исключений.", "muted"))

            def manual_id():
                value, confirmed = QInputDialog.getText(dialog, "Добавить Discord ID",
                    "Discord User ID · только цифры, без упоминания")
                value = value.strip()
                if confirmed:
                    if not value.isascii() or not value.isdecimal() or not 0 < int(value) < 2**63:
                        return self.warn("Введите числовой Discord User ID.")
                    identifier = int(value)
                    if identifier not in names:
                        return self.warn("Этот Discord ID отсутствует в текущем составе семьи.")
                    excluded.add_selection(identifier)

            form.addRow(self.button("Добавить Discord ID вручную", manual_id))
        else:
            description = QLineEdit(options.get("description",""))
            description.setMaxLength(1500)
            form.addRow("Текст карточки", description)
            if options.get("voice") and not any(options.get(key) for key, _ in VOICE_FIELDS):
                form.addRow(label("Прежний канал сохранён. Выберите канал ожидания и две комнаты для нового сценария.", "muted"))
            accent = QLineEdit(options.get("color", "#ff5365"))
            accent.setMaxLength(7)
            form.addRow("Акцент карточки", accent)

        def snapshot():
            fields = ([(item.currentData(), item.currentText()) for item in pickers.values()],
                      [self.checked_roles(item) for item in role_lists.values()])
            if kind == "recruitment":
                return fields + (builder.read(), description.text(), accent.text())
            return fields + (list(excluded.selected),)

        initial = snapshot()
        dialog.allow_reject = lambda: snapshot() == initial or self.confirm_dialog(
            "Несохранённые изменения", "Закрыть форму без сохранения изменений?")
        status = label("", "muted")

        def refresh_roles():
            def loaded(result):
                names, colors = result
                for widget in role_lists.values():
                    widget.replace_options(names, colors)
                status.setText("Роли обновлены. Проверьте недоступные привязки.")
            self.network(lambda worker: worker.service_roles(guild), loaded, self.warn, operation="Обновление ролей Discord")

        publish = self.button("Опубликовать панель", lambda: apply("publish"), True)
        action = self.button("Сохранить настройки", lambda: apply("save"))
        form.addRow(self.button("Обновить роли", refresh_roles))
        form.addRow(self.button("Проверить права бота", lambda: apply("check")))
        footer = QHBoxLayout()
        footer.addWidget(action, 1)
        footer.addWidget(publish, 1)
        dialog.layout().addWidget(status)
        dialog.layout().addLayout(footer)

        def apply(operation):
            nonlocal options, initial
            try:
                if any(picker.currentText() != picker.itemText(picker.currentIndex()) for picker in pickers.values()):
                    raise ValueError("Выберите канал из результатов поиска.")
                data = options | {key: picker.currentData() for key, picker in pickers.items()}
                data.update({key: self.checked_roles(widget) for key, widget in role_lists.items()})
                if kind == "finance":
                    data["exclude_users"] = list(excluded.selected)
                else:
                    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", accent.text().strip()):
                        raise ValueError("Укажите цвет в формате #RRGGBB.")
                    data.update(description=description.text().strip(), color=accent.text().strip(),
                                questions=builder.read())
            except ValueError as error:
                return self.warn(error)

            def saved(_):
                nonlocal options, initial
                options = data
                initial = saved_snapshot
                status.setText("Настройки сохранены. Панель можно опубликовать отдельно.")

            if operation == "check":
                self.network(lambda worker: worker.check_service(guild, kind, data),
                             lambda _: status.setText("Права Discord проверены."), self.warn,
                             operation="Проверка прав Discord")
            elif operation == "publish":
                if snapshot() != initial or not options:
                    return self.warn("Сохраните настройки перед публикацией.")
                from .service_discord import service_embed
                preview = service_embed(kind, options)
                target = pickers["channel" if kind == "finance" else "public"].currentText()
                if self.confirm_dialog("Предпросмотр публикации", f"{preview.title}\n\n{preview.description}\n\nКанал: {target}"):
                    def failed(error):
                        status.setText("Не удалось подтвердить публикацию. Сохранённые настройки доступны.")
                        self.warn(error)
                    self.network(lambda worker: worker.publish_service(guild, kind, expected=options),
                                 lambda _: status.setText("Панель опубликована."), failed,
                                 operation="Публикация панели Discord")
            else:
                saved_snapshot = snapshot()
                self.network(lambda worker: worker.configure_service(guild, kind, data, expected=options),
                             saved, self.warn, operation="Сохранение настроек Discord")

        dialog.exec()
