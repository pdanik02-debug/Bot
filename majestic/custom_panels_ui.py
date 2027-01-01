"""Owner's native editor for independent Discord panels."""
from uuid import uuid4

from PySide6.QtCore import Qt, QSignalBlocker
from .panel_drafts import PanelDrafts
from .section_panels import ACTIONS, INBOX, SECTIONS, preset
from PySide6.QtWidgets import QComboBox, QLineEdit, QTextEdit

from .custom_panels import ADAPTERS, panel_spec
from .rc12_workspace import Columns, form_for, guarded
from .widgets import MultiChoice


def draw_custom_panels(window, area, *, section=None):
    from .ui import label

    columns = Columns(area.layout_box)
    editor = columns.add("Настройки панели", 3)
    preview = columns.add("Предпросмотр Discord", 2)
    heading = label("", "title")
    body = label("")
    buttons = label("", "muted")
    status = label("", "muted")
    for item in (heading, body, buttons, status):
        item.setTextFormat(Qt.TextFormat.PlainText)
        item.setWordWrap(True)
        preview.addWidget(item)
    fields = form_for(editor)
    selector = QComboBox()
    fields.addRow("Панель", selector)
    title = QLineEdit(maxLength=100)
    description = QTextEdit()
    description.setAcceptRichText(False)
    description.setMaximumHeight(115)
    color = QLineEdit("#C52D46", maxLength=7)
    inventory = window.inventory.get(window.current_guild(), {})
    destinations = window.combo([(entry[1], entry[0]) for entry in inventory.get("channels", [])] or [("Выберите канал", 0)])
    roles = MultiChoice(inventory.get("roles", []), title="Ограничить доступ ролями")
    for caption, widget in (("Заголовок", title), ("Описание", description), ("Цвет", color),
                            ("Канал Discord", destinations), ("Роли", roles)):
        fields.addRow(caption, widget)
    controls = []
    for index in range(5):
        action = window.combo([("Нет кнопки", "")] + [(value, key) for key, value in ADAPTERS.items()])
        caption = QLineEdit(maxLength=80, placeholderText="Подпись кнопки")
        fields.addRow(f"Действие {index+1}", action)
        fields.addRow("Подпись", caption)
        restrictions = MultiChoice(inventory.get("roles", []), title="Роли для этой кнопки")
        fields.addRow("Доступ к кнопке", restrictions)
        restrictions.setVisible(bool(action.currentData()))
        role_label = fields.labelForField(restrictions)
        role_label.setVisible(bool(action.currentData()))
        def toggle(_, a=action, field=restrictions, text=role_label):
            field.setVisible(bool(a.currentData()))
            text.setVisible(bool(a.currentData()))
        action.currentIndexChanged.connect(toggle)
        controls.append((action, caption, restrictions))
    records = {}
    profile = getattr(getattr(window, "remote_connection", None), "address", "local")
    storage = PanelDrafts(window.directory, profile, area.guild)
    draft_id = uuid4().hex
    current = None
    baseline = None
    try:
        drafts = storage.read() if area.guild and window.owner_access() else {}
    except ValueError as error:
        status.setText(str(error))
        editor.parentWidget().setEnabled(False)
        return

    def invoke(task, done, *, loading=False):
        if area.pending:
            return
        area.pending = True
        editor.parentWidget().setEnabled(False)
        status.setText("Выполняется запрос…")

        def finished(callback, result, *, failed=False):
            area.pending = False
            editor.parentWidget().setEnabled(True)
            callback(result)
            if failed and loading and section in SECTIONS:
                new_panel(section)
                status.setText(str(result) + " Можно сохранить локальный черновик.")

        window.rc12_request("rc13-panels", task, guarded(area, lambda rows: finished(done, rows)),
                            status, on_error=guarded(area, lambda err: finished(status.setText, err, failed=True)))

    def update_preview():
        heading.setText(title.text() or "Заголовок")
        body.setText(description.toPlainText())
        buttons.setText("   ·   ".join(caption.text() or ADAPTERS[action.currentData()]
                                      for action, caption, restrictions in controls if action.currentData()))
        normalized = color.text()
        if len(normalized) == 7 and normalized.startswith("#") and all(c in "0123456789abcdefABCDEF" for c in normalized[1:]):
            heading.setStyleSheet(f"border-left: 4px solid {normalized}; padding-left: 8px;")
        else:
            heading.setStyleSheet("")

    def snapshot():
        return {"title": title.text(), "description": description.toPlainText(),
                "color": color.text(), "channel": destinations.currentData(), "roles": list(roles.selected),
                "buttons": [{"adapter": action.currentData(), "label": caption.text(),"roles":list(restrictions.selected)}
                            for action, caption, restrictions in controls]}

    def changed():
        return baseline is not None and baseline != snapshot()

    def fill(key, template=None):
        nonlocal draft_id, current, baseline
        current = key
        draft_id = key or uuid4().hex
        row = drafts.get(key) or records.get(key)
        data = row["config"] if row else (template or {})
        title.setText(data.get("title", ""))
        description.setPlainText(data.get("description", ""))
        tint = data.get("color", 0xc52d46)
        color.setText(tint if isinstance(tint, str) else f"#{tint:06X}")
        channel = data.get("channel")
        if channel and destinations.findData(channel) < 0:
            destinations.addItem(f"Недоступен · {channel}", channel)
        destinations.setCurrentIndex(max(0, destinations.findData(channel)))
        roles.selected = list(data.get("roles", []))
        roles.replace_options(inventory.get("roles", []), {})
        options = data.get("buttons", [])
        for index, (action, caption, restrictions) in enumerate(controls):
            button = options[index] if index < len(options) else {}
            action.setCurrentIndex(max(0, action.findData(button.get("adapter", ""))))
            caption.setText(button.get("label", ""))
            restrictions.selected = list(button.get("roles", []))
            restrictions.replace_options(inventory.get("roles", []), {})
        remove.setEnabled(key in records)
        forget.setEnabled(key in drafts)
        baseline = {} if template else snapshot()
        status.setText("Открыт локальный черновик." if key in drafts else "")
        update_preview()

    def populate(key):
        with QSignalBlocker(selector):
            selector.clear()
            selector.addItem("Новая панель", None)
            for identifier, row in (records | drafts).items():
                suffix = " · черновик" if identifier in drafts else ""
                selector.addItem((row["config"]["title"] or "Без названия") + suffix, identifier)
            selector.setCurrentIndex(max(0, selector.findData(key)))
        fill(selector.currentData())

    def update_draft(key, row):
        if not area.guild or not area.active or not window.owner_access():
            status.setText("Выберите доступный сервер для черновика.")
            return False
        try:
            storage.change(key, drafts.get(key), row)
        except (OSError, ValueError) as error:
            status.setText(str(error))
            return False
        if row is None:
            drafts.pop(key, None)
        else:
            drafts[key] = row
        return True

    def save_draft():
        source = drafts.get(current) or records.get(current) or {}
        row = {"id": draft_id, "revision": source.get("revision"), "config": snapshot()}
        if not update_draft(draft_id, row):
            return False
        populate(draft_id)
        status.setText("Черновик сохранён на этом компьютере. Публикация не выполнялась.")
        return True

    def choose():
        target = selector.currentData()
        if target == current:
            return
        with QSignalBlocker(selector):
            selector.setCurrentIndex(max(0, selector.findData(current)))
        if changed():
            if not window.rc12_leave_form() and changed():
                return
            area.guard(changed, save_draft)
        populate(target)

    def forget_draft():
        if current in drafts and window.confirm_dialog("Удалить черновик", "Удалить локальные изменения?"):
            if update_draft(current, None):
                populate(current)

    def rendered(rows):
        if not isinstance(rows, list) or any(not isinstance(row, dict) or not isinstance(row.get("config"), dict)
                or not {"id", "revision"} <= row.keys() for row in rows):
            status.setText("Не удалось прочитать список панелей. Проверьте ответ сервера.")
            return
        records.update({row["id"]: row for row in rows})
        populate(current)
        if section in SECTIONS:
            expected = SECTIONS[section][2]
            matching = [key for key, row in (records | drafts).items() if tuple(
                b["adapter"] for b in row["config"].get("buttons", []) if b["adapter"]) == expected]
            if len(matching) == 1:
                populate(matching[0])
            elif matching:
                status.setText("Есть несколько панелей этого раздела. Выберите нужную из списка.")
            else:
                new_panel(section)

    def publish():
        row = records.get(current)
        saved = drafts.get(current)
        if saved and saved["revision"] != (row["revision"] if row else None):
            status.setText("Опубликованная версия изменилась. Проверьте панель перед заменой черновика.")
            return
        try:
            value = color.text()
            if not value.startswith("#") or len(value) != 7:
                raise ValueError("Цвет должен иметь формат #RRGGBB.")
            data = panel_spec({"title": title.text(), "description": description.toPlainText(),
                "color": int(value[1:], 16), "channel": destinations.currentData(), "roles": list(roles.selected),
                "buttons": [{"adapter": action.currentData(), "label": caption.text() or ADAPTERS[action.currentData()],
                             "roles":list(restrictions.selected)}
                            for action, caption, restrictions in controls if action.currentData()]}, window.current_guild())
        except (TypeError, ValueError) as error:
            status.setText(str(error))
            return
        if (any(button["adapter"] in ACTIONS or button.get("roles") for button in data["buttons"])
                and getattr(window,"remote_connection",None)
                and "v42-sections" not in (getattr(window,"remote_capabilities",None) or ())):
            status.setText("Сервер не поддерживает действия v4.2. Сохраните локальный черновик.")
            return
        if (any(button["adapter"] in INBOX for button in data["buttons"])
                and getattr(window,"remote_connection",None)
                and "v42-inbox" not in (getattr(window,"remote_capabilities",None) or ())):
            status.setText("Сервер не поддерживает личные обращения. Сохраните локальный черновик.")
            return
        key = draft_id
        revision = row["revision"] if row else None

        labels = {"channel":"канал","roles":"роли","buttons":"кнопки и права","title":"заголовок",
                  "description":"описание","color":"цвет"}
        changes = [label for key,label in labels.items() if not row or row["config"].get(key)!=data[key]]
        message = f"{data['title']} · #{destinations.currentText()} ({data['channel']})"
        if row and row["config"]["channel"] != data["channel"]:
            message += "\nКанал изменён. Проверьте старую публикацию отдельно."
        if changes:
            message += "\nИзменения — " + ", ".join(changes)
        message += "\n" + ("Панель ограничена ролями." if data["roles"] else "Панель доступна читателям канала.")
        if not window.confirm_dialog("Опубликовать панель Discord", message):
            return

        def published(result):
            if (not isinstance(result, dict) or result.get("id") != key or result.get("config") != data
                    or result.get("revision") != (revision or 0) + 1 or not result.get("message")):
                status.setText("Публикация не подтверждена. Проверьте версию на сервере.")
                return
            records[key] = result
            if key in drafts and not update_draft(key, None):
                status.setText("Панель опубликована. Локальный черновик изменён или не удалён.")
                return
            populate(key)
            status.setText("Панель опубликована.")

        invoke(lambda worker, guild: worker.desktop_custom_panels(
            guild, "publish", key, revision, data), published)

    def disable():
        row = records.get(current)
        if changed() and not window.rc12_leave_form():
            return
        area.guard(changed, save_draft)
        if not row or not window.confirm_dialog("Удалить панель", "Сообщение с панелью будет удалено из Discord."):
            return
        def removed(result):
            records.pop(row["id"], None)
            populate(None)
            status.setText(result["message"])
        invoke(lambda worker, guild: worker.desktop_custom_panels(
            guild, "remove", row["id"], row["revision"]), removed)

    def new_panel(name):
        if area.pending or not area.active or not window.owner_access():
            return
        if changed() and not window.rc12_leave_form() and changed():
            return
        area.guard(changed, save_draft)
        with QSignalBlocker(selector):
            selector.setCurrentIndex(0)
        fill(None, preset(name))
        status.setText("Новая панель. Укажите канал и проверьте доступ. Публикация не выполнялась.")

    from PySide6.QtWidgets import QGridLayout
    preview.addWidget(label("Создать панель раздела", "title"))
    presets = QGridLayout()
    preview.addLayout(presets)
    for index, name in enumerate(SECTIONS):
        button = window.button(name, lambda checked=False, key=name: new_panel(key))
        button.setObjectName("sectionPreset")
        presets.addWidget(button, index//2, index%2)
    selector.currentIndexChanged.connect(choose)
    title.textChanged.connect(update_preview)
    description.textChanged.connect(update_preview)
    color.textChanged.connect(update_preview)
    for action, caption, restrictions in controls:
        action.currentIndexChanged.connect(update_preview)
        caption.textChanged.connect(update_preview)
    editor.addWidget(window.button("Сохранить черновик", save_draft))
    forget = window.button("Удалить локальный черновик", forget_draft)
    editor.addWidget(forget)
    editor.addWidget(window.button("Опубликовать или обновить", publish, True))
    remove = window.button("Удалить панель", disable)
    remove.setEnabled(False)
    editor.addWidget(remove)
    area.guard(changed, save_draft)
    populate(None)
    invoke(lambda worker, guild: worker.desktop_custom_panels(guild), rendered, loading=True)
