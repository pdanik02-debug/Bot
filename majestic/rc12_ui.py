"""Qt panels for RC12 publication, personnel and the rank editor."""
import copy
import json
import re
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import Qt, QSignalBlocker, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox,QComboBox,QFileDialog,QFormLayout,QGridLayout,QHeaderView,QHBoxLayout,
    QLabel,QLineEdit,QListWidget,QListWidgetItem,QPushButton,QSizePolicy,QTableWidget,QTableWidgetItem,QTextEdit,
    QVBoxLayout,QWidget)

from .rank_catalog import METRICS, OPS, PERIODS, normalize_rule, rank_title
from .rc12_navigation import HEADINGS, SECTIONS
from .rc12_workspace import Columns, WorkArea, form_for, guarded
from .widgets import MultiChoice, PageSpinBox


def linked(button,url):
    if url:
        button.clicked.connect(lambda:QDesktopServices.openUrl(QUrl(url)))
    else:
        button.setEnabled(False)


def selector(window, options, current):
    picker=window.combo(options)
    if picker.findData(current)<0:
        picker.addItem(f"Недоступно · {current}",current)
    picker.setCurrentIndex(max(0,picker.findData(current)))
    picker.setEditable(True)
    picker.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    picker.completer().setFilterMode(Qt.MatchFlag.MatchContains)
    return picker


def selected(picker):
    if not picker.currentIndex()>=0 or picker.currentText()!=picker.itemText(picker.currentIndex()):
        raise ValueError("Выберите значение из списка.")
    return picker.currentData()


def replace_table(table, rows):
    table.setRowCount(len(rows))
    table.setMinimumHeight(34+max(2,min(7,len(rows)))*39)
    for row, values in enumerate(rows):
        for column,value in enumerate(values):
            item=QTableWidgetItem(str(value if value is not None else "—"))
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            item.setToolTip(item.text())
            table.setItem(row,column,item)


def table(headers):
    view=QTableWidget(0,len(headers))
    view.setHorizontalHeaderLabels(headers)
    view.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    view.verticalHeader().hide()
    view.setMinimumHeight(112)
    view.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Expanding)
    view.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    view.setAlternatingRowColors(True)
    view.verticalHeader().setDefaultSectionSize(39)
    return view


def note(message=""):
    widget=QLabel(message)
    widget.setObjectName("muted")
    widget.setWordWrap(True)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


def panel(parent,title):
    from .ui import frame, label
    widget,box=frame()
    box.addWidget(label(title,"title"))
    parent.addWidget(widget)
    return box


def actions(window,box,entries):
    container=QWidget()
    layout=QGridLayout(container)
    layout.setContentsMargins(0,0,0,0)
    for index,(name,callback) in enumerate(entries):
        layout.addWidget(window.button(name,callback,index==0),index//2,index%2)
    box.addWidget(container)


def dialog_owner(window,area):
    from .personnel_ui import open_settings
    if window.owner_access():
        open_settings(window,area)
    else:
        window.warn("Настройки доступны владельцу Cramer.")


def embed_preview(widget,data):
    fields=data.get("fields",[])
    pieces=[data.get("title",""),data.get("description",""),
            *(f"{field['name']}\n{field['value']}" for field in fields)]
    widget.setText("\n\n".join(part for part in pieces if part))
    if color:=data.get("color"):
        widget.setStyleSheet(f"border-left: 4px solid #{color:06x}; padding: 12px;")


class RC12Pages:
    def prepare_rc12_pages(self):
        self.rc12_views={}
        self.rc12_catalog_session=None
        self.rc12_compose={}
        self.rc12_drafts={}
        self.rc12_editor=None
        self.rc12_status={}
        self.rc12_form_guards=[]
        self.rc12_workspace_generation=0
        self.setup_rc12_publication()
        self.setup_rc12_personnel()
        self.setup_rc12_ranks()
        body=self.bodies["Family Hub"]
        columns=Columns(body)
        box=columns.add("Состав панели",3)
        side=columns.add("Проверка от лица участника",2)
        summary=note("Загрузите предпросмотр сохранённой панели.")
        self.rc12_hub_summary=summary
        self.rc12_hub_data=None
        hub_view=selector(self,[("Публичная карточка","public"),("Ранги и требования","ranks"),
            ("Приватные разделы","private")],"public")
        box.addWidget(hub_view)
        box.addWidget(summary)
        hub_view.currentIndexChanged.connect(lambda:self.draw_rc12_hub(hub_view.currentData()))
        side.addWidget(note("Откройте панель в Discord с ролью участника, чтобы проверить личные разделы."))
        open_panel=self.button("Открыть опубликованную панель",self.rc12_open_hub)
        open_panel.setEnabled(False)
        self.rc12_hub_open=open_panel
        side.addWidget(open_panel)
        source=panel(side,"Источник данных")
        hub_info=note("Панель использует данные выбранного сервера и сохранённые привязки.")
        source.addWidget(hub_info)
        self.rc12_hub_info=hub_info
        def show_hub(data):
            self.rc12_hub_data=data
            location=data.get("panel") or {}
            open_panel.setEnabled(bool(location.get("channel") and location.get("message")))
            channel=location.get("channel")
            hub_info.setText(f"Опубликованная панель · канал {channel}" if channel else
                             "Панель ещё не опубликована на выбранном сервере.")
            self.draw_rc12_hub(hub_view.currentData())
        self.rc12_load_hub=lambda:self.rc12_request("rc12-hub",lambda worker,g:worker.rc12_hub_preview(g),show_hub,summary)
        source.addWidget(self.button("Опубликовать / обновить",self.publish_family_hub))

        self.rc12_work_pages=frozenset(("Отпуска","Голосовые сессии","Конструктор панелей","Рабочая история","Финансовые действия","Полномочия","Автоматизация RC12",
            "Операции с данными","Приложение RC12","Анкета и панель","Профиль бота",
            "Доступ к финансам","Дисциплина и апелляции"))

    def rc12_request(self,capability,invoke,done,status=None,*,on_error=None):
        from shiboken6 import isValid
        guild=self.current_guild()
        def fail(error):
            if self.current_guild() != guild or (status is not None and not isValid(status)):
                return
            if on_error is not None:
                on_error(error)
                return
            if status is not None:
                status.setText(error)
            else:
                self.warn(error)
        if self.job is not None and on_error is not None:
            return fail("Дождитесь завершения текущей операции.")
        if not guild:
            return fail("Выберите Discord-сервер.")
        if not self.owner_access():
            return fail("Эта операция доступна владельцу Cramer.")
        if getattr(self,"remote_connection",None):
            capabilities=getattr(self,"remote_capabilities",None)
            if capability and capabilities is not None and capability not in capabilities:
                return fail("Обновите сервер для поддержки этой операции. Изменения не отправлены.")
        elif not self.worker or not self.worker.loop or not self.worker.bot:
            return fail("Подключите Discord. Изменения не отправлены.")
        def applied(result):
            if self.current_guild()==guild:
                done(result)
        self.network(lambda worker:invoke(worker,guild),applied,fail,operation="Cramer Helper RC12")

    def draw_rc12_hub(self,mode):
        data=self.rc12_hub_data
        if not data:
            return
        status=self.rc12_hub_summary
        status.setStyleSheet("")
        if mode=="public":
            embed_preview(status,data["embed"])
        elif mode=="ranks":
            lines=[]
            for rank in data["catalog"]["rows"]:
                if not rank["archived"]:
                    lines.append(rank["name"])
                    lines.extend("   • "+item["title"] for item in rank["rules"] if item.get("enabled",True))
            status.setText("\n".join(lines) or "Действующие ранги отсутствуют.")
        else:
            status.setText("Мой профиль · Повышение · Моя статистика · Мои выплаты · Мои взыскания\n"
                "Discord формирует эти разделы для открывшего их участника по данным выбранного сервера.")

    def rc12_open_hub(self):
        location=(self.rc12_hub_data or {}).get("panel") or {}
        if location.get("channel") and location.get("message"):
            QDesktopServices.openUrl(QUrl(f"https://discord.com/channels/{self.current_guild()}/{location['channel']}/{location['message']}"))

    def setup_rc12_publication(self):
        from .ui import clear,horizontal
        body=self.bodies["Создать сообщение"]
        columns=Columns(body)
        fields=columns.add("",3)
        preview_column=columns.add("",2)
        destination=form_for(panel(fields,"Назначение"))
        content=panel(fields,"Содержание")
        form=form_for(content)
        rights=panel(fields,"Права публикации")
        status=note("Загрузите каналы для выбранного сервера.")
        rights.addWidget(status)
        rights.addWidget(self.button("Настроить",lambda:self.open_rc12_route("Discord","Каналы")))
        preview=panel(preview_column,"Предпросмотр")
        channel=selector(self,[("Загрузите доступные каналы",0)],0)
        kind=self.combo([("Обычное сообщение","text"),("Оформленная карточка","embed")])
        title=QLineEdit(maxLength=256)
        message=QTextEdit()
        message.setFixedHeight(140)
        color=QLineEdit("C52D46",maxLength=7)
        media=note("Не выбрано")
        mentions=MultiChoice([],title="Уведомления при публикации",noun="роли")
        destination.addRow("Канал Discord",channel)
        destination.addRow("Тип сообщения",kind)
        for name,widget in (("Заголовок",title),
                             ("Текст",message),("Цвет HEX",color),("Изображение",media),("Уведомить",mentions)):
            form.addRow(name,widget)
        self.rc12_compose.update(channel=channel,kind=kind,title=title,message=message,color=color,mentions=mentions,media=media)
        self.rc12_compose["status"]=status
        caption=note("Канал назначения")
        caption.setObjectName("title")
        preview.addWidget(caption)
        result=note("Введите сообщение и выберите канал.")
        preview.addWidget(result)
        check=panel(preview_column,"Проверка перед отправкой")
        check.addWidget(note("Проверьте назначение и содержимое. Отправка начнётся только после подтверждения."))
        self.rc12_compose.update(caption=caption,preview=result)
        preview.addStretch()

        def mode():
            rich=kind.currentData()=="embed"
            form.setRowVisible(title,rich)
            form.setRowVisible(color,rich)
        kind.currentIndexChanged.connect(mode)
        mode()

        def load():
            previous=channel.currentData() or 0
            def loaded(data):
                with QSignalBlocker(channel):
                    channel.clear()
                    channel.addItem("Выберите канал",0)
                    for row in data["channels"]:
                        name=f"#{row['name']} · {row['id']}"
                        channel.addItem((row["category"]+" / " if row["category"] else "")+name,row["id"])
                    if previous and channel.findData(previous)<0:
                        channel.addItem(f"Недоступный канал · ID {previous}",previous)
                    channel.setCurrentIndex(max(0,channel.findData(previous)))
                mentions.replace_options(data["mentions"],{})
                status.setText(f"Доступно каналов: {len(data['channels'])}")
            self.rc12_request("rc12-publications",lambda worker,g:worker.rc12_publication_targets(g),loaded,status)

        def attach():
            path,_=QFileDialog.getOpenFileName(self,"Добавить изображение","","Изображения (*.png *.jpg *.jpeg *.gif *.webp)")
            if path:
                origin=Path(path)
                try:
                    if origin.stat().st_size>8*1024**2:
                        raise ValueError("Файл больше 8 МБ.")
                    suffix=origin.suffix.lower().replace(".jpeg",".jpg")
                    self.rc12_compose["file"]=(f"image{suffix}",origin.read_bytes())
                    media.setText(origin.name)
                except (OSError,ValueError) as error:
                    status.setText(str(error))
        def detach():
            self.rc12_compose.pop("file",None)
            media.setText("Не выбрано")

        def submit(publish=False):
            try:
                target=selected(channel)
                if not target:
                    raise ValueError("Выберите канал.")
                color_int=int(color.text().strip().removeprefix("#"),16) if kind.currentData()=="embed" else 0xc52d46
                data=dict(channel=target,kind=kind.currentData(),title=title.text(),text=message.toPlainText(),
                          color=color_int,mentions=list(mentions.selected))
                attachment=None
                if "file" in self.rc12_compose:
                    data["filename"],attachment=self.rc12_compose["file"]
                from .publications import normalize_publication
                normalize_publication(data,media=bool(attachment))
            except ValueError as error:
                status.setText(str(error))
                return
            def verified(payload):
                if payload["embed"]:
                    embed_preview(result,payload["embed"])
                else:
                    result.setStyleSheet("")
                    result.setText(payload["content"])
                caption.setText(f"Предпросмотр · #{payload['name']}")
                digest=payload["digest"]
                if self.rc12_compose.get("digest")!=digest:
                    self.rc12_compose["digest"]=digest
                    self.rc12_compose["operation"]=uuid4().hex
                if not publish:
                    status.setText("Предпросмотр получен. Сообщение ещё не отправлено.")
                    return
                guild=self.current_guild()
                if not self.confirm_dialog("Опубликовать сообщение",f"Отправить предпросмотр в #{payload['name']}?"):
                    status.setText("Предпросмотр получен. Сообщение ещё не отправлено.")
                    return
                if self.current_guild()!=guild:
                    return
                data.update(digest=digest,key=self.rc12_compose["operation"])
                def sent(row):
                    if row["state"]=="published":
                        status.setText(f"Опубликовано в #{payload['name']} · сообщение {row['message']}")
                    else:
                        status.setText("Нужна сверка Discord. Повтор использует ту же операцию.")
                self.rc12_request("rc12-publications",lambda worker,g:worker.rc12_publication(g,"send",data,file=attachment),sent,status)
            self.rc12_request("rc12-publications",lambda worker,g:worker.rc12_publication(g,"preview",data,file=attachment),verified,status)

        management=QHBoxLayout()
        for text,callback in (("Обновить каналы",load),("Изображение",attach),("Убрать изображение",detach)):
            management.addWidget(self.button(text,callback))
        content.addLayout(management)
        self.rc12_publication_preview=submit
        self.rc12_publication_load=load
        columns=Columns(self.bodies["История публикаций"])
        box=columns.add("Сообщения",3)
        details=columns.add("Публикация",2)
        side=QVBoxLayout()
        details.addLayout(side)
        query=QLineEdit(placeholderText="Заголовок или текст")
        box.addWidget(query)
        history=table(("Сообщение","Канал","Дата","Статус"))
        box.addWidget(history)
        caption_history=note("Откройте историю выбранного сервера.")
        box.addWidget(caption_history)
        state={"page":0,"rows":[],"editor":None,"selection":-1}
        self.rc12_publications_history=state
        self.rc12_publications_history_widgets=(history,query,caption_history)
        def load_history(step=0,refresh=False):
            if not close_editor():
                return
            page=0 if refresh else max(0,state["page"]+step)
            def loaded(rows):
                state.update(page=page,rows=rows[:8])
                with QSignalBlocker(history):
                    history.clearSelection()
                    history.setCurrentCell(-1,-1)
                    replace_table(history,[(item["content"]["title"] or item["content"]["text"][:60],item["channel"],
                        self.local_date(item["stamp"]).strftime("%d.%m.%Y %H:%M"),
                        {"published":"Опубликовано","missing":"Удалён в Discord","deleted":"Удалено","sending":"Ожидает сверки",
                         "changing":"Правка","deleting":"Удаление","draft":"Черновик"}.get(item["state"],item["state"])) for item in rows[:8]])
                caption_history.setText(f"Страница {page+1}" if rows else "Публикаций не найдено.")
                extra.setEnabled(len(rows)>8)
                prev.setEnabled(page>0)
                show_record()
            search=query.text().strip()
            generation=self.rc12_workspace_generation
            self.rc12_request("rc12-publications",lambda worker,g:worker.rc12_publication(g,"history",
                              dict(query=search,offset=page*8)),
                              lambda rows:loaded(rows) if self.rc12_workspace_generation==generation and close_editor() else None,
                              caption_history)
        row=horizontal(box)
        prev=self.button("Назад",lambda:load_history(-1))
        extra=self.button("Далее",lambda:load_history(1))
        prev.setEnabled(False)
        extra.setEnabled(False)
        row.addWidget(self.button("Обновить",lambda:load_history(refresh=True),True))
        row.addWidget(prev)
        row.addWidget(extra)
        query.returnPressed.connect(lambda:load_history(refresh=True))

        def select_record():
            position=history.currentRow()
            return state["rows"][position] if 0<=position<len(state["rows"]) else None

        def change(action,record,area=None,data=None):
            source=dict(id=record["id"],revision=record["revision"])
            if action=="delete" and not self.confirm_dialog("Удалить публикацию","Удалить исходное сообщение Discord?"):
                return
            if data is not None:
                source["content"]=data
            def done(saved):
                if area is not None:
                    area.changed=None
                prefix={"published":"Изменения сохранены.","deleted":"Сообщение удалено.","missing":"Исходное сообщение отсутствует."}
                caption_history.setText(prefix.get(saved["state"],"Изменение сохранено для сверки Discord."))
                load_history()
            self.rc12_request("rc12-publications",lambda worker,g:worker.rc12_publication(g,action,source),
                              guarded(area,done),caption_history)

        def close_editor():
            area=state["editor"]
            if area is not None and area.active and area.changed and area.changed():
                if not self.rc12_leave_form():
                    return False
            if area is not None:
                area.disposed=True
                state["editor"]=None
            return True

        def show_record():
            if not close_editor():
                with QSignalBlocker(history):
                    history.selectRow(state["selection"])
                return
            state["selection"]=history.currentRow()
            clear(side)
            record=select_record()
            if record is None:
                side.addWidget(note("Выберите сообщение из списка."))
                return
            data=record["content"]
            side.addWidget(note(data["title"] or "Обычное сообщение"))
            side.addWidget(note(data["text"]))
            side.addWidget(note(f"Канал · ID {record['channel']}"))
            if record["message"]:
                url=f"https://discord.com/channels/{self.current_guild()}/{record['channel']}/{record['message']}"
                side.addWidget(self.button("Открыть в Discord",lambda:QDesktopServices.openUrl(QUrl(url))))
            if record["state"]=="published":
                side.addWidget(self.button("Редактировать",lambda:edit(record)))
                side.addWidget(self.button("Удалить",lambda:change("delete",record)))

        def edit(record):
            clear(side)
            area=WorkArea(self,side)
            state["editor"]=area
            editor=form_for(area.layout_box)
            data=record["content"]
            heading=QLineEdit(data["title"],maxLength=256)
            message_edit=QTextEdit(data["text"])
            if data["kind"]=="embed":
                editor.addRow("Заголовок",heading)
            editor.addRow("Текст",message_edit)
            def save():
                change("edit",record,area,data|{"title":heading.text(),"text":message_edit.toPlainText()})
            area.guard(lambda:(heading.text(),message_edit.toPlainText())!=(data["title"],data["text"]),save)
            area.layout_box.addWidget(self.button("Сохранить правку",save,True))
            def cancel():
                area.changed=None
                show_record()
            area.layout_box.addWidget(self.button("Отменить",cancel))

        history.currentCellChanged.connect(lambda *_:show_record())
        self.rc12_publication_history_load=load_history
        self.rc12_publication_history_record=show_record

    def setup_rc12_personnel(self):
        from .ui import horizontal
        columns=Columns(self.bodies["Персонал"],breakpoint=790)
        box=columns.add("",3)
        queue_title=QLabel("Заявки на повышение",objectName="title")
        box.addWidget(queue_title)
        details=columns.add("Действия и настройки",2)
        selection=note("Выберите запись, чтобы увидеть сведения и ссылку на карточку Discord.")
        details.addWidget(selection)
        status=note("Загрузите записи выбранного сервера.")
        box.addWidget(status)
        listing=table(("Участник","Решение","Дата","Подробности"))
        box.addWidget(listing)
        controls=horizontal(box)
        state={"rows":[],"next":None,"before":None,"back":[]}
        self.rc12_personnel=state
        def select_record():
            position=listing.currentRow()
            if not 0<=position<len(state["rows"]):
                selection.setText("Выберите запись, чтобы увидеть сведения и ссылку на карточку Discord.")
                open_discord.setEnabled(False)
                return
            data=state["rows"][position]
            selection.setText("\n".join(str(value) for value in (
                data.get("nickname") or data.get("name") or f"Discord ID {data.get('member','—')}",
                data.get("state") or data.get("duty"),data.get("reason"),data.get("note"),data.get("decision")) if value))
            open_discord.setEnabled(bool(data.get("channel") and data.get("message")))

        def open_source():
            index=listing.currentRow()
            if 0<=index<len(state["rows"]):
                item=state["rows"][index]
                if item.get("channel") and item.get("message"):
                    QDesktopServices.openUrl(QUrl(f"https://discord.com/channels/{self.current_guild()}/{item['channel']}/{item['message']}"))

        open_discord=self.button("Открыть в Discord",open_source)
        open_discord.setEnabled(False)
        details.addWidget(open_discord)
        details.addWidget(self.button("Показать маршрут",lambda:self.open_rc12_route("Discord","Каналы")))
        listing.itemSelectionChanged.connect(select_record)
        def open_record():
            position=listing.currentRow()
            if position<0:
                return
            data=state["rows"][position]
            dialog,form=self.form_dialog("Карточка персонала")
            for key,title in (("member","Участник Discord"),("state","Статус"),("reason","Причина"),
                              ("note","Комментарий"),("decision","Решение"),("direction","Должность"),("rank","ID ранга")):
                if data.get(key):
                    form.addRow(title,note(str(data[key])))
            if data.get("terms"):
                terms=json.loads(data["terms"])
                form.addRow("Шаблон",note(terms["title"]))
                form.addRow("Ресурсы",note(f"{data.get('confirmed',0)} / {terms['amount']} · {terms['resource']}"))
            if data.get("message"):
                guild=self.current_guild()
                url=f"https://discord.com/channels/{guild}/{data['channel']}/{data['message']}"
                button=self.button("Открыть в Discord",lambda:None)
                linked(button,url)
                form.addRow(button)
            dialog.exec()
        labels={"Повышения":"promotions","Должности":"duties","Взыскания":"sanctions",
                "Передача ресурсов":"transfer","Апелляции":"appeal"}
        def load(before=None,history=()):
            name=self.rc12_tab
            mode=labels[name]
            queue_title.setText({"Повышения":"Заявки на повышение","Должности":"Коллеры и рекрутеры",
                                 "Взыскания":"Действующие взыскания","Передача ресурсов":"Проверка ресурсов",
                                 "Апелляции":"Апелляции"}[name])
            def done(rows):
                if self.rc12_tab not in labels or labels[self.rc12_tab]!=mode:
                    return
                state.update(rows=rows[:60],next=rows[59]["id"] if len(rows)>60 and mode!="duties" else None,
                             before=before,back=history)
                status.setText(f"Записей на странице: {len(state['rows'])}")
                if mode=="duties":
                    replace_table(listing,[(item["nickname"] or item["name"],item["duty"] or "—","—",item["rank"])
                                           for item in state["rows"]])
                else:
                    replace_table(listing,[(item["member"],item["state"],self.local_date(item["stamp"]).strftime("%d.%m.%Y"),
                                          item.get("reason") or item.get("note") or "—") for item in state["rows"]])
                next_button.setEnabled(state["next"] is not None)
                prev_button.setEnabled(bool(history))
                select_record()
            self.rc12_request("rc12-personnel",lambda worker,g:worker.rc12_personnel(g,mode,before),done,status)
        controls.addWidget(self.button("Обновить очередь",load,True))
        prev_button=self.button("Назад",lambda:load(state["back"][-1],state["back"][:-1]))
        next_button=self.button("Далее",lambda:load(state["next"],(*state["back"],state["before"])))
        for control in (prev_button,next_button):
            control.setEnabled(False)
            controls.addWidget(control)
        controls.addWidget(self.button("Подробнее",open_record))
        listing.doubleClicked.connect(lambda _:open_record())
        self.rc12_personnel_refresh=load

    def setup_rc12_ranks(self):
        self.rc12_rank_previews={}
        for page in ("Ранги","Требования"):
            is_rank=page=="Ранги"
            columns=Columns(self.bodies[page],breakpoint=810)
            box=columns.add("Ранги семьи" if is_rank else "",3)
            side=columns.add("Привязки и права" if is_rank else "Предпросмотр в Family Hub",2)
            view=table(("№","Ранг","Discord-роль","Назначение","Участники") if is_rank else
                       ("Название","Тип","Условие","Проверка","Включено"))
            if is_rank:
                view.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.ResizeToContents)
            status=note("Загрузите каталог выбранного Discord-сервера.")
            picker=self.combo([])
            if not is_rank:
                form_for(box).addRow("Целевой ранг",picker)
            box.addWidget(view)
            side.addWidget(status)
            summary=self.rc12_rank_previews[page]=note()
            side.addWidget(summary)
            side.addWidget(self.button("Полномочия руководства",lambda:self.open_rc12_route("Роли и права","Полномочия")))
            side.addWidget(self.button("Правила повышения" if is_rank else "Family Hub",
                (lambda:self.open_rc12_route("Правила семьи","Повышения")) if is_rank else
                (lambda:self.open_rc12_route("Discord","Family Hub"))))
            self.rc12_views[page]=(box,view,status,picker)
            def draw(*_,target=page):
                self.draw_rc12_catalog(target)
            picker.currentIndexChanged.connect(draw)
            def controls(target=page):
                return [("Добавить ранг" if target=="Ранги" else "Добавить условие",lambda:self.rc12_catalog_edit(target,True)),
                        ("Изменить",lambda:self.rc12_catalog_edit(target,False)),
                        ("Переместить вверх",lambda:self.rc12_catalog_move(target,-1)),
                        ("Переместить вниз",lambda:self.rc12_catalog_move(target,1)),
                        ("Удалить",lambda:self.rc12_catalog_delete(target))]
            actions(self,box,controls())
            if not is_rank:
                box.addWidget(self.button("Включить / выключить условие",self.rc12_toggle_criterion))
            side.addWidget(self.button("Обновить каталог",lambda p=page:self.rc12_load_catalog(p)))

    def rc12_toggle_criterion(self):
        try:
            rules,index=self.rc12_catalog_rows("Требования")
        except ValueError as error:
            return self.warn(str(error))
        if index>=0:
            rules[index]["enabled"]=not rules[index].get("enabled",True)
            self.draw_rc12_catalog("Требования")
            self.rc12_views["Требования"][1].selectRow(index)

    def rc12_load_catalog(self,page,*,discard=False,expected_revision=None):
        _,_,status,_=self.rc12_views[page]
        if not discard and not self.rc12_leave_form():
            return
        def loaded(data):
            if expected_revision is not None and data["revision"] < expected_revision:
                status.setText("Сервер пока не подтвердил сохранённую редакцию. Повторите загрузку.")
                return
            self.rc12_catalog_session={"source":data,"data":copy.deepcopy(data),"replacements":{},"guild":self.current_guild()}
            for name in ("Ранги","Требования"):
                self.draw_rc12_catalog(name)
            if expected_revision is not None:
                status.setText(f"Сохранение подтверждено · редакция {data['revision']}")
        self.rc12_request("rc12-ranks",lambda worker,g:worker.rc12_rank_catalog(g),loaded,status)

    def draw_rc12_catalog(self,page):
        _,view,status,selector_box=self.rc12_views[page]
        session=self.rc12_catalog_session
        if not session or session["guild"]!=self.current_guild():
            replace_table(view,[])
            self.rc12_rank_previews[page].clear()
            return
        records=[row for row in session["data"]["rows"] if not row["archived"]]
        if page=="Ранги":
            roles=dict(self.inventory.get(self.current_guild(),{}).get("roles",[]))
            initial=session["data"]["initial"]
            counts=session["data"].get("counts",{})
            replace_table(view,[(position+1,row["name"]+(" · начальный" if row["id"]==initial else ""),
                roles.get(row["role"],f"ID {row['role']}" if row["role"] else "Не выбрана"),
                "Заявка" if row["application"] else "Руководство",
                counts.get(row["role"],0) if session["data"].get("complete") else "—") for position,row in enumerate(records)])
            selected=next((row["name"] for row in records if row["id"]==initial),"Не выбран")
            self.rc12_rank_previews[page].setText(f"Действующих рангов · {len(records)}\nНачальный ранг · {selected}")
        else:
            current=selector_box.currentData()
            with QSignalBlocker(selector_box):
                selector_box.clear()
                for index,row in enumerate(records):
                    selector_box.addItem(row["name"],index)
                selector_box.setCurrentIndex(max(0,selector_box.findData(current)))
            index=selector_box.currentData()
            rules=records[index]["rules"] if index is not None else ()
            evidence_labels = {"check": "Галочка", "number": "Число", "text": "Текст"}
            table_rows = []
            for rule in rules:
                kind = rule["kind"]
                if kind == "manual":
                    criterion = evidence_labels.get(rule.get("evidence"), "Галочка")
                    verification = "Ручная"
                elif kind in ("recommend", "leader", "clear"):
                    criterion = METRICS[kind]
                    verification = "Системная"
                else:
                    criterion = f"{rule.get('operator', '≥')} {rule.get('threshold', 0)} · {PERIODS[rule.get('period', 'rank')]}"
                    verification = "Системная"
                table_rows.append((rule["title"], METRICS[kind], criterion, verification,
                                   "Да" if rule.get("enabled", True) else "Нет"))
            replace_table(view, table_rows)
            lines=[rule["title"] for rule in rules if rule.get("enabled",True)]
            self.rc12_rank_previews[page].setText("\n".join(f"• {line}" for line in lines) or "Действующих требований пока нет.")
        status.setText("Изменения ещё не сохранены" if session["data"]!=session["source"] else
                       f"Сохранённая редакция {session['source']['revision']}")

    def rc12_catalog_rows(self,page):
        session=self.rc12_catalog_session
        if not session or session["guild"]!=self.current_guild():
            raise ValueError("Сначала загрузите каталог выбранного сервера.")
        _,view,_,selector_box=self.rc12_views[page]
        rows=session["data"]["rows"]
        if page=="Ранги":
            return rows,view.currentRow()
        choice=selector_box.currentData()
        active=[row for row in rows if not row["archived"]]
        if choice is None:
            raise ValueError("Нет выбранного ранга.")
        return active[choice]["rules"],view.currentRow()

    def rc12_catalog_edit(self,page,create):
        try:
            rows,index=self.rc12_catalog_rows(page)
        except ValueError as error:
            return self.warn(str(error))
        if not create and index<0:
            return self.warn("Выберите строку.")
        if page=="Ранги":
            row={} if create else rows[index]
            dialog,form=self.form_dialog("Ранг")
            name=QLineEdit(row.get("name",""),maxLength=80)
            options=[("Не выбрана",0),*((title,role) for role,title in self.inventory.get(self.current_guild(),{}).get("roles",[]))]
            role=selector(self,options,row.get("role",0))
            application=QCheckBox("Разрешить подачу заявки",checked=row.get("application",False))
            duty=QCheckBox("Выбор должности при повышении",checked=row.get("duties",False))
            initial=QCheckBox("Начальный ранг рекрутинга",checked=not create and self.rc12_catalog_session["data"]["initial"]==row["id"])
            initial.setEnabled(not create)
            form.addRow("Название",name)
            form.addRow("Discord-роль",role)
            for field in (application,duty,initial):
                form.addRow(field)
            if not self.accept(dialog,form):
                return
            try:
                value=selected(role)
            except ValueError as error:
                return self.warn(str(error))
            data=row|dict(id=row.get("id"),name=name.text().strip(),role=value,application=application.isChecked(),
                          duties=duty.isChecked(),archived=False,rules=row.get("rules",[]))
            if initial.isChecked():
                self.rc12_catalog_session["data"]["initial"]=data["id"]
        else:
            row={} if create else rows[index]
            dialog,form=self.form_dialog("Требование к повышению")
            name=QLineEdit(row.get("title",""),maxLength=100)
            detail=QLineEdit(row.get("detail",""),maxLength=400)
            kind=selector(self,[(title,key) for key,title in METRICS.items()],row.get("kind","manual"))
            period=selector(self,[(title,key) for key,title in PERIODS.items()],row.get("period","rank"))
            operator=selector(self,[(title,key) for key,title in OPS.items()],row.get("operator",">="))
            evidence=selector(self,[("Галочка","check"),("Число","number"),("Текст","text"),("Скриншот","image"),
                                    ("Галочка + скриншот","check_image"),("Число + скриншот","number_image"),
                                    ("Текст + скриншот","text_image")],row.get("evidence","check"))
            threshold=PageSpinBox(minimum=0,maximum=100000,value=row.get("threshold",0))
            days=PageSpinBox(minimum=1,maximum=3650,value=row.get("days",30))
            enabled=QCheckBox("Использовать условие",checked=row.get("enabled",True))
            retain=QCheckBox("Сохранять выполнение до решения",checked=row.get("retain",False))
            for title,widget in (("Название",name),("Описание",detail),("Тип",kind),("Период",period),
                ("Длительность в днях",days),("Сравнение",operator),("Порог",threshold),("Ручная проверка",evidence)):
                form.addRow(title,widget)
            form.addRow(enabled)
            form.addRow(retain)
            def update_fields():
                auto=kind.currentData() not in ("manual","recommend","leader","clear")
                form.setRowVisible(period,auto)
                form.setRowVisible(days,auto and period.currentData() in ("days", "cycle", "cycle_first", "cycle_week"))
                form.setRowVisible(retain,auto and period.currentData() in ("cycle", "cycle_first", "cycle_week"))
                form.setRowVisible(operator,auto)
                form.setRowVisible(threshold,auto)
                form.setRowVisible(evidence,kind.currentData()=="manual")
            kind.currentIndexChanged.connect(update_fields)
            period.currentIndexChanged.connect(update_fields)
            update_fields()
            if not self.accept(dialog,form):
                return
            try:
                data=normalize_rule(dict(title=name.text(),detail=detail.text(),kind=selected(kind),period=selected(period),
                          days=days.value(),operator=selected(operator),threshold=threshold.value(),
                          evidence=selected(evidence),enabled=enabled.isChecked(),retain=retain.isChecked()))
            except ValueError as error:
                return self.warn(str(error))
        if create:
            index=next((i for i,item in enumerate(rows) if item.get("archived")),len(rows))
            rows.insert(index,data)
        else:
            rows[index]=data
        self.draw_rc12_catalog(page)
        self.rc12_views[page][1].selectRow(index)

    def rc12_catalog_move(self,page,amount):
        try:
            rows,index=self.rc12_catalog_rows(page)
        except ValueError as error:
            return self.warn(str(error))
        destination=index+amount
        if index<0 or not 0<=destination<len(rows) or rows[destination].get("archived"):
            return
        rows[index],rows[destination]=rows[destination],rows[index]
        self.draw_rc12_catalog(page)
        self.rc12_views[page][1].selectRow(destination)

    def rc12_catalog_delete(self,page):
        try:
            rows,index=self.rc12_catalog_rows(page)
        except ValueError as error:
            return self.warn(str(error))
        if index<0:
            return
        if page=="Ранги" and rows[index]["id"]:
            current=rows[index]["id"]
            options=[(row["name"],row["id"]) for row in rows if not row["archived"] and row["id"] and row["id"]!=current]
            dialog,form=self.form_dialog("Архивировать ранг")
            replacement=self.combo([("Без замены для пустого ранга",0),*options])
            form.addRow("Замена при назначенных ролях",replacement)
            if not self.accept(dialog,form,ok="Подготовить архивирование"):
                return
            session=self.rc12_catalog_session
            session["replacements"][str(current)]=replacement.currentData()
            if current==session["data"]["initial"]:
                if not replacement.currentData():
                    return self.warn("Укажите новый начальный ранг.")
                session["data"]["initial"]=replacement.currentData()
        elif not self.confirm_dialog("Удалить","Удалить выбранную строку из черновика?"):
            return
        del rows[index]
        self.draw_rc12_catalog(page)

    def rc12_catalog_revert(self,page):
        if self.rc12_catalog_session:
            self.rc12_catalog_session["data"]=copy.deepcopy(self.rc12_catalog_session["source"])
            self.rc12_catalog_session["replacements"].clear()
            self.draw_rc12_catalog(page)

    def rc12_catalog_save(self,page):
        session=self.rc12_catalog_session
        _,_,status,_=self.rc12_views[page]
        if not session or session["guild"]!=self.current_guild():
            return
        def refresh_saved():
            status.setText("Сервер завершил сохранение. Проверяем сохранённую редакцию…")
            self.rc12_load_catalog(page,discard=True,expected_revision=session["source"]["revision"]+1)
        if operation:=session["source"].get("pending"):
            self.rc12_request("rc12-ranks",lambda worker,g:worker.rc12_rank_resume(g,operation["operation"]),
                lambda result:refresh_saved() if result["status"]=="saved"
                else status.setText(result.get("note","Назначения ожидают сверки.")),status)
            return
        snapshot={"rows":[row for row in session["data"]["rows"] if not row["archived"]],
                  "initial":session["data"]["initial"]}
        replacements=session["replacements"].copy()
        revision=session["source"]["revision"]
        def confirm(plan):
            panel,form=self.form_dialog("Подтвердить изменения каталога")
            form.addRow(note(f"Действующих рангов: {len([item for item in plan['catalog']['rows'] if not item['archived']])}"))
            for row in plan["changes"]:
                form.addRow(note(f"{row['name']} · роль {row['remove']} → {row['add']}"))
            form.addRow(note(f"Назначений к проверке Discord: {len(plan['changes'])}"))
            if not self.accept(panel,form,ok="Сохранить"):
                self.draw_rc12_catalog(page)
                return
            operation=uuid4().hex
            status.setText("Сохраняем каталог…")
            def saved(result):
                if result["status"]=="saved":
                    refresh_saved()
                else:
                    session["source"]["pending"]=result
                    status.setText(result.get("note","Смена ролей ожидает сверки."))
            self.rc12_request("rc12-ranks",lambda worker,g:worker.rc12_rank_save(
                g,snapshot,replacements,revision,operation=operation,digest=plan["digest"]),saved,status)
        status.setText("Проверяем изменения каталога…")
        self.rc12_request("rc12-ranks",lambda worker,g:worker.rc12_rank_save(g,snapshot,replacements,revision),confirm,status)

    def rc12_change_guild(self,previous,guild):
        if previous==guild:
            return
        fields=self.rc12_compose
        if previous:
            self.rc12_drafts[previous]=dict(
                choices=[(fields["channel"].itemText(i),fields["channel"].itemData(i))
                         for i in range(fields["channel"].count())],
                channel=fields["channel"].currentData(),kind=fields["kind"].currentIndex(),
                title=fields["title"].text(),message=fields["message"].toPlainText(),
                color=fields["color"].text(),media=fields["media"].text(),
                mentions=list(fields["mentions"].selected),roles=dict(fields["mentions"].names),
                **{key:fields[key] for key in ("file","digest","operation") if key in fields})
        draft=self.rc12_drafts.get(guild,{})
        picker=fields["channel"]
        picker.clear()
        for label,key in draft.get("choices",[("Загрузите доступные каналы",0)]):
            picker.addItem(label,key)
        picker.setCurrentIndex(max(0,picker.findData(draft.get("channel",0))))
        fields["kind"].setCurrentIndex(draft.get("kind",0))
        for key,default in (("title",""),("message",""),("color","C52D46"),("media","Не выбрано")):
            fields[key].setText(draft.get(key,default))
        fields["mentions"].selected=list(draft.get("mentions",[]))
        fields["mentions"].replace_options(draft.get("roles",{}),{})
        for key in ("file","digest","operation"):
            fields.pop(key,None)
            if key in draft:
                fields[key]=draft[key]
        fields["caption"].setText("Предпросмотр Discord")
        fields["preview"].setStyleSheet("")
        fields["preview"].setText("Введите сообщение и выберите канал.")
        fields["status"].setText("Загрузите каналы для выбранного сервера.")
        history,query,caption=self.rc12_publications_history_widgets
        query.clear()
        replace_table(history,[])
        caption.setText("Откройте историю выбранного сервера.")
        self.rc12_publications_history.update(page=0,rows=[])
        self.rc12_catalog_session=None
        self.rc12_hub_data=None
        self.rc12_hub_summary.setStyleSheet("")
        self.rc12_hub_summary.setText("Загрузите предпросмотр сохранённой панели.")
        self.rc12_hub_open.setEnabled(False)
        self.rc12_hub_info.setText("Панель использует данные выбранного сервера и сохранённые привязки.")
        self.rc12_personnel["rows"]=[]
        for widget in self.bodies["Персонал"].parentWidget().findChildren(QTableWidget):
            replace_table(widget,[])
        for page in ("Ранги","Требования"):
            self.draw_rc12_catalog(page)

    def rc12_buttons(self,layout,entries):
        from .ui import clear

        clear(layout)
        for title,callback,primary in entries:
            layout.addWidget(self.button(title,callback,primary))

    def rc12_footer(self,*entries):
        self.rc12_buttons(self.rc12_footer_actions,entries)

    def rc12_route_header(self,section,tab):
        from .navigation import PARENT
        self.rc12_heading.setText(PARENT.get((section, tab), HEADINGS.get((section, tab), tab)))
        descriptions={
            "Обзор":"Состояние семьи и задачи руководства",
            "Мероприятия":"Обычные сборы, капты, календарь и история",
            "Состав семьи":"Участники семьи, роли и личные дела",
            "Рекрутинг":"Заявки, собеседования и работа рекрутеров",
        }
        self.rc12_subtitle.setText(descriptions.get(section,""))
        self.rc12_subtitle.setVisible(section in descriptions)
        self.rc12_header_actions.removeWidget(self.overview_period)
        self.overview_period.hide()
        event_actions=[("Создать сбор",self.event_form,True),
                       ("Создать капт",lambda:self.event_form({"event_type":"capt"}),False)]
        route=(section,tab)
        if section=="Мероприятия" and tab in ("Создание сбора","Создание капта","Редактирование мероприятия"):
            choices=[("К мероприятиям",lambda:self.open_rc12_route("Мероприятия"),False)]
        elif section=="Мероприятия" and tab=="Шаблоны":
            choices=[("Создать шаблон",self.template_dialog,True)]
        elif section=="Мероприятия" and tab=="Календарь":
            choices=[("Создать сбор",lambda:self.event_form(day=self.day),True)]
        elif section=="Обзор":
            choices=[("Обновить", self.refresh_overview, False), ("Создать сбор", self.event_form, True)]
        elif section=="Мероприятия":
            choices=event_actions
        elif section=="Состав семьи" and tab!="Профиль":
            choices=[("Обновить состав",self.refresh_family,True)]
        elif section=="Состав семьи":
            choices=[("К составу",lambda:self.open_rc12_route("Состав семьи","Все участники"),False)]
            if self.profile_key and self.owner_access():
                choices.append(("Изменить данные",lambda:self.family_identity_dialog(self.profile_data),True))
        elif section=="Финансы" and tab in ("Начисления","Ведомости","Обязательства"):
            choices=[("Дневные выплаты",self.capt_day_dialog,False),
                     ("Калькулятор",lambda:self.open_rc12_route("Финансы","Калькулятор"),True)]
        elif section=="Персонал" and tab!="Отпуска":
            kind="Повышения" if tab in ("Повышения","Должности") else "Взыскания и ресурсы"
            choices=[("Настроить правила",lambda:self.open_rc12_route("Правила семьи",kind),False)]
        elif section=="Рекрутинг" and tab in ("Заявки","История"):
            choices=[("Настроить анкету",lambda:self.open_rc12_route("Рекрутинг","Анкета и панель"),True)]
        elif route==("Рекрутинг","Рекрутеры"):
            choices=[("Экспорт CSV",lambda:self.export_recruiters(self.recruit_export_rows),True)]
        elif route==("Статистика","Рекрутеры"):
            choices=[("Открыть отчёт рекрутеров",lambda:self.open_rc12_route("Рекрутинг","Рекрутеры"),True)]
        elif route==("Роли и права","Ранги"):
            choices=[("Добавить ранг",lambda:self.rc12_catalog_edit("Ранги",True),True)]
        elif route==("Discord","Family Hub"):
            choices=[("Настроить ранги",lambda:self.open_rc12_route("Роли и права","Ранги"),False)]
        elif route==("Discord","Подключение"):
            choices=[("Пригласить бота",self.invite_bot,False)]
        elif route==("Публикации","Оформление"):
            choices=[("Отправить тест",self.style_test,True)]
        elif route==("Статистика","Коллеры"):
            choices=[("Экспорт CSV",self.export_callers,True)]
        elif route==("Правила семьи","Повышения"):
            choices=[("Иерархия",lambda:self.open_rc12_route("Роли и права","Ранги"),False)]
        elif route==("Публикации","История"):
            choices=[("Создать сообщение",lambda:self.open_rc12_route("Публикации"),True)]
        elif route==("Управление данными","Периоды"):
            choices=[("Начать новый период",lambda:self.select_statistics_reset("period"),True)]
        elif route==("Диагностика","Состояние"):
            choices=[("Запустить диагностику",self.run_diagnostics,True),("Экспорт отчёта",self.export_diagnostics,False)]
        elif section=="Диагностика":
            choices=[("Экспорт",self.export_logs,True)]
        elif section=="Статистика" and tab in ("Явки","Капты"):
            choices=[("Экспорт CSV",self.export_stats,True)]
        else:
            choices=[]
        panel = {"Рекрутинг":"Заявки", "Отпуска":"Отпуска", "Мероприятия":"Мероприятия",
                 "Повышения":"Повышения", "Дисциплина":"Дисциплина", "Финансы":"Финансы"}.get(PARENT.get(route))
        if panel and self.owner_access():
            choices.append(("Панель Discord",lambda:self.open_rc12_route("Discord","Конструктор",panel=panel),False))
        if self.owner_access() and route in (("Персонал","Апелляции"), ("Финансы","Ведомости")):
            from .request_ui import review_requests
            topic = "finance" if section=="Финансы" else "discipline"
            choices.append(("Обращения",lambda:review_requests(self,topic),False))
        self.rc12_buttons(self.rc12_header_actions,choices)
        if section=="Обзор":
            self.rc12_footer(("Создать капт", event_actions[1][1], False),
                             ("Подключения", lambda: self.open_rc12_route("Discord", "Подключение"), False))
            self.rc12_header_actions.insertWidget(0,self.overview_period)
            self.overview_period.show()
        if section != "Обзор":
            self.rc12_footer()
        if route==("Публикации","Оформление"):
            self.rc12_footer(("Отменить",self.style_revert,False),("Сохранить настройки",self.style_save,True))
        elif route==("Discord","Подключение"):
            self.rc12_footer(("Проверить подключение",self.run_diagnostics,True))
        elif route==("Discord","Family Hub"):
            self.rc12_footer(("К настройкам панели",lambda:self.open_rc12_route("Discord","Панели"),False),
                             ("Предпросмотр публикации",self.rc12_load_hub,True))

    def rc12_leave_form(self,destination=None):
        self.rc12_form_guards=[area for area in self.rc12_form_guards if area.active]
        if any(area.pending for area in self.rc12_form_guards):
            self.statusBar().showMessage("Дождитесь подтверждения операции.", 5000)
            return False
        area=next((area for area in self.rc12_form_guards if area.changed and area.changed()),None)
        catalog=self.rc12_catalog_session
        rank_routes={("Роли и права","Ранги"):"Ранги",("Правила семьи","Повышения"):"Требования"}
        active_page=rank_routes.get((getattr(self,"rc12_section",None),getattr(self,"rc12_tab",None)))
        catalog_dirty=(active_page and catalog and catalog["guild"]==self.current_guild()
                       and catalog["data"]!=catalog["source"] and destination not in rank_routes)
        if area is None and not catalog_dirty:
            return True
        from PySide6.QtWidgets import QMessageBox

        confirm=QMessageBox(QMessageBox.Icon.Question,"Несохранённые изменения",
                            "Сохранить изменения перед выходом?",parent=self)
        save=confirm.addButton("Сохранить",QMessageBox.ButtonRole.AcceptRole)
        discard=confirm.addButton("Отменить изменения",QMessageBox.ButtonRole.DestructiveRole)
        stay=confirm.addButton("Остаться",QMessageBox.ButtonRole.RejectRole)
        confirm.setDefaultButton(stay)
        confirm.setEscapeButton(stay)
        confirm.exec()
        if confirm.clickedButton() is save:
            if area is None:
                self.rc12_catalog_save(active_page)
            elif area.save:
                area.save()
        if confirm.clickedButton() is discard:
            if catalog_dirty:
                self.rc12_catalog_revert(active_page)
            else:
                area.changed=None
            return True
        return False

    def open_rc12_route(self,section,tab=None,*,panel=None):
        if section not in SECTIONS:
            return
        tab=tab or next(iter(SECTIONS[section]))
        target=SECTIONS[section][tab]
        if (section,tab) == (getattr(self,"rc12_section",None),getattr(self,"rc12_tab",None)):
            if any(host.active and (host.pending or (host.changed and host.changed())) for host in self.rc12_form_guards):
                return
        elif not self.rc12_leave_form((section,tab)):
            self.sync_navigation(self.rc12_section, self.rc12_tab)
            return
        if self.rc12_editor and self.stack.currentIndex()==self.rc12_event_index and target!="Редактор мероприятия":
            if not self.rc12_leave_event():
                self.sync_navigation(self.rc12_section, self.rc12_tab)
                return
        self.rc12_section,self.rc12_tab=section,tab
        self.rc12_workspace_generation+=1
        self.apply_rc12_page(target,section,tab)
        if (self.rc12_section,self.rc12_tab)!=(section,tab):
            self.refresh()
            return
        if target=="Состав семьи":
            self.family_heading.setText({"Руководство":"Руководство","Профиль":"Выберите участника для личного дела"}
                                        .get(tab,"Участники"))
            self.family_page_number=0
            if tab!="Профиль" and self.profile_key:
                self.close_profile()
        if target=="Статистика":
            with QSignalBlocker(self.stats_event_type):
                self.stats_event_type.setCurrentIndex(self.stats_event_type.findData("capt" if tab=="Капты" else "regular"))
        if target=="Рекрутинг":
            index=2 if section=="Статистика" else 1 if tab=="Рекрутеры" else 0
            with QSignalBlocker(self.recruit_tabs):
                self.recruit_tabs.setCurrentIndex(index)
                self.recruit_tabs.tabBar().hide()
            if index==0:
                with QSignalBlocker(self.recruit_filter):
                    self.recruit_filter.setCurrentIndex(self.recruit_filter.findData("done" if tab=="История" else "active"))
                self.recruit_pages["Заявки"]=0
                self.recruit_snapshot=None
        if target=="Журнал действий":
            self.log_tabs.setCurrentIndex(int(tab=="Технический журнал"))
        if target=="Создать сообщение":
            self.rc12_footer(("Проверить назначение",self.rc12_publication_preview,False),
                             ("Отправить от бота",lambda:self.rc12_publication_preview(True),True))
            if self.status=="Подключён":
                self.rc12_publication_load()
        if target=="История публикаций":
            self.rc12_publication_history_record()
            if self.status=="Подключён":
                self.rc12_publication_history_load(refresh=True)
        if target=="Каналы и права":
            for key,widget in self.rc12_route_controls.items():
                widget.setVisible(key==tab)
            self.rc12_channel_settings(tab)
        if target=="Персонал":
            self.rc12_personnel["rows"]=[]
            box=self.bodies[target]
            for widget in box.parentWidget().findChildren(QTableWidget):
                replace_table(widget,[])
            self.rc12_personnel_refresh()
        if target in ("Ранги","Требования"):
            self.draw_rc12_catalog(target)
            self.rc12_footer(("Отменить изменения",lambda:self.rc12_catalog_revert(target),False),
                             ("Проверить и сохранить",lambda:self.rc12_catalog_save(target),True))
            if not self.rc12_catalog_session and self.status=="Подключён":
                self.rc12_load_catalog(target)
        if target in self.rc12_work_pages:
            self.draw_rc12_settings(target,section,tab,panel_name=panel)
        self.refresh()

    def rc12_reload_area(self):
        self.rc12_form_guards=[]
        self.open_rc12_route(self.rc12_section,self.rc12_tab)

    def rc12_settings_sequence(self, area, groups, commit, *, before=None, complete=None):
        if self.job is not None:
            return self.channel_feedback("Дождитесь завершения текущей операции.")
        steps=[host.settings_action for host in groups
               if host.settings_action and (not commit or host.changed())]
        def proceed():
            if not area.active:
                return
            if self.job is not None:
                self.job_continuation=proceed
            elif steps:
                steps.pop(0)(commit,proceed)
            elif complete:
                complete()
        if before:
            before(proceed)
        else:
            proceed()

    def rc12_settings_actions(self, area, groups, *, check=False):
        def run(commit):
            self.rc12_settings_sequence(area,groups,commit)
        if check:
            self.rc12_header_actions.addWidget(self.button("Проверить права",lambda:run(False)))
        self.rc12_footer(("Отменить",self.rc12_reload_area,False),("Сохранить настройки",lambda:run(True),True))

    def rc12_channel_settings(self,tab):
        from .personnel_ui import open_settings
        from .ui import clear

        self.rc12_form_guards=[]
        if tab=="Приоритеты":
            hosts=[]
            for index,layout in enumerate(self.rc12_priority_columns):
                while layout.count()>1:
                    item=layout.takeAt(1)
                    if item.widget() is not None:
                        item.widget().hide()
                        item.widget().deleteLater()
                host=WorkArea(self,layout)
                host.shared_actions=True
                hosts.append(host)
                self.rank_priorities(capt=bool(index),area=host)
            self.rc12_settings_actions(hosts[0],hosts)
            return

        def cancel():
            self._channel_guild=None
            self.fill_channels()
            self.rc12_reload_area()

        self.rc12_header_actions.addWidget(self.button("Проверить права",self.check_permissions))
        self.rc12_footer(("Отменить",cancel,False),("Сохранить настройки",self.save_channels,True))
        area=WorkArea(self,self.rc12_channel_bodies[tab])
        area.hide()

        def changed():
            return (any((picker.currentData() or 0)!=self.rc12_saved_channels.get(key,0)
                        or picker.currentText()!=picker.itemText(picker.currentIndex()) for key,picker in self.channels.items())
                    or any(sorted(set(picker.selected))!=self.rc12_saved_roles.get(key,[])
                           for key,picker in self.role_pickers.items()))

        if old:=getattr(self,"rc12_channel_guard",None):
            from shiboken6 import isValid
            if isValid(old):
                old.deleteLater()
        self.rc12_channel_guard=area
        area.guard(changed,self.save_channels)
        if tab not in ("Каналы","Голосовые","Журналы"):
            return
        tail=self.rc12_channel_extras[tab]
        while tail.count()>1:
            item=tail.takeAt(1)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
        if tab=="Голосовые":
            return self.service_settings("recruitment",area=WorkArea(self,tail),section="voice")
        if tab=="Журналы":
            return open_settings(self,"logs",host=WorkArea(self,tail))
        recruitment, personnel, publication = self.rc12_channel_groups
        for group in (personnel, publication):
            while group.count()>1:
                item=group.takeAt(1)
                if item.widget() is not None:
                    item.widget().hide()
                    item.widget().deleteLater()
        guild=self.current_guild()
        if not guild:
            recruitment.addWidget(note("Выберите Discord-сервер."))
            return
        hosts={key:WorkArea(self,group) for key,group in (
            ("recruitment",recruitment),("promotion",personnel),
            ("discipline",personnel),("publication",publication),("finance",publication))}
        for host in hosts.values():
            host.shared_actions=True
        def read():
            settings=self.store.settings(guild)
            return (settings.get("recruitment",{}),settings.get("finance",{}),
                    {key:self.store.people_config(guild,key) for key in ("promotion","discipline","publication")})
        def loaded(data):
            recruitment_options,finance_options,configs=data
            self.service_settings("recruitment",(recruitment_options,()),area=hosts["recruitment"],section="channels")
            for key,config in configs.items():
                open_settings(self,key,section="channels",host=hosts[key],baseline=config)
            recruitment.addWidget(self.button("Редактор анкеты",lambda:self.open_rc12_route("Рекрутинг","Анкета и панель")))
            personnel.addWidget(self.button("Журнал персонала",lambda:self.open_rc12_route("Discord","Журналы")))
            self.service_settings("finance",(finance_options,()),area=hosts["finance"],section="channels")
            publication.addWidget(self.button("Права публикации",lambda:self.open_rc12_route("Роли и права","Полномочия")))
            def run_groups(commit):
                base_changed=commit and changed()
                if base_changed:
                    before=lambda done:self.save_channels(continuation=done)
                elif not commit:
                    before=lambda done:self.check_permissions(continuation=done)
                else:
                    before=None
                self.rc12_settings_sequence(area,hosts.values(),commit,before=before,
                    complete=(lambda:self.channel_feedback("Изменённые группы сохранены.")) if commit and not base_changed else None)

            clear(self.rc12_header_actions)
            self.rc12_header_actions.addWidget(self.button("Проверить права",lambda:run_groups(False)))
            self.rc12_footer(("Отменить",cancel,False),("Сохранить настройки",lambda:run_groups(True),True))

        self.load_dialog_data(read,guarded(area,loaded))

    def draw_rc12_settings(self,target,section,tab,*,panel_name=None):
        from .ui import clear
        from .personnel_ui import open_settings

        box=self.bodies[target]
        clear(box)
        self.rc12_form_guards=[]
        area=WorkArea(self,box)
        if target=="Рабочая история":
            from .work_journal_ui import draw_work_journal
            return draw_work_journal(self, area)
        if target=="Конструктор панелей":
            from .custom_panels_ui import draw_custom_panels
            return draw_custom_panels(self, area, section=panel_name)
        if target=="Голосовые сессии":
            from .voice_ui import draw_voice_audit
            return draw_voice_audit(self, area)
        if target=="Отпуска":
            from .leave_ui import draw_leave
            return draw_leave(self, area)
        if target=="Финансовые действия":
            builders={"Ведомости":lambda:self.finance_history_dialog(area=area),
                      "Обязательства":lambda:self.finance_obligations(area=area),
                      "Калькулятор":lambda:self.payout_calculator(area=area),
                      "Ставки каптов":lambda:self.capt_settings(area=area)}
            return builders[tab]()
        if target=="Анкета и панель":
            return self.service_settings("recruitment",area=area,section="questions")
        if target=="Доступ к финансам":
            return self.service_settings("finance",area=area)
        if target=="Профиль бота":
            return self.discord_identity(area=area)
        if target=="Дисциплина и апелляции":
            columns=Columns(area.layout_box)
            head,sub=("Правила","Процесс") if tab=="Апелляции" else ("Шаблоны взысканий","Проверяемая передача")
            form=WorkArea(self,columns.add(head,3))
            extra=columns.add(sub,2)
            destination="Апелляции" if tab=="Апелляции" else "Передача ресурсов"
            extra.addWidget(self.button("Открыть очередь",lambda:self.open_rc12_route("Персонал",destination)))
            form.shared_actions=True
            self.rc12_settings_actions(area,[form])
            return open_settings(self,"discipline",host=form,section="appeal" if tab=="Апелляции" else None)
        if target=="Полномочия":
            if tab=="Обязанности":
                columns=Columns(area.layout_box)
                box=columns.add("Коллеры и рекрутеры",3)
                notes=columns.add("Действующие должности",2)
                notes.addWidget(self.button("Открыть список",lambda:self.open_rc12_route("Персонал","Должности")))
                host=WorkArea(self,box)
                host.shared_actions=True
                self.rc12_settings_actions(area,[host])
                return open_settings(self,"promotion",host=host,section="duties")
            columns=Columns(area.layout_box,breakpoint=850)
            left=columns.add("",1)
            right=columns.add("",1)
            hosts={kind:WorkArea(self,panel(column,title)) for column,kind,title in (
                (left,"recruitment","Рекрутинг"),(left,"promotion","Повышения и должности"),
                (right,"discipline","Дисциплина"),(right,"publication","Публикации"))}
            for host in hosts.values():
                host.shared_actions=True
            self.rc12_settings_actions(area,hosts.values(),check=True)
            guild=area.guild
            if guild:
                def load():
                    return (self.store.settings(guild).get("recruitment",{}),
                            {kind:self.store.people_config(guild,kind) for kind in ("promotion","discipline","publication")})
                def show(data):
                    recruitment,config=data
                    self.service_settings("recruitment",(recruitment,()),area=hosts["recruitment"],section="roles")
                    for kind,value in config.items():
                        open_settings(self,kind,host=hosts[kind],section="permissions",baseline=value)
                self.load_dialog_data(load,guarded(area,show))
            else:
                left.addWidget(note("Выберите доступный сервер Discord."))
            right.addWidget(self.button("Владелец Cramer",self.system_owner_dialog))
            return
        if target=="Автоматизация RC12":
            return self.reminder_settings(area.layout_box,tab,area=area)
        if target=="Операции с данными":
            if tab=="Копии":
                columns=Columns(area.layout_box)
                self.backup_settings(columns.add("Автоматическое копирование",3),area=area)
                copies=columns.add("Последняя копия",2)
                copy_files=sorted((self.directory/"backups").glob("*.sqlite3"),key=lambda path:path.stat().st_mtime,reverse=True)
                copies.addWidget(note(copy_files[0].name if copy_files else "Локальной копии пока нет."))
            elif tab=="Корзина":
                self.trash_dialog(area=area)
            elif tab=="Периоды":
                self.statistics_archive(host=area)
            else:
                columns=Columns(area.layout_box)
                for mode,title,help_text,action in (
                    ("closed","Закрытые записи","Закрытая история очищается с сохранением долгов.","Проверить закрытые"),
                    ("full","Полная очистка","Аннулирование обязательств требует отдельного подтверждения.","Проверить последствия"),
                ):
                    box=columns.add(title)
                    box.addWidget(note(help_text))
                    box.addWidget(self.button(action,lambda scope=mode:self.finance_cleanup_settings(scope)))
            return
        if target=="Приложение RC12":
            from .server_api import VERSION
            if tab=="Запуск":
                return self.startup_settings(panel(area.layout_box,"Автозапуск"),area=area)
            if tab=="Интерфейс":
                columns=Columns(area.layout_box)
                appearance=columns.add("Внешний вид")
                appearance.addWidget(note("Тема · Графитовая\nЯзык · Русский\nМасштаб · системные настройки Windows"))
                navigation=columns.add("Навигация")
                navigation.addWidget(self.button("Найти настройку",self.global_search.setFocus))
                remember=QCheckBox("Запоминать размер окна")
                remember.setChecked(self.preferences.value("window/remember",True,type=bool))
                compact=QCheckBox("Свернуть боковое меню")
                compact.setChecked(self.rc12_collapsed)
                appearance.addWidget(remember)
                appearance.addWidget(compact)
                navigation.addWidget(self.button("Сбросить вид",lambda:(compact.setChecked(False),remember.setChecked(True))))
                status = note("")
                appearance.addWidget(status)
                def fields():
                    return {"window/remember": remember.isChecked(), "rc12/sidebar_collapsed": compact.isChecked()}
                baseline = fields()
                def changed():
                    return fields() != baseline
                def save():
                    from .persistence import save_preferences
                    nonlocal baseline
                    try:
                        save_preferences(self.preferences, baseline, fields())
                    except ValueError as error:
                        status.setText(str(error))
                        return
                    baseline = fields()
                    self.rc12_collapsed = compact.isChecked()
                    self.rc12_sidebar_layout()
                    status.setText("Настройки интерфейса сохранены.")
                area.guard(changed,save)
                self.rc12_footer(("Отменить",self.rc12_reload_area,False),("Сохранить настройки",save,True))
            elif tab=="Обновления":
                columns=Columns(area.layout_box)
                content=columns.add("Версия приложения")
                server=columns.add("Сервер")
                server.addWidget(note(self.remote_note.text()))
                status=note(f"Установлена версия {VERSION}")
                content.addWidget(status)
                def show(message):
                    from shiboken6 import isValid
                    if isValid(status):
                        status.setText(message)
                content.addWidget(self.button("Проверить выпуск GitHub",lambda:self.updates(show),True))
            else:
                panel(area.layout_box,"Cramer Helper").addWidget(note(f"Версия {VERSION}\nWindows · Discord · Ubuntu"))
            return

    def toggle_rc12_sidebar(self):
        from .persistence import save_preferences
        key = "rc12/sidebar_collapsed"
        try:
            save_preferences(self.preferences, {key: self.rc12_collapsed}, {key: not self.rc12_collapsed})
        except ValueError as error:
            return self.statusBar().showMessage(str(error), 8000)
        self.rc12_collapsed=not self.rc12_collapsed
        self.rc12_sidebar_layout()

    def rc12_sidebar_layout(self):
        from .rc12_navigation import icon
        from PySide6.QtCore import QSize
        if not hasattr(self,"rc12_collapsed"):
            return
        collapsed=self.rc12_collapsed or self.width()<800
        size=64 if collapsed else 182 if self.width()<1070 else 202 if self.width()<1280 else 228
        self.main_sidebar.setFixedWidth(size)
        for widget in (self.rc12_brand,self.rc12_server_hint,self.rc12_connection_label,self.rc12_owner_label):
            widget.setVisible(not collapsed)
        in_topbar=self.rc12_top_layout.indexOf(self.server)>=0
        if collapsed and not in_topbar:
            self.rc12_server_menu.removeWidget(self.server)
            self.rc12_top_layout.insertWidget(1,self.server)
            self.server.setMaximumWidth(150)
            self.server.show()
        elif not collapsed and in_topbar:
            self.rc12_top_layout.removeWidget(self.server)
            self.rc12_server_menu.insertWidget(2,self.server)
            self.server.setMaximumWidth(16777215)
            self.server.show()
        self.rc12_breadcrumb.setVisible(not collapsed or self.width()>690)
        for group,heading in self.rc12_nav_labels:
            heading.setHidden(collapsed)
        from .navigation import ICONS
        for section, item in self.rc12_nav_items.items():
            item.setText("" if collapsed else section)
            item.setIcon(icon(ICONS[section], "#FFFFFF" if item is self.nav.currentItem() else "#B9BDD4"))
            item.setToolTip(section)
            item.setSizeHint(QSize(32 if collapsed else 110,34))

    def rc12_leave_event(self):
        editor=self.rc12_editor
        if editor and editor["dirty"]():
            from PySide6.QtWidgets import QMessageBox
            dialog=QMessageBox(QMessageBox.Icon.Question,"Несохранённое мероприятие",
                               "Сохранить изменения перед выходом из редактора?",parent=self)
            save=dialog.addButton("Сохранить",QMessageBox.ButtonRole.AcceptRole)
            discard=dialog.addButton("Отбросить",QMessageBox.ButtonRole.DestructiveRole)
            stay=dialog.addButton("Остаться",QMessageBox.ButtonRole.RejectRole)
            dialog.setDefaultButton(stay)
            dialog.setEscapeButton(stay)
            dialog.exec()
            if dialog.clickedButton() is save:
                editor["save"]()
            if dialog.clickedButton() is not discard:
                return False
        if editor:
            editor["timer"].stop()
        self.rc12_editor=None
        return True

    def service_publication_settings(self):
        dialog_owner(self,"publication")

    def service_queue_routes(self):
        dialog,form=self.form_dialog("Каналы служебных очередей")
        for title,callback in (
            ("Каналы рекрутинга",lambda:self.service_settings("recruitment")),
            ("Канал заявок на повышение",lambda:dialog_owner(self,"promotion")),
            ("Каналы дисциплины",lambda:dialog_owner(self,"discipline")),
            ("Финансовый канал",lambda:self.service_settings("finance"))):
            form.addRow(self.button(title,callback))
        dialog.exec()

    def open_log_settings_rc12(self):
        dialog_owner(self,"logs")

    def trash_dialog(self,*,area=None):
        from .ui import clear
        guild=self.current_guild()
        if not guild or not self.owner_access():
            if area is not None:
                area.layout_box.addWidget(note("Выберите доступный сервер Discord."))
                return
            return self.warn("Выберите сервер и войдите как владелец.")
        def show(events):
            if area is None:
                dialog,form=self.form_dialog("Корзина мероприятий")
            else:
                dialog=None
                clear(area.layout_box)
                form=form_for(panel(area.layout_box,"Удалённые мероприятия"))
            listing=table(("Название","Дата","Организатор","Тип"))
            replace_table(listing,[(row["title"],self.local_date(row["starts"]).strftime("%d.%m.%Y %H:%M"),
                                    row["organizer_name"],"Капт" if row["event_type"]=="capt" else "Сбор") for row in events])
            form.addRow(listing)
            def done(*_):
                if dialog is not None:
                    dialog.accept()
                elif area.active:
                    self.trash_dialog(area=area)
                self.refresh()
            def run(action):
                chosen=listing.currentRow()
                if chosen<0:
                    return
                event=events[chosen]["id"]
                if action=="delete":
                    return self.history_operation(action,ids=[event],done=done)
                if self.confirm_dialog("Восстановить мероприятие","Вернуть событие и связанные данные из корзины?"):
                    self.network(lambda agent:agent.manage_trash(guild,[event],"restore"),
                                 done,self.warn,operation="Корзина")
            form.addRow(self.button("Восстановить",lambda:run("restore"),True))
            form.addRow(self.button("Удалить окончательно",lambda:run("delete")))
            if not events:
                form.addRow(note("Корзина пуста."))
            if dialog is None:
                form.addRow(self.button("Скрытые мероприятия RC11",self.delete_legacy_history))
            else:
                dialog.exec()
        self.read_for_dialog("event_cards",(guild,),{"trash":True},guarded(area,show))

    def open_rc12_event(self,data=None,*,event=None,day=None):
        from datetime import datetime,timedelta,timezone
        from PySide6.QtCore import QDate,QDateTime,QTimeZone,QTime
        from .render import event_embed,event_kind,guild_style,publication_buttons
        from .store import parse_date
        from .ui import clear,frame,label,horizontal
        from .widgets import PageDateTimeEdit
        source=dict(data or {})
        guild=source.get("guild") or self.current_guild()
        if not guild:
            return self.warn("Подключите Discord и выберите сервер.")
        if self.rc12_editor and not self.rc12_leave_event():
            return
        if not self.rc12_leave_form():
            return
        request=source.get("request") or uuid4().hex
        body=self.bodies["Редактор мероприятия"]
        clear(body)
        columns=Columns(body)
        fields=columns.add("",3)
        right=columns.add("",2)
        form=form_for(panel(fields,"Основная информация"))
        access=form_for(panel(fields,"Каналы и доступ"))
        timer_box=panel(fields,"Автоматизация")
        timers=form_for(timer_box)
        rate_box=panel(fields,"Ставки капта")
        rates=form_for(rate_box)
        preview=panel(right,"Предпросмотр Discord")
        timer_box.addWidget(self.button("Настройки автоматизации",lambda:self.open_rc12_route("Автоматизация","Мероприятия")))
        source.setdefault("event_type","regular")
        widgets=self.event_fields(form,source|{"guild":guild},access=access,timers=timers,rates=rates)
        rate_box.parentWidget().setVisible(source["event_type"]=="capt" and "capt_custom_rates" in widgets)
        start=PageDateTimeEdit()
        start.setTimeZone(QTimeZone.utc())
        start.setCalendarPopup(True)
        start.setDisplayFormat("dd.MM.yyyy HH:mm")
        zone=self.zone()
        value=datetime.fromtimestamp(source["starts"],zone) if source.get("starts") else datetime.now(zone)+timedelta(hours=1)
        if day:
            value=value.replace(year=day.year,month=day.month,day=day.day)
        def set_time(when):
            start.setDateTime(QDateTime(QDate(when.year,when.month,when.day),QTime(when.hour,when.minute),QTimeZone.utc()))
        set_time(value)
        form.insertRow(2,f"Дата и время · {zone.key}",start)
        shortcut=QHBoxLayout()
        for minutes in (5,10,15,30):
            shortcut.addWidget(self.button(f"+{minutes} мин",lambda minutes=minutes:set_time(
                (datetime.now(timezone.utc)+timedelta(minutes=minutes,seconds=59)).astimezone(zone))))
        form.insertRow(3,shortcut)
        material=QWidget()
        material_box=QVBoxLayout(material)
        material_box.setContentsMargins(12,9,12,12)
        preview.addWidget(material)
        material_box.addWidget(label("Cramer Helper · БОТ","muted"))
        sample=note()
        sample.setObjectName("title")
        details_preview=note()
        material_box.addWidget(sample)
        material_box.addWidget(details_preview)
        preview_buttons=QGridLayout()
        preview.addLayout(preview_buttons)
        shown_buttons=()
        check_box=panel(right,"Проверка перед публикацией")
        status=note("Проверьте дату, канал и доступ участников.")
        check_box.addWidget(status)
        server_box=panel(right,"Настройки сервера")
        server_box.addWidget(note(self.server.currentText()))
        server_box.addWidget(self.button("Настроить",lambda:self.open_rc12_route("Discord","Каналы")))
        settings=self.store.settings(guild)
        roster=[dict(row) for row in self.store.lineup(event)] if event else []
        original=dict(self.store.event(event,guild) or {}) if event else {}
        existing=self.store.registration(event) if event else {}
        initial=self.event_editor_state(widgets,start)
        inventory=self.inventory.get(guild,{})
        role_names=dict(inventory.get("roles",[]))
        channel_names={row[0]:row[1] for row in (*inventory.get("channels",()),*inventory.get("voice",()))}
        member_names={row["member"]:row["name"] for row in roster}
        owner=inventory.get("organizer_id",0)
        member_names.setdefault(owner,inventory.get("organizer_name") or "Организатор")

        def display(text):
            names={"@":member_names,"@&":role_names,"#":channel_names}
            def token(match):
                prefix,number=match.groups()
                found=names[prefix].get(int(number))
                return ("#" if prefix=="#" else "@")+str(found or f"ID {number}")
            return re.sub(r"<(@&|@|#)(\d+)>",token,text)

        def fields_snapshot(verify=False):
            if guild!=self.current_guild():
                raise ValueError("Сервер редактора изменился.")
            if not verify and not widgets["title"].text().strip():
                return None
            details=self.collect_fields(widgets)
            stamp=parse_date(start.dateTime().toString("dd.MM.yyyy HH:mm"),zone.key)
            details["starts"]=stamp
            if not event:
                details["request"]=request
            minutes=details["close_before"]
            details["closes"]=stamp-minutes*60 if minutes>=0 else None
            if verify:
                self.store.validate(details["title"],details["description"],stamp,details["place"],details["kind"],
                                    check_start=not event or stamp!=source.get("starts"))
                if not event and not details["channel"]:
                    raise ValueError("Выберите канал публикации.")
            return details

        def draw():
            nonlocal shown_buttons
            try:
                details=fields_snapshot()
            except ValueError:
                details=None
            if details is None:
                sample.setText("Введите название и время мероприятия.")
                details_preview.clear()
                if shown_buttons:
                    clear(preview_buttons)
                    shown_buttons=()
                return
            row={"id":event or 0,"organizer":owner,"state":"active"}|original|details
            config={"closed":False,"rc4_finish_minutes":details.get("finish_minutes",5)}|dict(existing)|details
            if details["event_type"]=="capt":
                config["display_rates"]=details.get("capt_rates",(settings["capt_rate"],settings["capt_damage_rate"]))
            kind=event_kind(row,config)
            theme=guild_style(settings,kind)
            payload=event_embed(row,config,roster,theme).to_dict()
            if payload.get("description"):
                payload["description"]=display(payload["description"])
            for field in payload.get("fields", ()):
                field["value"]=display(field["value"])
            sample.setText(payload.get("title",""))
            lines=[payload.get("description",""),*(f"{item['name']}\n{item['value']}" for item in payload.get("fields",()))]
            details_preview.setText("\n\n".join(part.replace("**","") for part in lines if part))
            material.setStyleSheet(f"border-left: 4px solid #{payload.get('color',0xc52d46):06x};")
            for child in material.findChildren(QLabel):
                child.setStyleSheet("border: none;")
            buttons=publication_buttons(kind,theme,modern=details["event_type"] if config.get("rc4_finish_minutes") else None,
                                        capture=details["event_type"]=="capt")
            captions=tuple(button[1] for button in buttons)
            if captions!=shown_buttons:
                clear(preview_buttons)
                shown_buttons=captions
                for index,caption in enumerate(captions):
                    button=self.button(caption,lambda:None)
                    button.setEnabled(False)
                    preview_buttons.addWidget(button,index//2,index%2)
        from PySide6.QtCore import QTimer
        ticker=QTimer(columns,interval=200)
        ticker.timeout.connect(draw)
        ticker.start()
        draw()

        def reset():
            if self.confirm_dialog("Сбросить черновик","Вернуть первоначальные значения формы?"):
                self.rc12_editor=None
                self.open_rc12_event(source,event=event,day=day)

        previewed = None

        def preview():
            nonlocal previewed
            previewed = None
            try:
                from copy import deepcopy
                snapshot = deepcopy(fields_snapshot(verify=True))
                draw()
            except ValueError as error:
                status.setText(str(error))
                return
            previewed = snapshot
            status.setText("Предпросмотр проверен. Сообщение не отправлено.")

        def save():
            try:
                details=fields_snapshot(verify=True)
            except ValueError as error:
                status.setText(str(error))
                return
            if not event and details != previewed:
                status.setText("Перед публикацией нажмите «Предпросмотр» и проверьте текущие данные.")
                return
            if self.status!="Подключён":
                status.setText("Discord отключён. Черновик остался в редакторе.")
                return
            target="capt" if details["event_type"]=="capt" else "public"
            if not self.confirm_dialog("Сохранить мероприятие" if event else "Опубликовать мероприятие",
                                       f"{details['title']} · {self.local_date(details['starts']):%d.%m.%Y %H:%M}"):
                return
            def done(result):
                if self.current_guild()!=guild:
                    return
                ticker.stop()
                self.rc12_editor=None
                self.open_rc12_route("Мероприятия","Капты" if target=="capt" else "Обычные сборы")
                message="Сохранено"
                if isinstance(result,dict) and result.get("pending"):
                    message="Сохранено. Публикация ожидает повторной доставки."
                self.statusBar().showMessage(message,8000)
            publish=lambda:self.network(lambda worker:worker.desktop_event(guild,details,event),done,
                                        status.setText,operation="Публикация мероприятия")
            if event or self.ready_to_publish(guild,target,publish):
                publish()

        self.rc12_editor={"guild":guild,"timer":ticker,"dirty":lambda:self.event_editor_state(widgets,start)!=initial,
                          "save":save}
        section,tab="Мероприятия","Редактирование мероприятия" if event else "Создание капта" if source.get("event_type")=="capt" else "Создание сбора"
        self.rc12_section,self.rc12_tab=section,tab
        self.apply_rc12_page("Редактор мероприятия",section,tab)
        title="Сохранить" if event else "Опубликовать капт" if source["event_type"]=="capt" else "Опубликовать сбор"
        self.rc12_footer(("Сбросить",reset,False),("Предпросмотр",preview,False),(title,save,True))

    def restore_rc12_event(self,guild,event,dialog):
        if self.confirm_dialog("Восстановить","Восстановить мероприятие из корзины на текущем сервере?"):
            self.network(lambda worker:worker.manage_trash(guild,[event],"restore"),
                         lambda _:(dialog.accept(),self.refresh()),self.warn,operation="Восстановить мероприятие")

    def copy_rc12_event(self,row,config):
        data=dict(row)|config
        for key in ("id","starts","closes","message","capt_rates","request"):
            data.pop(key,None)
        self.event_form(data)
