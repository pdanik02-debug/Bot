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
    def service_settings(self, kind, data=None, *, area=None, section=None):
        from .ui import label
        from .rc12_workspace import Columns, form_for, guarded

        guild = self.current_guild()
        if not guild or not self.owner_access():
            if area is not None:
                area.layout_box.addWidget(label("Выберите доступный сервер Discord.","muted"))
                return
            return self.warn("Настройки доступны владельцу Cramer.")
        finance_details=kind=="finance" and section!="channels"
        if data is None:
            def load():
                return self.store.settings(guild).get(kind,{}),self.store.payout_candidates(guild) if kind=="finance" else ()
            return self.load_dialog_data(load,guarded(area,lambda result:self.service_settings(kind,result,area=area,section=section)
                                         if self.current_guild()==guild else None))
        options, people = data
        inventory = self.inventory.get(guild, {})
        title="Финансы Discord" if kind=="finance" else "Настройки рекрутинга"
        host=dialog=None
        builder=None
        if area is None:
            dialog,form=self.form_dialog(title,size=(690,440) if kind=="finance" else (760,720))
            host=dialog
        elif finance_details:
            host=area
            columns=Columns(area.layout_box)
            form=form_for(columns.add("Доступ",3))
            exclusions=form_for(columns.add("Исключаемые участники",2))
        elif section=="questions":
            host=area
            columns=Columns(area.layout_box)
            left=columns.add("",3)
            right=columns.add("Предпросмотр",2)
            questions=QVBoxLayout()
            left.addWidget(label("Вопросы анкеты","title"))
            left.addLayout(questions)
            left.addWidget(label("Оформление набора","title"))
            form=form_for(left)
            shortcuts=QHBoxLayout()
            for title, page, tab in (("Каналы набора","Discord","Каналы"),("Роли рекрутинга","Роли и права","Полномочия")):
                shortcuts.addWidget(self.button(title,lambda s=page,t=tab:self.open_rc12_route(s,t)))
            left.addLayout(shortcuts)
            panel_preview=label("","card")
            panel_preview.setTextFormat(Qt.TextFormat.PlainText)
            panel_preview.setWordWrap(True)
            right.addWidget(label("Cramer Helper · БОТ","muted"))
            right.addWidget(panel_preview)
            mock_actions=QHBoxLayout()
            for caption in ("Подать заявку","Моя заявка"):
                button=self.button(caption,lambda:None)
                button.setEnabled(False)
                mock_actions.addWidget(button)
            right.addLayout(mock_actions)
            right.addWidget(label("Фотография не запрашивается и не показывается.","muted"))
            candidate=QWidget()
            preview=QVBoxLayout(candidate)
            candidate.hide()
            expand=self.button("Анкета кандидата",lambda:candidate.setVisible(not candidate.isVisible()))
            expand.setCheckable(True)
            right.addWidget(expand)
            right.addWidget(candidate)
            builder=QuestionBuilder(self,options.get("questions",QUESTIONS),preview_layout=preview,settings_form=form)
            questions.addWidget(builder)
        else:
            host=area
            form=form_for(area.layout_box)
        if kind == "finance":
            channels = (("channel", "Закрытый канал выплат"),)
            roles = (("roles", "Доступ к выплатам"), ("exclude_roles", "Исключаемые роли")) if finance_details else ()
        else:
            channels = (("public", "Канал набора"), ("review", "Закрытый канал заявок"), *VOICE_FIELDS)
            roles = (("recruiter_roles", "Рекрутеры"), ("lead_roles", "Руководство"), ("grant_roles", "Роли при принятии"))
            if area is None:
                builder = QuestionBuilder(self, options.get("questions", QUESTIONS))
                form.addRow(builder)
                form = builder.settings_form
            elif section=="voice":
                channels,roles=VOICE_FIELDS,()
            elif section=="channels":
                channels,roles=channels[:2],()
            elif section=="roles":
                channels=()
            elif section=="questions":
                channels,roles=(),()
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
            (exclusions if area is not None and key=="exclude_roles" else form).addRow(title,role_lists[key])
        if finance_details:
            form=exclusions if area is not None else form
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
                value, confirmed = QInputDialog.getText(host, "Добавить Discord ID",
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
        elif builder is not None:
            description = QLineEdit(options.get("description",""))
            description.setMaxLength(1500)
            form.addRow("Текст карточки", description)
            if options.get("voice") and not any(options.get(key) for key, _ in VOICE_FIELDS):
                form.addRow(label("Прежний канал сохранён. Выберите канал ожидания и две комнаты для нового сценария.", "muted"))
            accent = QLineEdit(options.get("color", "#ff5365"))
            accent.setMaxLength(7)
            form.addRow("Акцент карточки", accent)
            if section=="questions" and area is not None:
                from .service_discord import service_embed
                from .rc12_ui import embed_preview
                def refresh_preview():
                    color=accent.text().strip()
                    safe_color=color if re.fullmatch(r"#[0-9A-Fa-f]{6}",color) else "#ff5365"
                    embed=service_embed(kind,options|{"description":description.text(),"color":safe_color})
                    embed_preview(panel_preview,embed.to_dict())
                description.textChanged.connect(refresh_preview)
                accent.textChanged.connect(refresh_preview)
                refresh_preview()

        def snapshot():
            fields = ([(item.currentData(), item.currentText()) for item in pickers.values()],
                      [self.checked_roles(item) for item in role_lists.values()])
            if builder is not None:
                return fields + (builder.read(), description.text(), accent.text())
            return fields + (list(excluded.selected),) if finance_details else fields

        initial = snapshot()
        if dialog is not None:
            dialog.allow_reject = lambda: snapshot() == initial or self.confirm_dialog(
                "Несохранённые изменения", "Закрыть форму без сохранения изменений?")
        status = label("", "muted")

        def refresh_roles():
            def loaded(result):
                names, colors = result
                for widget in role_lists.values():
                    widget.replace_options(names, colors)
                status.setText("Роли обновлены. Проверьте недоступные привязки.")
            self.network(lambda worker: worker.service_roles(guild), guarded(area,loaded), self.warn, operation="Обновление ролей Discord")

        publish = self.button("Опубликовать панель", lambda: apply("publish"), True)
        action = self.button("Сохранить настройки", lambda: apply("save"))
        if roles:
            form.addRow(self.button("Обновить роли", refresh_roles))
        footer = QHBoxLayout()
        if area is None:
            form.addRow(self.button("Проверить права бота", lambda: apply("check")))
            footer.addWidget(action, 1)
            footer.addWidget(publish, 1)
        elif section=="questions":
            self.rc12_header_actions.addWidget(publish)
        if finance_details:
            form.addRow(label("Команда /финансы открывает личное меню в выбранном канале.", "muted"))
        host_layout=dialog.layout() if dialog is not None else area.layout_box
        host_layout.addWidget(status)
        host_layout.addLayout(footer)

        def apply(operation, *, finished=None):
            nonlocal options, initial
            if guild!=self.current_guild() or area is not None and not area.active:
                return
            try:
                if any(picker.currentText() != picker.itemText(picker.currentIndex()) for picker in pickers.values()):
                    raise ValueError("Выберите канал из результатов поиска.")
                data = options | {key: picker.currentData() for key, picker in pickers.items()}
                data.update({key: self.checked_roles(widget) for key, widget in role_lists.items()})
                if finance_details:
                    data["exclude_users"] = list(excluded.selected)
                elif builder is not None:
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
                if finished:
                    finished()

            if operation == "check":
                def checked(_):
                    status.setText("Права Discord проверены.")
                    if finished:
                        finished()
                self.network(lambda worker: worker.check_service(guild, kind, data),
                             guarded(area,checked), self.warn,
                             operation="Проверка прав Discord")
            elif operation == "publish":
                if snapshot() != initial or not options:
                    return self.warn("Сохраните настройки перед публикацией.")
                from .service_discord import service_embed
                from .control import card
                preview = service_embed(kind, options) if kind=="recruitment" else card("ФИНАНСЫ","Закрытая панель выплат.")
                channel_key = "channel" if kind == "finance" else "public"
                if channel_key in pickers:
                    target=pickers[channel_key].currentText()
                else:
                    channel=options.get(channel_key,0)
                    names={entry[0]:entry[1] for entry in inventory.get("channels",())}
                    target=names.get(channel,f"ID {channel}" if channel else "Не выбран")
                if not options.get(channel_key):
                    return self.warn("Сначала выберите и сохраните канал панели.")
                if self.confirm_dialog("Предпросмотр публикации", f"{preview.title}\n\n{preview.description}\n\nКанал: {target}"):
                    def failed(error):
                        status.setText("Не удалось подтвердить публикацию. Сохранённые настройки доступны.")
                        self.warn(error)
                    self.network(lambda worker: worker.publish_service(guild, kind, expected=options),
                                 guarded(area,lambda _: status.setText("Панель опубликована.")), guarded(area,failed),
                                 operation="Публикация панели Discord")
            else:
                saved_snapshot = snapshot()
                self.network(lambda worker: worker.configure_service(guild, kind, data, expected=options),
                             guarded(area,saved), self.warn, operation="Сохранение настроек Discord")

        if area is None:
            dialog.exec()
        else:
            area.guard(lambda:snapshot()!=initial,lambda:apply("save"))
            if section not in ("voice","channels","roles"):
                self.rc12_footer(("Отменить",lambda:self.rc12_reload_area(),False),
                                 ("Сохранить настройки",lambda:apply("save"),True))
                if section!="questions":
                    self.rc12_header_actions.addWidget(self.button("Проверить права",lambda:apply("check")))
            elif section=="channels":
                area.channel_action=lambda commit, done:apply("save" if commit else "check",finished=done)
            else:
                tools=QHBoxLayout()
                tools.addWidget(self.button("Проверить права",lambda:apply("check")))
                tools.addWidget(self.button("Сохранить",lambda:apply("save"),True))
                host_layout.addLayout(tools)
