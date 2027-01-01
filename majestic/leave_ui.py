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

    baseline = {}
    def invoke(task, done=lambda _: None, *, checked=False):
        if area.pending:
            return
        area.pending = True
        area.setEnabled(False)
        status.setText("Проверяем запись…" if checked else "Выполняется запрос…")

        def complete(result):
            area.pending = False
            area.setEnabled(True)
            status.clear()
            done(result)

        def failed(error):
            area.pending = False
            area.setEnabled(True)
            status.setText(("Запись не подтверждена. " if checked else "") + str(error))

        window.rc12_request("v42-checked-writes" if checked else "rc13-leave", task,
                            guarded(area, complete), status, on_error=guarded(area, failed))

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

    def values():
        options = {key: widget.value() for key, widget in days.items()}
        options.update({key: widget.isChecked() for key, widget in flags.items()})
        role_id = role.text().strip() or "0"
        if not role_id.isascii() or not role_id.isdecimal():
            return None
        options["role"] = int(role_id)
        return options

    def save_policy():
        options = values()
        if options is None:
            return status.setText("Укажите ID роли отпуска.")
        expected = dict(baseline)
        patch = {key: value for key, value in options.items() if expected[key] != value}
        if not patch:
            return status.setText("Правила не изменены. Канал применяется только при публикации.")
        def confirmed(result):
            if not isinstance(result, dict) or not expected.keys() <= result.keys() or any(
                    type(result[k]) is not type(v) for k, v in expected.items()) or any(
                    result[k] != v for k, v in patch.items()):
                return status.setText("Запись не подтверждена. Проверьте правила.")
            setup(result, initial=False)
            status.setText("Правила сохранены. Выбор канала применяется отдельно при публикации.")
        invoke(lambda worker, guild: worker.desktop_leave_policy(guild, patch, expected), confirmed, checked=True)

    def setup(policy, initial=True):
        for key, widget in days.items():
            widget.setValue(policy[key])
        for key, widget in flags.items():
            widget.setChecked(policy[key])
        if initial:
            channel.setText(str(policy["channel"]) if policy["channel"] else "")
        role.setText(str(policy["role"]) if policy["role"] else "")
        baseline.update(values())
        area.guard(lambda: values() != baseline, save_policy)
        save.setEnabled(True)

    def decisions(row):
        if row["status"] not in ("pending", "active", "scheduled"):
            return window.warn(row["decision"] or "Заявка закрыта.")
        actions = {"Одобрить": "approve", "Отклонить": "reject"} if row["status"] == "pending" else {
            "Продлить": "extend", "Досрочно завершить": "finish",
        }
        if area.changed and area.changed():
            status.setText("Сначала сохраните правила или обновите их перед решением по заявке.")
            return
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

    async def read(worker, guild):
        policy = await worker.desktop_leave_policy(guild)
        rows = await worker.desktop_leave_rows(guild)
        return policy, rows

    def loaded(result):
        policy, rows = result
        setup(policy)
        show(rows)

    config.addWidget(window.button("Обновить правила и заявки", lambda:
                     window.rc12_leave_form() and window.rc12_reload_area()))
    invoke(read, loaded)
