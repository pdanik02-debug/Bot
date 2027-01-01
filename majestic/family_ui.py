"""Family directory and management in the shared desktop shell."""
import json
from math import ceil

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (
    QGridLayout, QHeaderView, QLabel, QLineEdit, QTableWidget, QTableWidgetItem,
    QVBoxLayout,
)


FAMILY = "Состав семьи"


def family_members(rows, settings, guild):
    family = {str(role) for role in settings.get("family_roles", ()) if role != guild}
    for row in rows:
        player = dict(row)
        player["role_map"] = json.loads(player["roles"])
        if not player["synced"] or family.intersection(player["role_map"]):
            yield player


def member_name(player):
    return player["nickname"] or player["name"]


class FamilyPage:
    def setup_family_page(self):
        from .ui import frame, horizontal, label
        root = self.bodies[FAMILY]
        tools = QGridLayout()
        root.addLayout(tools)
        self.family_heading = label("Участники", "title")
        tools.addWidget(self.family_heading,0,0,1,3)
        self.family_mode = self.button("Управление участниками", self.toggle_family_management)
        tools.addWidget(self.family_mode,1,0)
        tools.setColumnStretch(2,1)
        self.family_sync_note = label("", "muted")
        root.addWidget(self.family_sync_note)
        self.family_metrics = horizontal(root)
        self.family_numbers = []
        for title in ("Участники семьи", "Руководство", "Коллеры"):
            card, box = frame()
            box.addWidget(label(title, "muted"))
            value = label("0", "metric")
            box.addWidget(value)
            if title == "Руководство":
                self.family_leader_number = value
            else:
                self.family_numbers.append(value)
            self.family_metrics.addWidget(card, 1)
        card, box = frame()
        from .rc12_workspace import Columns
        self.family_list_card = card
        self.family_columns = Columns(root, breakpoint=900)
        self.family_columns.add("", 5, card=False).addWidget(card)
        preview = self.family_columns.add("Карточка участника", 3)
        self.member_summary = label("Выберите участника в таблице.", "muted")
        self.member_summary.setMinimumHeight(self.member_summary.fontMetrics().lineSpacing() * 9)
        preview.addWidget(self.member_summary)
        self.member_actions = []
        for title, callback in (("Открыть профиль", self.show_profile), ("Изменить данные", self.family_identity_dialog),
                                ("История действий", self.family_log_dialog), ("Служебная заметка", self.edit_member_note)):
            button = self.button(title, lambda fn=callback: self.selected_family_action(fn), title == "Открыть профиль")
            self.member_actions.append(button)
            preview.addWidget(button)
            button.hide()
        search = QLineEdit(placeholderText="Поиск по нику, Static ID или Discord ID")
        search.setAccessibleName("Поиск участников")
        box.addWidget(search)
        filters = horizontal(box)
        self.family_role = self.combo([("Все роли", None)])
        self.family_sort = self.combo([("По игровому нику", "name"), ("По Static ID", "static"), ("Коллеры сначала", "caller")])
        for control, name in ((self.family_role, "Роль"), (self.family_sort, "Сортировка")):
            control.setAccessibleName(name)
            control.setMinimumContentsLength(8)
            control.setSizeAdjustPolicy(control.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            filters.addWidget(control, 1)
            control.currentIndexChanged.connect(self.reset_family_page)
        self.family_table = QTableWidget(0, 5)
        self.family_table.setAccessibleName("Таблица состава семьи")
        self.family_table.setHorizontalHeaderLabels(("Аватар", "Игровой ник", "Static ID", "Роль", "Профиль"))
        self.family_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.family_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.family_table.setColumnWidth(0, 50)
        self.family_table.verticalHeader().hide()
        self.family_table.verticalHeader().setDefaultSectionSize(45)
        self.family_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.family_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.family_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.family_table.setShowGrid(False)
        self.family_table.setAlternatingRowColors(True)
        self.family_table.itemSelectionChanged.connect(self.update_family_preview)
        self.family_table.cellDoubleClicked.connect(lambda row, _: self.open_family_member(row))
        actions = horizontal(box)
        actions.addWidget(self.button("Личное дело", lambda: self.open_family_member()))
        actions.addWidget(self.button("Рассмотреть заявки", lambda: self.open_rc12_route("Рекрутинг","Заявки")))
        self.family_edit_roles = self.button("Назначить / снять роли", self.manage_family_roles, True)
        self.family_edit_roles.hide()
        actions.addWidget(self.family_edit_roles)
        actions.addStretch()
        box.addWidget(self.family_table)
        pager = horizontal(box)
        self.family_previous = self.button("Назад", lambda: self.step_family(-1))
        self.family_next = self.button("Далее", lambda: self.step_family(1))
        self.family_count = label("", "muted")
        pager.addWidget(self.family_count, 1)
        pager.addWidget(self.family_previous)
        pager.addWidget(self.family_next)
        self.family_profile = QVBoxLayout()
        root.addLayout(self.family_profile)
        self.filters[FAMILY] = {"search": search, "body": self.family_profile, "toolbar": tools}
        self.family_page_number = 0
        self.family_managing = False
        self.family_snapshot = None
        self.family_table_rows = []
        search.textChanged.connect(self.reset_family_page)

    def set_family_list_visible(self, visible):
        for layout in (self.filters[FAMILY]["toolbar"], self.family_metrics):
            for i in range(layout.count()):
                widget = layout.itemAt(i).widget()
                if widget:
                    widget.setVisible(visible)
        self.family_sync_note.setVisible(visible)
        self.family_columns.setVisible(visible)
        self.family_list_card.setVisible(visible)
        self.filters[FAMILY]["search"].setVisible(visible)

    def reset_family_page(self):
        self.family_page_number = 0
        self.draw_family_page()

    def step_family(self, delta):
        self.family_page_number += delta
        self.draw_family_page()

    def toggle_family_management(self):
        self.family_managing = not self.family_managing
        self.family_heading.setText("Управление участниками" if self.family_managing else "Участники")
        self.family_mode.setText("К составу семьи" if self.family_managing else "Управление участниками")
        self.family_edit_roles.setVisible(self.family_managing)
        self.family_edit_roles.setEnabled(self.owner_access())

    def draw_family_page(self):
        if self.profile_key:
            return
        guild = self.current_guild()
        settings=self.store.settings(guild)
        players = list(family_members(self.store.directory(guild), settings, guild)) if guild else []
        leaders={str(role) for role in settings["access"].get("lead",[]) if role!=guild}
        counts = (len(players),sum(bool(p["caller"]) for p in players))
        self.family_leader_number.setText(str(sum(bool(leaders.intersection(p["role_map"])) for p in players)) if guild else "—")
        for widget, count in zip(self.family_numbers, counts):
            widget.setText(str(count) if guild else "—")
        role_names = {key: value[0] for p in players for key, value in p["role_map"].items()}
        selected_role = self.family_role.currentData()
        if role_names != getattr(self, "_family_role_names", None):
            self._family_role_names = role_names
            with QSignalBlocker(self.family_role):
                self.family_role.clear()
                self.family_role.addItem("Все роли")
                for key in sorted(role_names, key=lambda k: role_names[k].casefold()):
                    self.family_role.addItem(role_names[key], key)
                self.family_role.setCurrentIndex(max(0, self.family_role.findData(selected_role)))
        selected_role = self.family_role.currentData()
        query = self.filters[FAMILY]["search"].text().strip().casefold()
        rows = [p for p in players if query in f"{member_name(p)} {p['name']} {p['static_id'] or ''} {p['member']} {p['real_name'] or ''}".casefold()
                and (not selected_role or selected_role in p["role_map"])]
        if (self.rc12_section,self.rc12_tab)==("Состав семьи","Руководство"):
            rows=[player for player in rows if leaders.intersection(player["role_map"])]
        order = self.family_sort.currentData()
        def sort_key(player):
            name = member_name(player).casefold()
            if order == "static":
                identifier = player["static_id"] or ""
                return (not identifier.isdecimal(), len(identifier.lstrip("0")), identifier.lstrip("0"), name)
            if order == "caller":
                return (not player["caller"], name)
            return (name,)
        rows.sort(key=sort_key)
        pages = max(1, ceil(len(rows) / 8))
        self.family_page_number = min(max(self.family_page_number, 0), pages - 1)
        start = self.family_page_number * 8
        visible = rows[start:start + 8]
        self.family_count.setText(f"{len(rows)} участников · страница {self.family_page_number + 1} из {pages}" if rows else "Нет участников по выбранным условиям.")
        self.family_previous.setEnabled(start > 0)
        self.family_next.setEnabled(self.family_page_number + 1 < pages)
        self.family_edit_roles.setEnabled(self.owner_access())
        if self.family_snapshot == (guild, visible):
            self.update_family_preview()
            return
        current = self.family_table.currentRow()
        selected = self.family_table_rows[current]["member"] if 0 <= current < len(self.family_table_rows) else None
        self.family_snapshot = (guild, visible)
        self.family_table_rows = visible
        self.family_table.setRowCount(0)
        self.family_table.setRowCount(len(visible))
        for number, player in enumerate(visible):
            initials = "".join(part[0] for part in member_name(player).split()[:2]).upper() or "?"
            avatar = QLabel(initials)
            avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
            avatar.setObjectName("avatar")
            avatar.setToolTip(member_name(player))
            self.family_table.setCellWidget(number, 0, avatar)
            self.show_avatar(avatar, player["avatar"] or "")
            values = (member_name(player), player["static_id"] or "—", player["rank"] or "—")
            for column, value in enumerate(values, 1):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                self.family_table.setItem(number, column, item)
            open_profile = self.button("Открыть", lambda index=number: self.open_family_member(index))
            self.family_table.setCellWidget(number, 4, open_profile)
            if player["member"] == selected:
                self.family_table.selectRow(number)
        self.family_table.setFixedHeight(self.family_table.horizontalHeader().sizeHint().height() + max(1, len(visible))*45 + 4)
        if visible and self.family_table.currentRow() < 0:
            self.family_table.selectRow(0)
        self.update_family_preview()

    def selected_family_action(self, callback):
        row = self.family_table.currentRow()
        if 0 <= row < len(self.family_table_rows):
            player = self.family_table_rows[row]
            if player["guild"] == self.current_guild():
                callback(player)

    def update_family_preview(self):
        row = self.family_table.currentRow()
        player = self.family_table_rows[row] if 0 <= row < len(self.family_table_rows) else None
        for index, button in enumerate(self.member_actions):
            button.setVisible(bool(player) and (index in (0,2) or self.owner_access()))
        if not player or self.current_guild() != player["guild"]:
            return self.member_summary.setText("Выберите участника в таблице.")
        joined = self.inventory.get(player["guild"],{}).get("member_joined",{}).get(player["member"])
        date = self.local_date(joined).strftime("%d.%m.%Y") if joined else "нет данных"
        roles = ", ".join(role[0] for role in player["role_map"].values()) or "нет данных"
        state = "Синхронизировано" if self.status == "Подключён" and player["synced"] else "Сохранённый состав"
        self.member_summary.setText(
            f"{member_name(player)}\nDiscord ID  ·  {player['member']}\nStatic ID  ·  {player['static_id'] or '—'}"
            f"\nРанг  ·  {player['rank'] or '—'}\nРоли  ·  {roles}\nВступление  ·  {date}"
            f"\nЯвки  ·  {player['present']} из {player['eligible']}\n{state}")

    def open_family_member(self, row=None):
        row = self.family_table.currentRow() if row is None else row
        if 0 <= row < len(self.family_table_rows):
            self.show_profile(self.family_table_rows[row])

    def manage_family_roles(self):
        row = self.family_table.currentRow()
        if not 0 <= row < len(self.family_table_rows):
            self.warn("Выберите участника в таблице.")
            return
        self.family_role_dialog(self.family_table_rows[row])

    def family_role_dialog(self, player):
        if not self.owner_access():
            self.warn("Назначение ролей доступно владельцу Cramer при подключённом Discord.")
            return
        guild, member = player["guild"], player["member"]
        inventory = self.inventory.get(guild, {})
        allowed = set(inventory.get("assignable_roles", ()))
        choices = [(identifier, name) for identifier, name in inventory.get("roles", ()) if identifier in allowed]
        if not choices:
            self.warn("Боту недоступны роли для назначения. Проверьте права и обновите Discord.")
            return
        current = {int(identifier) for identifier in json.loads(player["roles"])} & allowed
        dialog, form = self.form_dialog(f"Роли · {member_name(player)}", size=(580, 390))
        picker = self.role_picker(choices, current, guild=guild)
        form.addRow("Роли Discord", picker)
        if not self.accept(dialog, form, ok="Продолжить"):
            return
        selected = set(self.checked_roles(picker))
        if current == selected:
            return
        names = dict(choices)
        summary = "\n".join(f"{'Назначить' if role in selected else 'Снять'}: {names[role]}"
                            for role in sorted(current ^ selected))
        if self.confirm_dialog(f"Изменить роли · {member_name(player)}", summary):
            def failed(message):
                self.refresh()
                self.warn(message)

            self.network(lambda worker: worker.change_family_roles(guild, member, current, selected),
                         lambda _: self.refresh(), failed, operation="Изменение ролей участника")

    def family_identity_dialog(self, player):
        if not self.owner_access():
            self.warn("Редактирование доступно владельцу Cramer при подключённом Discord.")
            return
        dialog, form = self.form_dialog("Редактировать личное дело", size=(500, 310))
        nickname = QLineEdit(player["nickname"] or "")
        nickname.setMaxLength(100)
        identifier = QLineEdit(player["static_id"] or "")
        identifier.setMaxLength(32)
        form.addRow("Игровой ник", nickname)
        form.addRow("Static ID", identifier)
        from .ui import label
        form.addRow(label("Пустое поле возвращает данные Discord. Ник Discord не меняется.", "muted"))
        expected = {key: player[key] or "" for key in ("nickname", "static_id")}
        status = label("", "muted")
        form.addRow(status)

        def submit():
            if self.current_guild() != player["guild"]:
                return status.setText("Сервер изменился. Откройте профиль заново.")
            values = nickname.text().strip(), identifier.text().strip()
            dialog.setEnabled(False)
            status.setText("Проверяем запись…")
            def failed(message):
                dialog.setEnabled(True)
                status.setText(str(message))
            def saved(result):
                if result != {"nickname":values[0], "static_id":values[1]}:
                    return failed("Запись не подтверждена. Проверьте данные участника.")
                dialog.accept()
                self.refresh()
                self.statusBar().showMessage("Изменения личного дела сохранены.", 5000)
            self.rc12_request("v42-identity", lambda worker, guild:
                              worker.edit_family_identity(guild,player["member"],*values, expected=expected),
                              saved,status,on_error=failed)
        form.addRow(self.button("Отмена",dialog.reject), self.button("Сохранить",submit,True))
        dialog.exec()

    def family_log_dialog(self, player):
        from .ui import label
        dialog, form = self.form_dialog(f"История действий · {member_name(player)}")
        history = self.store.family_history(player["guild"], player["member"])
        for entry in history:
            action = entry["action"].removeprefix(f"Участник {player['member']} · ")
            form.addRow(label(f"{self.local_date(entry['stamp']):%d.%m.%Y %H:%M}", "muted"),
                        label(f"{action} · Discord ID автора: {entry['actor'] or '—'}"))
        if not history:
            form.addRow(label("Записей в журнале пока нет.", "muted"))
        dialog.exec()

    def edit_member_note(self, player):
        from PySide6.QtWidgets import QDialog, QTextEdit
        from .ui import label

        guild, member = player["guild"], player["member"]
        if not self.owner_access() or self.current_guild() != guild:
            return self.warn("Заметки доступны только владельцу выбранного сервера.")
        dialog, form = self.form_dialog(f"Заметка · {member_name(player)}", size=(600, 570))
        editor = QTextEdit()
        editor.setAcceptRichText(False)
        editor.setMinimumHeight(110)
        editor.setEnabled(False)
        status = label("Получение заметки…", "muted")
        previous = self.combo([])
        history = QTextEdit()
        history.setReadOnly(True)
        form.addRow("Заметка владельца", editor)
        form.addRow("Последние версии", previous)
        form.addRow(history)
        form.addRow(status)
        state = {"snapshot": None, "busy": False}

        def valid():
            from shiboken6 import isValid
            return isValid(dialog) and dialog.isVisible() and self.current_guild() == guild and self.owner_access()

        def dirty():
            snapshot = state["snapshot"]
            return snapshot and editor.toPlainText() != snapshot["text"]

        def close():
            if state["busy"]:
                return
            if dirty() and not self.confirm_dialog("Несохранённая заметка", "Отменить изменения?"):
                return
            QDialog.reject(dialog)

        def request(write=False):
            if state["busy"] or not valid():
                return
            if write and not dirty():
                return
            if not write and dirty() and not self.confirm_dialog("Обновить", "Заменить правки сохранённой версией?"):
                return
            sent = editor.toPlainText() if write else None
            initial = state["snapshot"]
            expected = {"version": initial["version"], "text": initial["text"]} if write else None
            state["busy"] = True
            save.setEnabled(False)
            editor.setEnabled(False)
            status.setText("Проверяем запись…" if write else "Получение заметки…")

            def failed(error):
                state["busy"] = False
                if not valid():
                    return
                editor.setEnabled(initial is not None)
                save.setEnabled(initial is not None)
                status.setText(str(error))

            def received(result):
                if not valid():
                    return
                if (not isinstance(result, dict) or not isinstance(result.get("text"), str)
                        or type(result.get("version")) is not int or not isinstance(result.get("history"), list)
                        or write and (result["text"] != sent or result["version"] <= initial["version"])):
                    return failed("Не удалось подтвердить версию. Ваш текст сохранён в форме.")
                state.update(busy=False, snapshot=result)
                editor.setPlainText(result["text"])
                editor.setEnabled(True)
                save.setEnabled(True)
                previous.clear()
                for version in result["history"]:
                    author = (f"{self.local_date(version['stamp']):%d.%m.%Y %H:%M} · {version['actor']}"
                              if version["stamp"] else "Прежняя запись · автор неизвестен")
                    previous.addItem(f"№{version['version']} · {author}", version["body"])
                status.setText("Заметка сохранена." if write else "Загружена текущая версия.")

            self.rc12_request("v42-member-notes",
                              lambda worker, g: worker.desktop_member_note(g, member, sent, expected),
                              received, status, on_error=failed)

        previous.currentIndexChanged.connect(lambda: history.setPlainText(previous.currentData() or ""))
        save = self.button("Сохранить заметку", lambda: request(True), True)
        save.setEnabled(False)
        form.addRow(self.button("Перечитать", request), save)
        form.addRow(self.button("Закрыть", close))
        dialog.reject = close
        watch = QTimer(dialog, interval=200)
        watch.timeout.connect(lambda: None if valid() else QDialog.reject(dialog))
        watch.start()
        QTimer.singleShot(0, request)
        dialog.exec()
        watch.stop()
        editor.clear()
        history.clear()
        previous.clear()
        state.clear()
        dialog.deleteLater()
