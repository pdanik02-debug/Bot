"""Native owner workspace for leave policy, review and panel publication."""
from PySide6.QtWidgets import QCheckBox, QInputDialog, QLineEdit

from .leave_discord import STATUS
from .rc12_workspace import Columns, form_for, guarded
from .widgets import PageSpinBox


def draw_leave(window, area):
    from .ui import label

    columns = Columns(area.layout_box)
    history = columns.add("Заявки на отпуск", 3)
    config = columns.add("Правила отпуска", 2)
    status = label("", "muted")
    config.addWidget(status)
    form = form_for(config)
    days = {key: PageSpinBox(minimum=1, maximum=365) for key in ("minimum", "maximum")}
    for title, key in (("Минимум дней", "minimum"), ("Максимум дней", "maximum")):
        form.addRow(title, days[key])
    flags = {key: QCheckBox(title) for title, key in (
        ("Требуется одобрение", "approval"), ("Пауза цикла повышения", "pause"),
        ("Исключать пропуски в отпуске", "excuse"), ("Самостоятельное продление", "extend"),
        ("Самостоятельное досрочное завершение", "early"), ("Уведомления в ЛС", "notify"),
    )}
    for widget in flags.values():
        form.addRow(widget)
    channel = QLineEdit(placeholderText="ID текстового канала Discord", maxLength=19)
    form.addRow("Панель", channel)
    role = QLineEdit(placeholderText="0 — не выдавать", maxLength=19)
    form.addRow("ID роли отпуска", role)

    def invoke(task, done=lambda _: None):
        window.rc12_request("rc13-leave", task, guarded(area, done), status)

    def publish():
        text = channel.text().strip()
        if not text.isascii() or not text.isdecimal() or not 0 < int(text) < 2**63:
            status.setText("Укажите ID текстового канала.")
            return
        invoke(lambda worker, guild: worker.desktop_publish_leave(guild, int(text)),
               lambda _: status.setText("Панель опубликована."))

    config.addWidget(window.button("Опубликовать панель", publish))
    save = window.button("Сохранить правила", lambda: save_policy(), True)
    save.setEnabled(False)
    config.addWidget(save)

    def save_policy():
        options = {key: widget.value() for key, widget in days.items()}
        options.update({key: widget.isChecked() for key, widget in flags.items()})
        role_id = role.text().strip() or "0"
        if not role_id.isascii() or not role_id.isdecimal():
            status.setText("Укажите ID роли отпуска.")
            return
        options["role"] = int(role_id)
        invoke(lambda worker, guild: worker.desktop_leave_policy(guild, options),
               lambda _: status.setText("Правила сохранены."))

    def setup(policy):
        for key, widget in days.items():
            widget.setValue(policy[key])
        for key, widget in flags.items():
            widget.setChecked(policy[key])
        channel.setText(str(policy["channel"]) if policy["channel"] else "")
        role.setText(str(policy["role"]) if policy["role"] else "")
        save.setEnabled(True)

    def decisions(row):
        if row["status"] not in ("pending", "active", "scheduled"):
            return window.warn(row["decision"] or "Заявка закрыта.")
        actions = {"Одобрить": "approve", "Отклонить": "reject"} if row["status"] == "pending" else {
            "Продлить": "extend", "Досрочно завершить": "finish",
        }
        choice, accepted = QInputDialog.getItem(window, "Решение по отпуску", row["reason"],
                                                list(actions), editable=False)
        if not accepted:
            return
        reason, accepted = QInputDialog.getText(window, "Решение по отпуску", "Причина")
        if not accepted:
            return
        end_date = None
        if actions[choice] == "extend":
            end_date, accepted = QInputDialog.getText(window, "Продление", "Последний день · ГГГГ-ММ-ДД")
            if not accepted:
                return
        invoke(lambda worker, guild: worker.desktop_leave_action(
            guild, row["id"], actions[choice], row["revision"], reason, end_date),
            lambda _: window.rc12_reload_area())

    def show(rows):
        history.addWidget(window.detail_table(
            ("№", "Участник Discord", "Начало", "Последний день", "Статус"),
            [(row["id"], row["member"], window.local_date(row["starts"]).strftime("%d.%m.%Y"),
              window.local_date(row["ends"]-1).strftime("%d.%m.%Y"), STATUS[row["status"]]) for row in rows],
            accessible_name="Заявки на отпуск", open_row=lambda index: decisions(rows[index])))

    invoke(lambda worker, guild: worker.desktop_leave_policy(guild), setup)
    invoke(lambda worker, guild: worker.desktop_leave_rows(guild), show)
