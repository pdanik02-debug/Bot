"""Appearance and interactions for the four RC11 Windows settings sections."""
from datetime import datetime
from zoneinfo import ZoneInfo

from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialogButtonBox, QFormLayout, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .personnel import PANELS, RANKS
from .widgets import MultiChoice, PageSpinBox

TITLES = {"logs": "Каналы сервиса", "promotion": "Повышения", "discipline": "Дисциплина",
          "publication": "Публикация от бота"}
LABELS = {
    "logs": {"membership_log": "Входы и выходы участников", "recruitment_log": "Решения по рекрутингу",
             "personnel_log": "Журнал персонала", "publication_log": "Журнал публикаций"},
    "promotion": {"review": "Канал заявок", "audit": "Журнал персонала", "family": "Семейная роль",
                  "caller": "Коллер", "recruiter": "Рекрут", "reviewers": "Проверка условий",
                  "recommend": "Рекомендация старшего состава", "approve": "Одобрение",
                  "leaders": "Финальное решение лидера", "duties": "Назначение обязанностей",
                  "baseline": "Подтверждение даты ранга"},
    "discipline": {"panel": "Канал панели", "review": "Проверка передачи и апелляций", "audit": "Журнал персонала",
                   "issue": "Выдавать взыскания", "remove": "Снимать взыскания", "verify": "Подтверждать передачу",
                   "appeal": "Обрабатывать апелляции"},
    "publication": {"panel": "Канал управления", "audit": "Журнал публикаций", "publish": "Публиковать",
                    "edit": "Редактировать", "delete": "Удалять", "mentions": "Разрешённые уведомления",
                    "destinations": "Разрешённые назначения"},
}


def heading(layout, text):
    label = QLabel(text)
    label.setObjectName("title")
    layout.addRow(label)


def text_label(text):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setObjectName("muted")
    return label


def spinner(value, minimum, maximum):
    box = PageSpinBox()
    box.setRange(minimum, maximum)
    box.setValue(value)
    return box


def section_field(window, form, name, options, value):
    combo = window.combo([(label, key) for key, label in options])
    if combo.findData(value)<0:
        combo.addItem(f"Недоступно · ID {value}", value)
    combo.setCurrentIndex(combo.findData(value))
    form.addRow(name, combo)
    return combo


def settings_dialog(window, guild, area, inventory, baseline):
    dialog, form = window.form_dialog(TITLES[area], key=f"rc11-{area}", size=(730,655))
    dialog.setObjectName(f"rc11-{area}")
    form.addRow(text_label(f"Сервер · {inventory.get('name', guild)}   /   Настройки по серверу"))
    roles = list(inventory.get("roles", []))
    channels = [(row[0], "#" + row[1]) for row in inventory.get("channels", ())]
    channel_choices = [(0, "Не выбран"), *channels]
    role_choices = [(0, "Не выбрана"), *roles]
    named = LABELS[area]
    field = {}
    thresholds, ranks, templates = {}, {}, []
    if area == "logs":
        heading(form, "Журналы Discord")
        for key in named:
            value = baseline["legacy"].get(key,0) if key in ("membership_log","recruitment_log") else baseline[key]
            field[key] = section_field(window, form, named[key], channel_choices, value)
        form.addRow(text_label("Проверьте права бота на просмотр и отправку. Пустое поле отключает доставку."))
    else:
        enabled = QCheckBox({"promotion": "Включить повышение", "discipline": "Включить дисциплину",
                             "publication": "Включить публикацию от бота"}[area])
        enabled.setChecked(baseline["enabled"])
        field["enabled"] = enabled
        if area == "discipline":
            row = QHBoxLayout()
            row.addWidget(enabled)
            appeals = QCheckBox("Разрешить апелляции")
            appeals.setChecked(baseline["appeals"])
            field["appeals"] = appeals
            row.addWidget(appeals)
            form.addRow(row)
        else:
            form.addRow(enabled)
        if area == "promotion":
            field["family"] = section_field(window,form,named["family"],role_choices,baseline["family"])
        for key in PANELS[area]["channels"]:
            field[key] = section_field(window,form,named[key],channel_choices,baseline[key])
        if area == "publication":
            field["destinations"] = MultiChoice(channels,baseline["destinations"],title="Выбор каналов",noun="каналы")
            form.addRow(named["destinations"], field["destinations"])
        if area == "promotion":
            heading(form, "Ранговые роли")
            for rank in range(1,10):
                key = str(rank)
                ranks[key] = section_field(window,form,f"{rank} · {RANKS[rank]}",role_choices,baseline["ranks"][key])
            heading(form, "Обязанности и права")
            for key in ("caller", "recruiter"):
                field[key] = section_field(window,form,named[key],role_choices,baseline[key])
        if area == "discipline":
            heading(form, "Шаблоны взысканий")
            templates = [dict(record) for record in baseline["templates"]]
            table = QTableWidget(len(templates),6)
            table.setHorizontalHeaderLabels(["Вид","Срок","Ресурс","Кол-во","Досрочно","Блокирует"])
            table.verticalHeader().hide()
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            table.setMinimumHeight(118)
            form.addRow(table)

            def render():
                for index,value in enumerate(templates):
                    for col, cell in enumerate((value["title"], f"{value['days']} д." if value["days"] else "Бессрочно",
                        value["resource"], str(value["amount"]), "Да" if value["early"] else "Нет",
                        "Да" if value["blocks"] else "Нет")):
                        table.setItem(index,col,QTableWidgetItem(cell))
            render()
            table.selectRow(0)

            def edit():
                index = max(0,table.currentRow())
                value = templates[index]
                editor, fields = window.form_dialog(value["title"])
                days = spinner(value["days"],0,3650)
                resource = QLineEdit(value["resource"],maxLength=80)
                amount = spinner(value["amount"],1,10**9)
                early, blocks = QCheckBox("Разрешить досрочное снятие"), QCheckBox("Блокирует повышение")
                early.setChecked(value["early"])
                blocks.setChecked(value["blocks"])
                for name, widget in (("Срок · дней (0 — бессрочно)",days),("Игровой ресурс",resource),("Количество",amount)):
                    fields.addRow(name,widget)
                fields.addRow(early)
                fields.addRow(blocks)
                if window.accept(editor,fields):
                    templates[index] = value | dict(days=days.value(),resource=resource.text(),amount=amount.value(),
                                                     early=early.isChecked(),blocks=blocks.isChecked())
                    render()
            form.addRow(window.button("Изменить шаблон",edit))
            heading(form, "Роли управления")
        for key in PANELS[area]["roles"]:
            field[key] = window.role_picker(roles, baseline[key], guild=guild)
            form.addRow(named[key],field[key])
        if area == "promotion":
            heading(form,"Порог завершённых мероприятий")
            for rank,value in baseline["thresholds"].items():
                widget = thresholds[rank] = spinner(value,1,1000)
                form.addRow(RANKS[int(rank)],widget)
            form.addRow(text_label("Отсчёт начинается с подтверждённой даты получения текущего ранга. "
                                    "Решение о пятом ранге принимает лидер."))
        if area == "publication":
            form.addRow(text_label("Упоминания @everyone и @here отключены. Разрешённые роли уведомляются "
                                    "только при явной публикации."))
    message = text_label("Изменения ещё не сохранены")
    form.addRow(message)
    footer = QDialogButtonBox()
    check = footer.addButton("Проверить",QDialogButtonBox.ButtonRole.ActionRole)
    cancel = footer.addButton("Отмена",QDialogButtonBox.ButtonRole.RejectRole)
    save = footer.addButton("Сохранить",QDialogButtonBox.ButtonRole.AcceptRole)
    save.setObjectName("primary")
    cancel.clicked.connect(dialog.reject)
    dialog.layout().addWidget(footer)

    def data():
        values = {}
        for key, widget in field.items():
            if isinstance(widget, QCheckBox):
                values[key] = widget.isChecked()
            elif isinstance(widget, MultiChoice):
                values[key] = widget.selected
            else:
                values[key] = widget.currentData() or 0
        if ranks:
            values["ranks"] = {key: selector.currentData() or 0 for key,selector in ranks.items()}
            values["thresholds"] = {key: selector.value() for key,selector in thresholds.items()}
        if templates:
            values["templates"] = templates
        return values

    def apply(commit):
        if guild != window.current_guild():
            message.setText("Выбран другой сервер. Откройте настройки заново.")
            return
        if not window.inventory.get(guild,{}).get("available"):
            message.setText("Discord недоступен. Сохранённые настройки доступны для просмотра.")
            return
        snapshot=data()
        check.setEnabled(False)
        save.setEnabled(False)
        cancel.setEnabled(False)
        dialog.allow_reject=lambda: False

        def release():
            for button in (check,cancel,save):
                button.setEnabled(True)
            dialog.allow_reject=None

        def complete(result):
            release()
            if commit:
                if area == "logs":
                    window.inventory[guild]["log_routes"]=result["legacy"]
                    window.log_route_baseline=result["legacy"]
                    window.fill_log_channels(guild,window.inventory[guild],False)
                dialog.accept()
            else:
                message.setText("Проверка прав и привязок пройдена.")

        def failed(error):
            release()
            message.setText(error)

        if area == "logs":
            action=lambda worker:worker.combined_logs(guild,snapshot,baseline,save=commit)
        else:
            action=lambda worker:worker.personnel_settings(guild,area,snapshot,baseline["revision"],save=commit)
        window.network(action,complete,failed,operation=TITLES[area])

    check.clicked.connect(lambda:apply(False))
    save.clicked.connect(lambda:apply(True))
    return dialog


def open_settings(window, area):
    guild=window.current_guild()
    if not guild:
        window.warn("Выберите Discord-сервер.")
        return

    def read():
        if area == "logs":
            return window.store.combined_log_routes(guild)
        return window.store.people_config(guild,area)

    def ready(baseline):
        if guild == window.current_guild() and baseline:
            settings_dialog(window,guild,area,window.inventory.get(guild,{}),baseline).exec()

    window.submit(read,ready,on_error=window.warn,operation=TITLES[area])


def edit_baseline(window, guild, member):
    dialog, form = window.form_dialog("Дата получения ранга")
    hint = text_label("Укажите проверенную дату получения текущего ранга в часовом поясе сервера.")
    value = QLineEdit(placeholderText="ДД.ММ.ГГГГ")
    form.addRow(hint)
    form.addRow("Дата",value)
    if window.accept(dialog,form):
        try:
            day=datetime.strptime(value.text().strip(),"%d.%m.%Y")
        except ValueError:
            return window.warn("Введите дату в формате ДД.ММ.ГГГГ.")
        zone=ZoneInfo(window.store.settings(guild)["zone"])
        window.network(lambda worker:worker.personnel_baseline(guild,member,int(day.replace(tzinfo=zone).timestamp())),
                       lambda _:window.refresh_family(),window.warn,operation="Дата получения ранга")
