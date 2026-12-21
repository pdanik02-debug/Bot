"""Qt panels for RC12 publication, personnel and the rank editor."""
import copy
import json
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import Qt, QSignalBlocker, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox,QComboBox,QFileDialog,QFormLayout,QGridLayout,QHeaderView,QHBoxLayout,
    QLabel,QLineEdit,QListWidget,QListWidgetItem,QPushButton,QSizePolicy,QTableWidget,QTableWidgetItem,QTextEdit,
    QVBoxLayout,QWidget)

from .rank_catalog import METRICS, OPS, PERIODS, rank_title
from .rc12_navigation import SECTIONS, INDEX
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
    for row, values in enumerate(rows):
        for column,value in enumerate(values):
            item=QTableWidgetItem(str(value if value is not None else "—"))
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            table.setItem(row,column,item)


def table(headers):
    view=QTableWidget(0,len(headers))
    view.setHorizontalHeaderLabels(headers)
    view.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    view.verticalHeader().hide()
    view.setMinimumHeight(240)
    view.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Expanding)
    view.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    view.setAlternatingRowColors(True)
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
        self.setup_rc12_publication()
        self.setup_rc12_personnel()
        self.setup_rc12_ranks()
        body=self.bodies["Family Hub"]
        box=panel(body,"Панель Discord")
        summary=note("Загрузите сохранённую панель с сервера.")
        self.rc12_hub_summary=summary
        self.rc12_hub_data=None
        hub_view=selector(self,[("Публичная карточка","public"),("Ранги и требования","ranks"),
            ("Приватные разделы","private")],"public")
        box.addWidget(hub_view)
        box.addWidget(summary)
        hub_view.currentIndexChanged.connect(lambda:self.draw_rc12_hub(hub_view.currentData()))
        def show_hub(data):
            self.rc12_hub_data=data
            self.draw_rc12_hub(hub_view.currentData())
        actions(self,box,[("Загрузить предпросмотр",lambda:self.rc12_request("rc12-hub",
                    lambda worker,g:worker.rc12_hub_preview(g),show_hub,summary)),
            ("Опубликовать / обновить",self.publish_family_hub),
            ("Назначить канал",lambda:self.open_rc12_route("Discord","Панели"))])

        build={
            "Анкета и панель":[("Анкета, панель и предпросмотр",lambda:self.service_settings("recruitment")),
                               ("Сохранённые заявки",lambda:self.open_rc12_route("Рекрутинг","Заявки"))],
            "Профиль бота":[("Имя и аватар Discord",self.discord_identity),("Подключение",lambda:self.go("Подключения"))],
            "Доступ к финансам":[("Права финансовых операций",lambda:self.service_settings("finance")),
                                  ("Финансовые ведомости",lambda:self.open_rc12_route("Финансы","Ведомости"))],
            "Дисциплина и апелляции":[("Настроить шаблоны, сроки и права",lambda:dialog_owner(self,"discipline")),
                                     ("Открыть рабочую очередь",lambda:self.open_rc12_route("Персонал","Взыскания"))],
        }
        for page,methods in build.items():
            actions(self,panel(self.bodies[page],page),methods)
        for page in ("Финансовые действия","Полномочия","Автоматизация RC12","Операции с данными","Приложение RC12"):
            self.rc12_views[page]=self.bodies[page]

    def rc12_request(self,capability,invoke,done,status=None):
        guild=self.current_guild()
        def fail(error):
            if status is not None:
                status.setText(error)
            else:
                self.warn(error)
        if not guild:
            return fail("Выберите Discord-сервер.")
        if not self.owner_access():
            return fail("Эта операция доступна владельцу Cramer.")
        if getattr(self,"remote_connection",None):
            capabilities=getattr(self,"remote_capabilities",None)
            if capability and capabilities is not None and capability not in capabilities:
                return fail("Функция требует Cramer Helper Server 4.1.0-rc.12. Черновик сохранён.")
        elif not self.worker or not self.worker.loop or not self.worker.bot:
            return fail("Подключите Discord. Черновик сохранён.")
        def applied(result):
            if self.current_guild()==guild:
                done(result)
        self.network(lambda worker:invoke(worker,guild),applied,fail,operation="Cramer Helper RC12")

    def draw_rc12_hub(self,mode):
        data=self.rc12_hub_data
        if not data:
            return
        status=self.rc12_hub_summary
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

    def setup_rc12_publication(self):
        from .ui import frame,horizontal
        body=self.bodies["Создать сообщение"]
        split=horizontal(body)
        left,fields=frame()
        right,preview=frame()
        split.addWidget(left,3)
        split.addWidget(right,2)
        self.rc12_publication_split=split
        form=QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        fields.addLayout(form)
        channel=selector(self,[("Загрузите доступные каналы",0)],0)
        kind=self.combo([("Обычное сообщение","text"),("Оформленная карточка","embed")])
        title=QLineEdit(maxLength=256)
        message=QTextEdit()
        message.setFixedHeight(140)
        color=QLineEdit("C52D46",maxLength=7)
        media=note("Не выбрано")
        mentions=MultiChoice([],title="Уведомления при публикации",noun="роли")
        for name,widget in (("Канал публикации",channel),("Тип сообщения",kind),("Заголовок",title),
                             ("Текст",message),("Цвет HEX",color),("Изображение",media),("Уведомить",mentions)):
            form.addRow(name,widget)
        self.rc12_compose.update(channel=channel,kind=kind,title=title,message=message,color=color,mentions=mentions,media=media)
        status=note("Загрузите каналы для выбранного сервера.")
        self.rc12_compose["status"]=status
        caption=note("Предпросмотр Discord")
        caption.setObjectName("title")
        preview.addWidget(caption)
        result=note("Введите сообщение и выберите канал.")
        preview.addWidget(result)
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
        fields.addLayout(management)
        fields.addWidget(status)
        controls=QHBoxLayout()
        controls.addStretch()
        controls.addWidget(self.button("Предпросмотр",submit))
        controls.addWidget(self.button("Опубликовать",lambda:submit(True),True))
        fields.addLayout(controls)
        box=panel(self.bodies["История публикаций"],"История публикаций Discord")
        query=QLineEdit(placeholderText="Заголовок или текст")
        box.addWidget(query)
        history=table(("Сообщение","Канал","Дата","Статус"))
        box.addWidget(history)
        caption_history=note("Откройте историю выбранного сервера.")
        box.addWidget(caption_history)
        state={"page":0,"rows":[]}
        self.rc12_publications_history=state
        self.rc12_publications_history_widgets=(history,query,caption_history)
        def load_history(step=0,refresh=False):
            page=0 if refresh else max(0,state["page"]+step)
            def loaded(rows):
                state.update(page=page,rows=rows[:8])
                replace_table(history,[(item["content"]["title"] or item["content"]["text"][:60],item["channel"],
                    self.local_date(item["stamp"]).strftime("%d.%m.%Y %H:%M"),
                    {"published":"Опубликовано","missing":"Удалён в Discord","deleted":"Удалено","sending":"Ожидает сверки",
                     "changing":"Правка","deleting":"Удаление","draft":"Черновик"}.get(item["state"],item["state"])) for item in rows[:8]])
                caption_history.setText(f"Страница {page+1}" if rows else "Публикаций не найдено.")
                extra.setEnabled(len(rows)>8)
                prev.setEnabled(page>0)
            self.rc12_request("rc12-publications",lambda worker,g:worker.rc12_publication(g,"history",
                              dict(query=query.text().strip(),offset=page*8)),loaded,caption_history)
        row=horizontal(box)
        prev=self.button("Назад",lambda:load_history(-1))
        extra=self.button("Далее",lambda:load_history(1))
        prev.setEnabled(False)
        extra.setEnabled(False)
        row.addWidget(self.button("Обновить",lambda:load_history(refresh=True),True))
        row.addWidget(prev)
        row.addWidget(extra)
        query.returnPressed.connect(lambda:load_history(refresh=True))
        def choose(action):
            position=history.currentRow()
            if position<0:
                return caption_history.setText("Выберите публикацию.")
            record=state["rows"][position]
            guild=self.current_guild()
            source=dict(id=record["id"],revision=record["revision"])
            if action=="delete":
                if not self.confirm_dialog("Удалить публикацию","Удалить исходное сообщение Discord?"):
                    return
            elif action=="edit":
                dialog,editor=self.form_dialog("Редактировать публикацию")
                data=record["content"]
                heading=QLineEdit(data["title"],maxLength=256)
                text=QTextEdit(data["text"])
                if data["kind"]=="embed":
                    editor.addRow("Заголовок",heading)
                editor.addRow("Текст",text)
                if not self.accept(dialog,editor):
                    return
                source["content"]=data|{"title":heading.text(),"text":text.toPlainText()}
            else:
                if record["message"]:
                    QDesktopServices.openUrl(QUrl(f"https://discord.com/channels/{self.current_guild()}/{record['channel']}/{record['message']}"))
                return
            if self.current_guild()!=guild:
                return
            def done(saved):
                prefix={"published":"Изменения сохранены.","deleted":"Сообщение удалено.","missing":"Исходное сообщение отсутствует."}
                caption_history.setText(prefix.get(saved["state"],"Изменение сохранено для сверки Discord."))
                load_history()
            self.rc12_request("rc12-publications",lambda worker,g:worker.rc12_publication(g,action,source),done,caption_history)
        actions(self,box,[("Открыть в Discord",lambda:choose("open")),("Редактировать",lambda:choose("edit")),
                          ("Удалить",lambda:choose("delete"))])

    def setup_rc12_personnel(self):
        from .ui import horizontal
        box=panel(self.bodies["Персонал"],"Рабочая очередь")
        status=note("Загрузите записи выбранного сервера.")
        box.addWidget(status)
        listing=table(("Участник","Решение","Дата","Подробности"))
        box.addWidget(listing)
        controls=horizontal(box)
        state={"rows":[],"next":None,"before":None,"back":[]}
        self.rc12_personnel=state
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
            mode=labels[self.rc12_tab]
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
            self.rc12_request("rc12-personnel",lambda worker,g:worker.rc12_personnel(g,mode,before),done,status)
        controls.addWidget(self.button("Обновить очередь",load,True))
        prev_button=self.button("Назад",lambda:load(state["back"][-1],state["back"][:-1]))
        next_button=self.button("Далее",lambda:load(state["next"],(*state["back"],state["before"])))
        for control in (prev_button,next_button):
            control.setEnabled(False)
            controls.addWidget(control)
        controls.addWidget(self.button("Карточка",open_record))
        listing.doubleClicked.connect(lambda _:open_record())
        self.rc12_personnel_refresh=load

    def setup_rc12_ranks(self):
        for page in ("Ранги","Требования"):
            box=panel(self.bodies[page],page)
            view=table(("Ранг","Роль","Назначение","Требования") if page=="Ранги" else
                       ("Название","Тип","Условие","Проверка","Включено"))
            status=note("Загрузите каталог выбранного Discord-сервера.")
            picker=self.combo([])
            if page=="Требования":
                box.addWidget(picker)
            box.addWidget(view)
            box.addWidget(status)
            self.rc12_views[page]=(box,view,status,picker)
            def draw(*_,target=page):
                self.draw_rc12_catalog(target)
            picker.currentIndexChanged.connect(draw)
            def controls(target=page):
                return [("Загрузить",lambda:self.rc12_load_catalog(target)),("Добавить",lambda:self.rc12_catalog_edit(target,True)),
                        ("Редактировать",lambda:self.rc12_catalog_edit(target,False)),
                        ("Переместить вверх",lambda:self.rc12_catalog_move(target,-1)),
                        ("Переместить вниз",lambda:self.rc12_catalog_move(target,1)),
                        ("Удалить",lambda:self.rc12_catalog_delete(target)),
                        ("Сохранить",lambda:self.rc12_catalog_save(target)),
                        ("Отмена",lambda:self.rc12_catalog_revert(target))]
            actions(self,box,controls())

    def rc12_load_catalog(self,page):
        _,_,status,_=self.rc12_views[page]
        def loaded(data):
            self.rc12_catalog_session={"source":data,"data":copy.deepcopy(data),"replacements":{},"guild":self.current_guild()}
            for name in ("Ранги","Требования"):
                self.draw_rc12_catalog(name)
        self.rc12_request("rc12-ranks",lambda worker,g:worker.rc12_rank_catalog(g),loaded,status)

    def draw_rc12_catalog(self,page):
        _,view,status,selector_box=self.rc12_views[page]
        session=self.rc12_catalog_session
        if not session or session["guild"]!=self.current_guild():
            replace_table(view,[])
            return
        records=[row for row in session["data"]["rows"] if not row["archived"]]
        if page=="Ранги":
            roles=dict(self.inventory.get(self.current_guild(),{}).get("roles",[]))
            initial=session["data"]["initial"]
            counts=session["data"].get("counts",{})
            replace_table(view,[(row["name"]+(" · начальный" if row["id"]==initial else ""),
                roles.get(row["role"],f"ID {row['role']}" if row["role"] else "Не выбрана"),
                "Заявка" if row["application"] else "Руководство",len(row["rules"])) for row in records])
            for position,row in enumerate(records):
                if session["data"].get("complete"):
                    view.item(position,1).setToolTip(f"С такой ролью: {counts.get(row['role'],0)}")
        else:
            current=selector_box.currentData()
            with QSignalBlocker(selector_box):
                selector_box.clear()
                for index,row in enumerate(records):
                    selector_box.addItem(row["name"],index)
                selector_box.setCurrentIndex(max(0,selector_box.findData(current)))
            index=selector_box.currentData()
            rules=records[index]["rules"] if index is not None else ()
            replace_table(view,[(rule["title"],METRICS[rule["kind"]],
                f"{rule.get('operator','≥')} {rule.get('threshold',0)} · {PERIODS[rule.get('period','rank')]}",
                {"check":"Галочка","number":"Число","text":"Текст"}.get(rule.get("evidence"),"Системная"),
                "Да" if rule.get("enabled",True) else "Нет") for rule in rules])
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
            evidence=selector(self,[("Галочка","check"),("Число","number"),("Текст","text")],row.get("evidence","check"))
            threshold=PageSpinBox(minimum=0,maximum=100000,value=row.get("threshold",0))
            days=PageSpinBox(minimum=1,maximum=3650,value=row.get("days",30))
            enabled=QCheckBox("Использовать условие",checked=row.get("enabled",True))
            for title,widget in (("Название",name),("Описание",detail),("Тип",kind),("Период",period),
                ("Последние дни",days),("Сравнение",operator),("Порог",threshold),("Ручная проверка",evidence)):
                form.addRow(title,widget)
            form.addRow(enabled)
            if not self.accept(dialog,form):
                return
            try:
                data=dict(title=name.text(),detail=detail.text(),kind=selected(kind),period=selected(period),
                          days=days.value(),operator=selected(operator),threshold=threshold.value(),
                          evidence=selected(evidence),enabled=enabled.isChecked())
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
        if operation:=session["source"].get("pending"):
            self.rc12_request("rc12-ranks",lambda worker,g:worker.rc12_rank_resume(g,operation["operation"]),
                lambda result:self.rc12_load_catalog(page) if result["status"]=="saved"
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
                return
            operation=uuid4().hex
            def saved(result):
                if result["status"]=="saved":
                    self.rc12_load_catalog(page)
                else:
                    session["source"]["pending"]=result
                    status.setText(result.get("note","Смена ролей ожидает сверки."))
            self.rc12_request("rc12-ranks",lambda worker,g:worker.rc12_rank_save(
                g,snapshot,replacements,revision,operation=operation,digest=plan["digest"]),saved,status)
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
        self.rc12_hub_summary.setText("Загрузите сохранённую панель с сервера.")
        self.rc12_personnel["rows"]=[]
        for widget in self.bodies["Персонал"].parentWidget().findChildren(QTableWidget):
            replace_table(widget,[])
        for page in ("Ранги","Требования"):
            self.draw_rc12_catalog(page)
        if getattr(self,"rc12_section",None)=="Автоматизация" and self.rc12_tab in ("Мероприятия","Напоминания"):
            self.draw_rc12_settings("Автоматизация RC12",self.rc12_section,self.rc12_tab)

    def open_rc12_route(self,section,tab=None):
        if section not in SECTIONS:
            return
        tab=tab or next(iter(SECTIONS[section]))
        target=SECTIONS[section][tab]
        if self.rc12_editor and self.stack.currentIndex()==self.rc12_event_index and target!="Редактор мероприятия":
            if not self.rc12_leave_event():
                return
        self.rc12_section,self.rc12_tab=section,tab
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
            index=1 if tab=="Рекрутеры" else 0
            with QSignalBlocker(self.recruit_tabs):
                self.recruit_tabs.setCurrentIndex(index)
                self.recruit_tabs.tabBar().setVisible(section=="Рекрутинг" and tab=="Рекрутеры")
            if index==0:
                with QSignalBlocker(self.recruit_filter):
                    self.recruit_filter.setCurrentIndex(self.recruit_filter.findData("done" if tab=="История" else "active"))
                self.recruit_pages["Заявки"]=0
                self.recruit_snapshot=None
        if target=="Журнал действий":
            self.log_tabs.setCurrentIndex(int(tab=="Технический журнал"))
        if target=="Каналы и права":
            for key,widget in self.rc12_route_controls.items():
                widget.setVisible(key==tab)
        if target=="Персонал":
            self.rc12_personnel["rows"]=[]
            box=self.bodies[target]
            for widget in box.parentWidget().findChildren(QTableWidget):
                replace_table(widget,[])
        if target in ("Ранги","Требования"):
            self.draw_rc12_catalog(target)
        if target in ("Финансовые действия","Полномочия","Автоматизация RC12","Операции с данными","Приложение RC12"):
            self.draw_rc12_settings(target,section,tab)
        self.refresh()

    def draw_rc12_settings(self,target,section,tab):
        from .ui import clear
        box=self.rc12_views[target]
        clear(box)
        content=panel(box,tab)
        if target=="Автоматизация RC12":
            return self.reminder_settings(content,tab)
        if target=="Операции с данными" and tab=="Копии":
            return self.backup_settings(content)
        if target=="Приложение RC12":
            from .server_api import VERSION
            if tab=="Запуск":
                return self.startup_settings(content)
            if tab=="Интерфейс":
                content.addWidget(note("Тема · Графитовая\nЯзык · Русский\nМасштаб · системные настройки Windows"))
                content.addWidget(self.button("Свернуть / раскрыть меню",self.toggle_rc12_sidebar))
            elif tab=="Обновления":
                status=note(f"Установлена версия {VERSION}")
                content.addWidget(status)
                def show(message):
                    from shiboken6 import isValid
                    if isValid(status):
                        status.setText(message)
                content.addWidget(self.button("Проверить обновления",lambda:self.updates(show),True))
            else:
                content.addWidget(note(f"Cramer Helper\nВерсия {VERSION}\nWindows · Discord · Ubuntu"))
            return
        actions(self,content,self.rc12_tab_actions(section,tab))

    def rc12_tab_actions(self,section,tab):
        guide={
            ("Финансы","Ведомости"):[("История выплат",self.finance_history_dialog),("Дневные выплаты каптов",self.capt_day_dialog)],
            ("Финансы","Калькулятор"):[("Открыть калькулятор выплат",self.payout_calculator)],
            ("Финансы","Обязательства"):[("Сохранённые обязательства",self.finance_obligations)],
            ("Финансы","Ставки каптов"):[("Ставки и правила расчёта",self.capt_settings)],
            ("Роли и права","Полномочия"):[("Владелец Cramer",self.system_owner_dialog),
                                          ("Права повышения",lambda:dialog_owner(self,"promotion")),
                                          ("Роли публикаций",lambda:dialog_owner(self,"publication"))],
            ("Правила семьи","Обязанности"):[("Настроить коллеров и рекрутеров",lambda:dialog_owner(self,"promotion")),
                                           ("Рабочий состав",lambda:self.open_rc12_route("Персонал","Должности"))],
            ("Управление данными","Корзина"):[("Открыть корзину",self.trash_dialog),("Скрытые мероприятия",self.delete_legacy_history)],
            ("Управление данными","Периоды"):[("Архив периодов",self.statistics_archive),
                                             ("Начать новый период",lambda:self.select_statistics_reset("period"))],
            ("Управление данными","Финансы"):[("План очистки финансов",self.finance_cleanup_settings)],
        }
        return guide[(section,tab)]

    def toggle_rc12_sidebar(self):
        self.rc12_collapsed=not self.rc12_collapsed
        self.preferences.setValue("rc12/sidebar_collapsed",self.rc12_collapsed)
        self.rc12_sidebar_layout()

    def rc12_sidebar_layout(self):
        from .rc12_navigation import icon
        from PySide6.QtCore import QSize
        if not hasattr(self,"rc12_collapsed"):
            return
        collapsed=self.rc12_collapsed or self.width()<800
        size=64 if collapsed else 182 if self.width()<1070 else 202 if self.width()<1280 else 228
        self.main_sidebar.setFixedWidth(size)
        for widget in (self.rc12_brand,self.rc12_server_hint,self.server,self.rc12_connection_label,self.rc12_owner_label):
            widget.setVisible(not collapsed)
        for group,heading in self.rc12_nav_labels:
            heading.setHidden(collapsed)
        for index,section in enumerate(SECTIONS):
            item=self.rc12_nav_items[section]
            item.setText("" if collapsed else section)
            item.setIcon(icon(index,"#F18A9C" if section==getattr(self,"rc12_section",None) else "#989FAB"))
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

    def trash_dialog(self):
        guild=self.current_guild()
        if not guild or not self.owner_access():
            return self.warn("Выберите сервер и войдите как владелец.")
        def show(events):
            dialog,form=self.form_dialog("Корзина мероприятий")
            listing=table(("Название","Дата","Организатор","Тип"))
            replace_table(listing,[(row["title"],self.local_date(row["starts"]).strftime("%d.%m.%Y %H:%M"),
                                    row["organizer_name"],"Капт" if row["event_type"]=="capt" else "Сбор") for row in events])
            form.addRow(listing)
            def run(action):
                chosen=listing.currentRow()
                if chosen<0:
                    return
                event=events[chosen]["id"]
                if action=="delete":
                    return self.history_operation(action,ids=[event],done=dialog.accept)
                if self.confirm_dialog("Восстановить мероприятие","Вернуть событие и связанные данные из корзины?"):
                    self.network(lambda agent:agent.manage_trash(guild,[event],"restore"),
                                 lambda _:(dialog.accept(),self.refresh()),self.warn,operation="Корзина")
            form.addRow(self.button("Восстановить",lambda:run("restore"),True))
            form.addRow(self.button("Удалить окончательно",lambda:run("delete")))
            if not events:
                form.addRow(note("Корзина пуста."))
            dialog.exec()
        self.read_for_dialog("event_cards",(guild,),{"trash":True},show)

    def open_rc12_event(self,data=None,*,event=None,day=None):
        from datetime import datetime,timedelta
        from PySide6.QtCore import QDate,QDateTime,QTimeZone,QTime
        from PySide6.QtWidgets import QBoxLayout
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
        request=source.get("request") or uuid4().hex
        body=self.bodies["Редактор мероприятия"]
        clear(body)
        columns=horizontal(body)
        if self.width()-self.main_sidebar.width()<640:
            columns.setDirection(QBoxLayout.Direction.TopToBottom)
        left,fields=frame()
        right,preview=frame()
        columns.addWidget(left,3)
        columns.addWidget(right,2)
        fields.addWidget(label("Редактирование мероприятия" if event else
                               "Создание капта" if source.get("event_type")=="capt" else "Создание обычного сбора","title"))
        form=QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        fields.addLayout(form)
        widgets=self.event_fields(form,source|{"guild":guild})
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
        form.insertRow(0,f"Дата и время · {zone.key}",start)
        shortcut=QHBoxLayout()
        for minutes in (5,10,15,30):
            shortcut.addWidget(self.button(f"+{minutes} мин",lambda minutes=minutes:set_time(datetime.now(zone)+timedelta(minutes=minutes,seconds=59))))
        form.insertRow(1,shortcut)
        preview.addWidget(label("Предпросмотр Discord","title"))
        sample=note()
        preview.addWidget(sample)
        preview_buttons=note()
        preview.addWidget(preview_buttons)
        preview.addStretch()
        status=note()
        body.addWidget(status)
        settings=self.store.settings(guild)
        roster=[dict(row) for row in self.store.lineup(event)] if event else []
        original=dict(self.store.event(event,guild) or {}) if event else {}
        existing=self.store.registration(event) if event else {}
        initial=self.event_editor_state(widgets,start)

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
            return details

        def draw():
            try:
                details=fields_snapshot()
            except ValueError:
                details=None
            if details is None:
                sample.setText("Введите название и время мероприятия.")
                preview_buttons.clear()
                return
            row={"id":event or 0,"organizer":0,"state":"active"}|original|details
            config={"closed":False,"rc4_finish_minutes":details.get("finish_minutes",5)}|dict(existing)|details
            if details["event_type"]=="capt":
                config["display_rates"]=details.get("capt_rates",(settings["capt_rate"],settings["capt_damage_rate"]))
            kind=event_kind(row,config)
            theme=guild_style(settings,kind)
            payload=event_embed(row,config,roster,theme).to_dict()
            embed_preview(sample,payload)
            buttons=publication_buttons(kind,theme,modern=details["event_type"] if config.get("rc4_finish_minutes") else None,
                                        capture=details["event_type"]=="capt")
            preview_buttons.setText("   ".join(button[1] for button in buttons))
        from PySide6.QtCore import QTimer
        ticker=QTimer(left,interval=200)
        ticker.timeout.connect(draw)
        ticker.start()
        draw()

        def reset():
            if self.confirm_dialog("Сбросить черновик","Вернуть первоначальные значения формы?"):
                self.rc12_editor=None
                self.open_rc12_event(source,event=event,day=day)

        def dismiss():
            self.open_rc12_route("Мероприятия")

        def save():
            try:
                details=fields_snapshot(verify=True)
            except ValueError as error:
                status.setText(str(error))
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

        actions(self,body,[("Сохранить" if event else "Опубликовать",save),("Предпросмотр",draw),
                            ("Сбросить черновик",reset),("Назад",dismiss)])
        self.rc12_editor={"guild":guild,"columns":columns,"timer":ticker,"dirty":lambda:self.event_editor_state(widgets,start)!=initial,
                          "save":save}
        section,tab="Мероприятия","Редактирование мероприятия" if event else "Создание капта" if source.get("event_type")=="capt" else "Создание сбора"
        self.rc12_section,self.rc12_tab=section,tab
        self.apply_rc12_page("Редактор мероприятия",section,tab)

    def restore_rc12_event(self,guild,event,dialog):
        if self.confirm_dialog("Восстановить","Восстановить мероприятие из корзины на текущем сервере?"):
            self.network(lambda worker:worker.manage_trash(guild,[event],"restore"),
                         lambda _:(dialog.accept(),self.refresh()),self.warn,operation="Восстановить мероприятие")

    def copy_rc12_event(self,row,config):
        data=dict(row)|config
        for key in ("id","starts","closes","message","capt_rates","request"):
            data.pop(key,None)
        self.event_form(data)
