"""Owner's private voice session journal."""
from PySide6.QtWidgets import QLineEdit, QVBoxLayout

from .rc12_workspace import form_for, guarded


def draw_voice_audit(window, area):
    from .ui import clear, label

    form = form_for(area.layout_box)
    route = QLineEdit(placeholderText="0 — отключить", maxLength=19)
    member = QLineEdit(placeholderText="Все участники", maxLength=19)
    form.addRow("ID закрытого канала журнала", route)
    form.addRow("Discord ID участника", member)
    status = label("", "muted")
    area.layout_box.addWidget(status)
    results = QVBoxLayout()
    area.layout_box.addLayout(results)

    def show(data):
        route.setText(str(data["channel"]))
        clear(results)
        items = data["rows"]
        results.addWidget(window.detail_table(
            ("Время", "Discord ID", "Из канала", "В канал", "Длительность", "Доставка"),
            [(window.local_date(row["stamp"]).strftime("%d.%m.%Y %H:%M"), row["member"],
              row["previous"] or "—", row["channel"] or "—",
              f"{row['duration']} с" if row["duration"] is not None else "Нет данных",
              {"pending": "В очереди", "uncertain": "Не подтверждена", "delivered": "Доставлено",
               "route_changed": "Канал изменён"}[row["delivery"]]) for row in items],
            accessible_name="Голосовые сессии"))
        if len(items) == 50:
            results.addWidget(window.button("Следующие записи", lambda: load(before=items[-1]["id"])))

    def identifier(text):
        if text.isascii() and text.isdecimal() and 0 <= int(text) < 2**63:
            return int(text)
        raise ValueError("Укажите корректный Discord ID.")

    def load(*, save=False, before=None):
        try:
            channel = identifier(route.text().strip()) if save else None
            actor = identifier(member.text().strip()) if member.text().strip() else None
        except ValueError as error:
            status.setText(str(error))
            return
        window.rc12_request("rc13-voice", lambda worker, guild: worker.desktop_voice_audit(
            guild, channel=channel, member=actor, before=before), guarded(area, show), status)

    area.layout_box.addWidget(window.button("Найти", load))
    area.layout_box.addWidget(window.button("Сохранить канал журнала", lambda: load(save=True), True))
    load()
