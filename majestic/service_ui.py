"""Desktop settings and reporting for recruitment and finance."""
import json
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QHBoxLayout, QInputDialog, QLineEdit, QMessageBox, QVBoxLayout, QWidget)

from .family_features import QUESTIONS
from .interviews import VOICE_FIELDS
from .question_builder import QuestionBuilder
from .widgets import MultiChoice

from .recruitment_ui import RecruitmentPages


class ServicePages(RecruitmentPages):
    def service_settings(self, kind, data=None):
        from .ui import label
        guild = self.current_guild()
        if not guild or not self.owner_access():
            return self.warn("Настройки доступны владельцу Cramer.")
        if data is None:
            def load():
                return self.store.settings(guild).get(kind,{}),self.store.payout_candidates(guild) if kind=="finance" else ()
            return self.load_dialog_data(load,lambda result:self.service_settings(kind,result)
                                         if self.current_guild()==guild else None)
        options, people = data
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
        if kind == "finance":
            form.addRow(label("Команда /финансы открывает личное меню в выбранном канале.", "muted"))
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
                status.setText("Настройки /финансы сохранены." if kind == "finance" else
                               "Настройки сохранены. Панель можно опубликовать отдельно.")

            if operation == "check":
                self.network(lambda worker: worker.check_service(guild, kind, data),
                             lambda _: status.setText("Права Discord проверены."), self.warn,
                             operation="Проверка прав Discord")
            elif operation == "publish":
                if snapshot() != initial or not options:
                    return self.warn("Сохраните настройки перед публикацией.")
                from .service_discord import service_embed
                from .control import card
                preview = service_embed(kind, options) if kind=="recruitment" else card("ФИНАНСЫ","Закрытая панель выплат.")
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
