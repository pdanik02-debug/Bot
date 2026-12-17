"""Owner controls for adjusting the visible statistics ledger."""
from uuid import uuid4

from PySide6.QtWidgets import QInputDialog, QLineEdit

from .statistics_admin import CATEGORIES


class StatisticsPages:
    def setup_statistics_admin(self, area):
        from .ui import label, frame, horizontal
        area.addWidget(label("Управление статистикой","title"))
        panel, content=frame()
        for action,title in CATEGORIES.items():
            row=horizontal(content)
            row.addWidget(label(title),1)
            row.addWidget(self.button("Очистить",lambda action=action:self.select_statistics_reset(action)))
        area.addWidget(panel)
        footer=horizontal(area)
        footer.addWidget(self.button("Начать новый период",lambda:self.select_statistics_reset("period")))
        footer.addWidget(self.button("Сбросить всё",lambda:self.select_statistics_reset("all"),True))
        footer.addStretch()
        area.addWidget(label("Перед очисткой проверяется резервная копия. Ведомости, состав и настройки сохраняются.","muted"))
        actions=horizontal(area)
        actions.addWidget(self.button("Предыдущие периоды",self.statistics_archive))
        actions.addWidget(self.button("Старые скрытые мероприятия",self.delete_legacy_history))
        actions.addStretch()

    def statistics_archive(self):
        from .ui import label
        guild=self.current_guild()
        if not guild or not self.owner_access():
            return self.warn("Укажите сервер. Действие доступно владельцу.")
        def show(rows):
            dialog,form=self.form_dialog("Предыдущие периоды",size=(640,520))
            if not rows:
                form.addRow(label("Сохранённых периодов пока нет.","muted"))
            for row in rows:
                summary=row["summary"]
                form.addRow(label(f"{self.local_date(row['stamp']):%d.%m.%Y %H:%M}","title"))
                for key,amount in summary.items():
                    form.addRow(CATEGORIES[key],label(str(amount)))
                def details(item=row):
                    report,area=self.form_dialog("Сводка периода",size=(670,540))
                    data=item["details"]
                    for caption,kind in (("Обычные сборы","regular"),("Капты","capt")):
                        record=data.get("attendance",{}).get(kind)
                        if record:
                            area.addRow(caption,label(f"Явки · {record['visits']} · Допущено · {record['eligible']}"))
                    for mode,title in (("visits","Активность"),("kills","Киллы"),("damage","Урон")):
                        ranking=data.get("rating",{}).get(mode,[])
                        if ranking:
                            area.addRow(label(title,"title"))
                            for place,person in enumerate(ranking,1):
                                area.addRow(f"{place}. {person['nickname']}",label(str(person["score"])))
                    report.exec()
                if row["details"]:
                    form.addRow(self.button("Явка и рейтинг периода",details))
            dialog.exec()
        self.read_for_dialog("statistics_periods",(guild,),{},show)

    def select_statistics_reset(self,action):
        guild=self.current_guild()
        if not guild or not self.owner_access():
            return self.warn("Укажите сервер. Действие доступно владельцу.")
        if action=="player":
            return self.read_for_dialog("directory",(guild,),{},
                                        lambda people:self.statistics_player(guild,people))
        if action in ("history","attendance"):
            return self.read_for_dialog("event_cards",(guild,),{},
                                        lambda events:self.statistics_events(guild,action,events))
        self.preview_statistics_reset(guild,action)

    def statistics_player(self,guild,people):
        dialog,form=self.form_dialog("Статистика игрока",size=(660,485))
        search=QLineEdit()
        search.setPlaceholderText("Игровой ник или Static ID")
        form.addRow(search)
        picker=self.combo([])
        category=self.combo([("Все показатели","all")]+[(title,key) for key,title in CATEGORIES.items()
                                                        if key not in ("history","player")])
        form.addRow("Игрок",picker)
        form.addRow("Категория",category)
        def filter_players():
            query=search.text().strip().casefold()
            picker.clear()
            for person in people:
                identity=person["static_id"] or ""
                name=person["nickname"] or person["name"]
                text=f"{name} · {identity}" if identity else name
                if query in text.casefold():
                    picker.addItem(text,person["member"])
        search.textChanged.connect(filter_players)
        filter_players()
        def preview():
            if picker.currentData() is None:
                return self.warn("Выберите игрока.")
            self.preview_statistics_reset(guild,"player",subject=picker.currentText(),
                                          member=picker.currentData(),category=category.currentData(),parent=dialog)
        form.addRow(self.button("Проверить очистку",preview,True))
        dialog.exec()

    def statistics_events(self,guild,action,events):
        dialog,form=self.form_dialog(CATEGORIES[action],size=(680,460))
        rows=[row for row in reversed(events) if row["state"]=="completed"]
        scope=self.combo([("Вся категория",None)]+[(f"{row['title']} · {self.local_date(row['starts']):%d.%m %H:%M}",row["id"]) for row in rows])
        form.addRow("Мероприятие",scope)
        def preview():
            event=scope.currentData()
            if action=="attendance" and event:
                return self.read_for_dialog("event_scope",(event,),{},
                    lambda result:self.statistics_mark(guild,event,scope.currentText(),result[2],dialog))
            self.preview_statistics_reset(guild,action,subject=scope.currentText(),event=event,parent=dialog)
        form.addRow(self.button("Проверить очистку",preview,True))
        dialog.exec()

    def statistics_mark(self,guild,event,title,marks,parent):
        def choose(people):
            dialog,form=self.form_dialog("Фактическая отметка")
            options={person["member"]:person["nickname"] or person["name"] for person in people}
            picker=self.combo([("Все отметки мероприятия",None)]+[(options.get(member,str(member)),member)
                                                               for member in sorted(marks)])
            form.addRow("Участник",picker)
            def preview():
                dialog.accept()
                self.preview_statistics_reset(guild,"attendance",subject=f"{title} · {picker.currentText()}",
                                              event=event,member=picker.currentData(),parent=parent)
            form.addRow(self.button("Проверить очистку",preview,True))
            dialog.exec()
        self.read_for_dialog("directory",(guild,),{},choose)

    def preview_statistics_reset(self,guild,action,*,subject="",parent=None,**scope):
        def preview(plan):
            count=plan["count"]
            if not count and action not in ("period","all"):
                return self.warn("В выбранной области нет статистики для очистки.")
            part=f"\n{subject}" if subject else ""
            message=(f"{plan['category']}{part}\nЗаписей затронуто: {count}. "
                     "Финансовые ведомости и рабочие настройки сохранятся.")
            confirmation=""
            if action=="all":
                confirmation,accepted=QInputDialog.getText(parent or self,"Сбросить всё",
                    message+"\nПредыдущие периоды исчезнут из отчётов. Для подтверждения введите СБРОСИТЬ.")
                if not accepted or confirmation!="СБРОСИТЬ":
                    return
            elif not self.confirm_dialog("Подтвердить очистку",message):
                return
            receipt=uuid4().hex
            def done(result):
                if parent:
                    parent.accept()
                self.refresh()
                self.statusBar().showMessage(f"Статистика обновлена · копия {result['backup']}",10000)
            self.network(lambda worker:worker.statistics_reset(guild,action,receipt=receipt,digest=plan["digest"],
                         confirmation=confirmation,**scope),done,operation=plan["category"])
        self.network(lambda worker:worker.statistics_reset(guild,action,**scope),preview,operation="Подготовка очистки")
