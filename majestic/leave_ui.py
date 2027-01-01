"""Native owner workspace for leave policy, review and panel publication."""
from PySide6.QtCore import QDate, QLocale, Qt
from PySide6.QtWidgets import (QCalendarWidget, QCheckBox, QDateEdit, QInputDialog, QLineEdit,
                               QTabBar, QVBoxLayout)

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
        days[key].setObjectName("leave-" + key)
        days[key].setAccessibleName(title)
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
        def updated(result):
            if window.job is None:
                window.rc12_reload_area()
            else:
                window.job_continuation = guarded(area, window.rc12_reload_area)
        if window.confirm_dialog("Решение по отпуску", f"{choice} · заявка №{row['id']}?"):
            invoke(lambda worker, guild: worker.desktop_leave_action(
                guild, row["id"], actions[choice], row["revision"], reason, end_date), updated)

    def submit_own():
        if area.changed and area.changed():
            return status.setText("Сначала сохраните изменения правил.")
        dialog, fields = window.form_dialog("Моя заявка на отпуск", size=(480, 370))
        from datetime import datetime
        today = QDate(datetime.now(window.zone()).date())
        first, last = QDateEdit(today), QDateEdit(today)
        for control in (first, last):
            control.setCalendarPopup(True)
            control.setMinimumDate(today)
            control.setDisplayFormat("dd.MM.yyyy")
        reason = QLineEdit(maxLength=400, placeholderText="Причина отсутствия")
        response = label("", "muted")
        duration = label("", "muted")
        fields.addRow(label("Заявка подаётся от имени подключённого владельца.", "muted"))
        fields.addRow("Первый день", first)
        fields.addRow("Последний день", last)
        fields.addRow(duration)
        fields.addRow("Причина", reason)
        fields.addRow(response)

        def validate():
            count = first.date().daysTo(last.date()) + 1
            allowed = baseline["minimum"] <= count <= baseline["maximum"]
            duration.setText((f"Дней включительно · {count}" if allowed else
                              f"Выберите от {baseline['minimum']} до {baseline['maximum']} дней") +
                             f" · {window.zone()}")
            submit.setEnabled(allowed and bool(reason.text().strip()))

        def send():
            if not area.active or area.pending:
                return
            start, end = (c.date().toString(Qt.DateFormat.ISODate) for c in (first,last))
            text = reason.text().strip()
            response.setText("Проверяем даты и отправляем…")
            area.pending = True
            dialog.setEnabled(False)

            def failed(message):
                area.pending = False
                dialog.setEnabled(True)
                response.setText(str(message))

            def submitted(receipt):
                if (not isinstance(receipt, dict) or receipt.get("state") not in ("pending", "approved")
                        or type(receipt.get("id")) is not int or type(receipt.get("days")) is not int):
                    return failed("Запись не подтверждена. Проверьте список перед повторной отправкой.")
                area.pending = False
                dialog.accept()
                window.statusBar().showMessage(f"Заявка №{receipt['id']} записана · {receipt['days']} дн.", 8000)
                if window.job is None:
                    window.rc12_reload_area()
                else:
                    window.job_continuation = guarded(area, window.rc12_reload_area)

            window.rc12_request("v42-own-leave", lambda worker, guild:
                                worker.desktop_own_leave(guild, start, end, text), submitted,
                                response, on_error=failed)

        submit = window.button("Подать заявку", send, True)
        fields.addRow(window.button("Отмена",dialog.reject), submit)
        first.dateChanged.connect(validate)
        last.dateChanged.connect(validate)
        reason.textChanged.connect(validate)
        validate()
        dialog.exec()

    def show(rows):
        from .ui import clear, horizontal
        from PySide6.QtGui import QColor, QTextCharFormat
        top = horizontal(history)
        member = QLineEdit(placeholderText="Поиск по Discord ID")
        top.addWidget(member, 1)
        top.addWidget(window.button("Моя заявка", submit_own, True))
        state = window.combo([("Все статусы", "")] + [(title, key) for key, title in STATUS.items()])
        history.addWidget(state)
        tabs = QTabBar()
        calendar = QCalendarWidget()
        calendar.setAccessibleName("Календарь отпусков")
        calendar.setLocale(QLocale("ru_RU"))
        calendar.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        calendar.setMinimumHeight(218)
        header = QTextCharFormat()
        header.setBackground(QColor("#282A42"))
        header.setForeground(QColor("#F4F4FF"))
        calendar.setHeaderTextFormat(header)
        for weekday in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):
            weekend = QTextCharFormat()
            weekend.setForeground(QColor("#D9CFFF"))
            calendar.setWeekdayTextFormat(weekday, weekend)
        calendar.setStyleSheet("""
            QCalendarWidget QAbstractItemView { selection-background-color: #5231B7; selection-color: white; }
            QCalendarWidget QToolButton { padding: 3px 8px; background: #22243A; border-radius: 4px; }
            QCalendarWidget QToolButton:hover { background: #363955; }
        """)
        tabs.addTab("Список")
        tabs.addTab("Календарь")
        history.addWidget(tabs)
        history.addWidget(calendar)
        info = label("", "muted")
        history.addWidget(info)
        results = QVBoxLayout()
        history.addLayout(results)
        colors = {"pending":"#FFC465", "scheduled":"#BDA3FF", "active":"#6FE2AC",
                  "completed":"#BBC4DF", "cancelled":"#FF9DB1", "rejected":"#FF9DB1"}
        intervals = [(row, QDate(window.local_date(row["starts"]).date()),
                       QDate(window.local_date(row["ends"]-1).date())) for row in rows]

        def render():
            clear(results)
            query = member.text().strip()
            visible = [(r,a,b) for r,a,b in intervals if query in str(r["member"])
                       and (not state.currentData() or r["status"] == state.currentData())]
            calendar.setVisible(bool(tabs.currentIndex()))
            if tabs.currentIndex():
                calendar.setDateTextFormat(QDate(), QTextCharFormat())
                month = QDate(calendar.yearShown(), calendar.monthShown(), 1)
                for day in range(month.daysInMonth()):
                    date = month.addDays(day)
                    statuses = [r["status"] for r,a,b in visible if a <= date <= b]
                    if statuses:
                        fmt = QTextCharFormat()
                        fmt.setForeground(QColor(colors[statuses[0]]))
                        fmt.setBackground(QColor("#302B49"))
                        fmt.setToolTip(", ".join(STATUS[key] for key in statuses))
                        calendar.setDateTextFormat(date, fmt)
                selected = calendar.selectedDate()
                visible = [(r,a,b) for r,a,b in visible if a <= selected <= b]
            message = f"Найдено · {len(visible)}" if visible else "Нет заявок по выбранным условиям."
            if tabs.currentIndex():
                message = calendar.selectedDate().toString("dd.MM.yyyy") + " · " + message
            if len(rows) == 50:
                message += " Показана выборка из 50 последних заявок с приоритетом ожидающих."
            info.setText(message)
            if not visible:
                return
            table = window.detail_table(("№", "Участник", "Начало", "Окончание", "Дней", "Статус"),
                [(r["id"], r["member"], a.toString("dd.MM.yy"), b.toString("dd.MM.yy"), r["days"],
                  STATUS[r["status"]]) for r,a,b in visible],
                accessible_name="Заявки на отпуск", open_row=lambda i: decisions(visible[i][0]))
            results.addWidget(table)
            detail = label("Выберите строку, чтобы посмотреть причину.", "muted")
            results.addWidget(detail)
            def select():
                if 0 <= table.currentRow() < len(visible):
                    record = visible[table.currentRow()][0]
                    detail.setText(f"Причина · {record['reason']}\nРешение · {record['decision'] or 'Ожидается'}")
            table.itemSelectionChanged.connect(select)
            table.selectRow(0)
            results.addWidget(window.button("Открыть решение", lambda:
                              decisions(visible[table.currentRow()][0]) if table.currentRow() >= 0 else None))
        member.textChanged.connect(render)
        state.currentIndexChanged.connect(render)
        tabs.currentChanged.connect(render)
        calendar.selectionChanged.connect(render)
        calendar.currentPageChanged.connect(render)
        render()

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
