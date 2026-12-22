"""Owner's native editor for independent Discord panels."""
from uuid import uuid4

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QLineEdit, QTextEdit

from .custom_panels import ADAPTERS, panel_spec
from .rc12_workspace import Columns, form_for, guarded
from .widgets import MultiChoice


def draw_custom_panels(window, area):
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
        controls.append((action, caption))
    records = []
    draft_id = uuid4().hex

    def invoke(task, done):
        window.rc12_request("rc13-panels", task, guarded(area, done), status)

    def update_preview():
        heading.setText(title.text() or "Заголовок")
        body.setText(description.toPlainText())
        buttons.setText("   ·   ".join(caption.text() or ADAPTERS[action.currentData()]
                                      for action, caption in controls if action.currentData()))
        normalized = color.text()
        if len(normalized) == 7 and normalized.startswith("#") and all(c in "0123456789abcdefABCDEF" for c in normalized[1:]):
            heading.setStyleSheet(f"border-left: 4px solid {normalized}; padding-left: 8px;")
        else:
            heading.setStyleSheet("")

    def selected():
        index = selector.currentIndex() - 1
        return records[index] if 0 <= index < len(records) else None

    def fill():
        nonlocal draft_id
        row = selected()
        draft_id = uuid4().hex
        data = row["config"] if row else {}
        title.setText(data.get("title", ""))
        description.setPlainText(data.get("description", ""))
        color.setText(f"#{data.get('color', 0xc52d46):06X}")
        channel = data.get("channel")
        if channel and destinations.findData(channel) < 0:
            destinations.addItem(f"Недоступен · {channel}", channel)
        destinations.setCurrentIndex(max(0, destinations.findData(channel)))
        roles.selected = data.get("roles", [])
        roles.replace_options(inventory.get("roles", []), {})
        options = data.get("buttons", [])
        for index, (action, caption) in enumerate(controls):
            button = options[index] if index < len(options) else {}
            action.setCurrentIndex(max(0, action.findData(button.get("adapter", ""))))
            caption.setText(button.get("label", ""))
        remove.setEnabled(row is not None)
        update_preview()

    def load(current_id=None):
        def rendered(rows):
            records[:] = rows
            selector.blockSignals(True)
            selector.clear()
            selector.addItem("Новая панель", None)
            for row in rows:
                selector.addItem(row["config"]["title"], row["id"])
            selector.setCurrentIndex(max(0, selector.findData(current_id)))
            selector.blockSignals(False)
            fill()
        invoke(lambda worker, guild: worker.desktop_custom_panels(guild), rendered)

    def publish():
        row = selected()
        try:
            value = color.text()
            if not value.startswith("#") or len(value) != 7:
                raise ValueError("Цвет должен иметь формат #RRGGBB.")
            data = panel_spec({"title": title.text(), "description": description.toPlainText(),
                "color": int(value[1:], 16), "channel": destinations.currentData(), "roles": list(roles.selected),
                "buttons": [{"adapter": action.currentData(), "label": caption.text() or ADAPTERS[action.currentData()]}
                            for action, caption in controls if action.currentData()]}, window.current_guild())
        except (TypeError, ValueError) as error:
            status.setText(str(error))
            return
        invoke(lambda worker, guild: worker.desktop_custom_panels(
            guild, "publish", row["id"] if row else draft_id, row["revision"] if row else None, data),
            lambda saved: (status.setText("Панель опубликована."), load(saved["id"])))

    def disable():
        row = selected()
        if not row or not window.confirm_dialog("Удалить панель", "Сообщение с панелью будет удалено из Discord."):
            return
        invoke(lambda worker, guild: worker.desktop_custom_panels(guild, "remove", row["id"], row["revision"]),
               lambda result: (status.setText(result["message"]), load()))

    selector.currentIndexChanged.connect(fill)
    title.textChanged.connect(update_preview)
    description.textChanged.connect(update_preview)
    color.textChanged.connect(update_preview)
    for action, caption in controls:
        action.currentIndexChanged.connect(update_preview)
        caption.textChanged.connect(update_preview)
    editor.addWidget(window.button("Опубликовать или обновить", publish, True))
    remove = window.button("Удалить панель", disable)
    remove.setEnabled(False)
    editor.addWidget(remove)
    load()
