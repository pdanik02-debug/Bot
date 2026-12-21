"""Appearance and interactions for the four RC11 Windows settings sections."""
from datetime import datetime
from zoneinfo import ZoneInfo

from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QFrame, QFormLayout, QGridLayout, QHBoxLayout,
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


def _responsive_filter(dialog, callback):
    from PySide6.QtCore import QObject, QEvent

    class ResizeFilter(QObject):
        def eventFilter(self, obj, event):
            if event.type() in (QEvent.Type.Resize,QEvent.Type.Show):
                callback()
            return False

    event_filter=ResizeFilter(dialog)
    dialog.resize_filter=event_filter
    return event_filter


def settings_dialog(window, guild, area, inventory, baseline):
    dialog, form = window.form_dialog(TITLES[area], key=f"rc11-{area}", size=(730,655))
    dialog.setObjectName(f"rc11-{area}")
    form.addRow(text_label(f"Сервер · {inventory.get('name', guild)}   /   Настройки по серверу"))
    content_scroll=dialog.layout().takeAt(0).widget()
    header=QLabel(TITLES[area])
    header.setObjectName("title")
    dialog.layout().addWidget(header)
    content=QHBoxLayout()
    content.setContentsMargins(0,0,0,0)
    menu=QFrame()
    menu.setObjectName("card")
    menu.setMaximumWidth(162)
    nav=QVBoxLayout(menu)
    nav.addWidget(text_label("НАСТРОЙКИ"))
    for key,title in TITLES.items():
        def switch(section=key):
            if section==area:
                return
            if draft_changed() and not window.confirm_dialog("Несохранённые настройки","Отменить изменения и открыть другой раздел?"):
                return
            dialog.next_section=section
            dialog.reject()
        button=window.button(title,switch,key==area)
        nav.addWidget(button)
    nav.addStretch()
    content.addWidget(menu)
    content.addWidget(content_scroll,1)
    dialog.layout().addLayout(content,1)
    def responsive():
        menu.setVisible(dialog.width()>=650)
    dialog.installEventFilter(_responsive_filter(dialog,responsive))
    roles = list(inventory.get("roles", []))
    channels = [(row[0], "#" + row[1]) for row in inventory.get("channels", ())]
    channel_choices = [(0, "Не выбран"), *channels]
    role_choices = [(0, "Не выбрана"), *roles]
    named = LABELS[area]
    field = {}
    thresholds, ranks, templates = {}, {}, []
    if area == "logs":
        heading(form, "Журналы Discord")
        block=QWidget()
        columns=QGridLayout(block)
        columns.setContentsMargins(0,0,0,0)
        for index,key in enumerate(named):
            value = baseline["legacy"].get(key,0) if key in ("membership_log","recruitment_log") else baseline[key]
            slot=QVBoxLayout()
            slot.addWidget(text_label(named[key]))
            widget=window.combo([(label,identifier) for identifier,label in channel_choices])
            if widget.findData(value)<0:
                widget.addItem(f"Недоступно · ID {value}",value)
            widget.setCurrentIndex(widget.findData(value))
            slot.addWidget(widget)
            field[key]=widget
            columns.addLayout(slot,index//2,index%2)
        columns.setColumnStretch(0,1)
        columns.setColumnStretch(1,1)
        form.addRow(block)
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
            field["policy"]=window.combo([("Только выбранные","selected"),("Все доступные текстовые каналы","all")])
            field["policy"].setCurrentIndex(int(baseline.get("policy","selected")=="all"))
            form.addRow("Доступ к назначениям",field["policy"])
            field["destinations"] = MultiChoice(channels,baseline["destinations"],title="Выбор каналов",noun="каналы")
            form.addRow(named["destinations"], field["destinations"])
        if area == "promotion" and "catalog" not in baseline:
            heading(form, "Ранговые роли")
            mapping=QWidget()
            table=QGridLayout(mapping)
            table.setContentsMargins(0,0,0,0)
            for col,title in enumerate(("Ранг","Название","Discord-роль")):
                table.addWidget(text_label(title),0,col)
            table.setColumnStretch(2,1)
            for rank in range(1,10):
                key=str(rank)
                table.addWidget(QLabel(key),rank,0)
                table.addWidget(text_label(RANKS[rank]),rank,1)
                widget=ranks[key]=window.combo([(name,role) for role,name in role_choices])
                value=baseline["ranks"][key]
                if widget.findData(value)<0:
                    widget.addItem(f"Недоступно · ID {value}",value)
                widget.setCurrentIndex(widget.findData(value))
                table.addWidget(widget,rank,2)
            form.addRow(mapping)
        if area == "promotion":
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
        if area == "promotion" and ranks:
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
    footer=QWidget()
    footer.setObjectName("rc11-footer")
    actions=QHBoxLayout(footer)
    actions.setContentsMargins(0,0,0,0)
    actions.addStretch()
    check=window.button("Проверить",lambda:apply(False))
    cancel=window.button("Отмена",dialog.reject)
    save=window.button("Сохранить",lambda:apply(True),True)
    for button in (check,cancel,save):
        actions.addWidget(button)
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
        elif area=="promotion":
            values["ranks"]=baseline["legacy_ranks"]
            values["thresholds"]=baseline["thresholds"]
        if templates:
            values["templates"] = templates
        return values

    import copy
    initial=copy.deepcopy(data())

    def draft_changed():
        return data()!=initial

    def apply(commit):
        if guild != window.current_guild():
            message.setText("Выбран другой сервер. Откройте настройки заново.")
            return
        worker=window.worker
        if (not window.inventory.get(guild,{}).get("available")
                or not getattr(window,"remote_connection",None) and (not worker or not worker.loop or not worker.bot)):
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
            dialog=settings_dialog(window,guild,area,window.inventory.get(guild,{}),baseline)
            dialog.exec()
            if section:=getattr(dialog,"next_section",None):
                open_settings(window,section)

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
