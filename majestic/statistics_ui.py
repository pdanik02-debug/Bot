"""Owner controls for adjusting the visible statistics ledger."""
from uuid import uuid4

from PySide6.QtWidgets import QHBoxLayout, QLineEdit

from .statistics_admin import CATEGORIES


class StatisticsPages:
    def setup_statistics_admin(self, area):
        from .ui import label
        from .rc12_ui import panel
        from .rc12_workspace import Columns,form_for
        columns=Columns(area)
        selection=form_for(columns.add("Точечная очистка",3))
        category=self.combo([(title,key) for key,title in CATEGORIES.items()])
        selection.addRow("Категория",category)
        selection.addRow(self.button("Проверить очистку",lambda:self.select_statistics_reset(category.currentData()),True))
        other=columns.add("История и отдельные операции",2)
        for title,action in (("Предыдущие периоды",lambda:self.open_rc12_route("Управление данными","Периоды")),
                             ("Очистка финансов",lambda:self.open_rc12_route("Управление данными","Финансы")),
                             ("Старые скрытые мероприятия",self.delete_legacy_history)):
            other.addWidget(self.button(title,action))
        if self.test_profile:
            other.addWidget(self.button("Архив TEST",self.test_archive_dialog))
        full=panel(area,"Полный сброс статистики")
        full.addWidget(label("Операция требует проверки резервной копии. Ведомости, состав и настройки сохраняются.","muted"))
        full.addWidget(self.button("Проверить полный сброс",lambda:self.select_statistics_reset("all")))

    def statistics_archive(self,*,host=None):
        from .ui import label
        from .rc12_workspace import Columns,form_for,guarded
        guild=self.current_guild()
        if not guild or not self.owner_access():
            if host is not None:
                host.layout_box.addWidget(label("Выберите доступный сервер Discord.","muted"))
                return
            return self.warn("Укажите сервер. Действие доступно владельцу.")
        def show(rows):
            if host is None:
                dialog,form=self.form_dialog("Предыдущие периоды",size=(640,520))
            else:
                dialog=None
                columns=Columns(host.layout_box)
                current=columns.add("Текущий период",2)
                stamp=rows[0]["stamp"] if rows else None
                current.addWidget(label(self.local_date(stamp).strftime("С %d.%m.%Y %H:%M") if stamp else "Вся доступная история.","muted"))
                form=form_for(columns.add("Архив периодов",3))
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
            if dialog is not None:
                dialog.exec()
        self.read_for_dialog("statistics_periods",(guild,),{},guarded(host,show))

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
            if action=="all":
                return self.full_reset_dialog(guild,plan,parent)
            if not self.confirm_dialog("Подтвердить очистку",message):
                return
            receipt=uuid4().hex
            def done(result):
                if parent:
                    parent.accept()
                self.refresh()
                self.statusBar().showMessage(f"Статистика обновлена · копия {result['backup']}",10000)
            self.network(lambda worker:worker.statistics_reset(guild,action,receipt=receipt,digest=plan["digest"],
                         **scope),done,operation=plan["category"])
        self.network(lambda worker:worker.statistics_reset(guild,action,**scope),preview,operation="Подготовка очистки")


    def full_reset_dialog(self,guild,plan,parent=None):
        from .ui import frame, label

        dialog,form=self.form_dialog("Полный сброс статистики",size=(760,565))
        receipt=uuid4().hex
        form.addRow(label("Полный сброс статистики","title"))
        form.addRow(label("Старые записи исчезнут из истории и статистики выбранного сервера.","muted"))
        columns=QHBoxLayout()
        form.addRow(columns)
        removed=plan["removed"]
        preserved=plan["preserved"]
        for title, rows in (
            ("Будет очищено", (
                f"Завершённые и отменённые мероприятия · {removed['events']}",
                f"Рассмотренные заявки · {removed['applications']}",
                f"Прошлые периоды · {removed['periods']}",
                "Явка, результаты, рейтинги и статистика")),
            ("Будет сохранено", (
                f"Активные мероприятия · {preserved['events']}",
                f"Активные заявки · {preserved['applications']}",
                f"Участники семьи · {preserved['members']}",
                f"Ведомости и выплаты · {preserved['statements']}",
                "Настройки, роли, обязательства и аудит")),
        ):
            panel,items=frame()
            items.addWidget(label(title,"title"))
            for text in rows:
                items.addWidget(label(text,"muted"))
            items.addStretch()
            columns.addWidget(panel,1)
        status=label("Резервная копия ожидает проверки.","muted")
        form.addRow(status)
        phrase=QLineEdit()
        phrase.setPlaceholderText("СБРОС")
        phrase.setMaxLength(20)
        form.addRow("Введите СБРОС",phrase)
        verified=False

        def prepared(result):
            nonlocal verified
            if not dialog.isVisible():
                return
            verified=True
            backup_button.hide()
            status.setText("Резервная копия БД и вложений проверена.")
            apply_button.setEnabled(phrase.text()=="СБРОС")

        def failed(error):
            if dialog.isVisible():
                status.setText(str(error))
                backup_button.setEnabled(True)
                apply_button.setEnabled(verified and phrase.text()=="СБРОС")

        def prepare():
            backup_button.setEnabled(False)
            status.setText("Создаём архив и проверяем восстановление…")
            self.network(lambda worker:worker.statistics_reset(guild,"all",prepare=True,receipt=receipt,
                         digest=plan["digest"]),prepared,failed,operation="Проверка резервной копии")

        def done(result):
            dialog.accept()
            if parent:
                parent.accept()
            if hasattr(self.store,"invalidate"):
                self.store.invalidate(drop=True)
            self.refresh()
            self.statusBar().showMessage("Данные очищены, обновление Discord ожидается." if result["discord_pending"]
                                         else "Статистика сброшена.",12000)

        def apply():
            apply_button.setEnabled(False)
            self.network(lambda worker:worker.statistics_reset(guild,"all",receipt=receipt,
                         digest=plan["digest"],confirmation=phrase.text()),done,failed,operation=plan["category"])

        backup_button=self.button("Проверить резервную копию",prepare)
        form.addRow(backup_button)
        buttons=QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.button("Отмена",dialog.reject))
        apply_button=self.button("Сбросить статистику",apply,True)
        apply_button.setStyleSheet("QPushButton:disabled {background-color:#292934;color:#888894;border-color:#3c3c46;}")
        apply_button.setEnabled(False)
        phrase.textChanged.connect(lambda text:apply_button.setEnabled(verified and text=="СБРОС"))
        buttons.addWidget(apply_button)
        form.addRow(buttons)
        dialog.exec()

    def finance_cleanup_settings(self,mode=None):
        from .ui import label
        guild=self.current_guild()
        if not guild or not self.owner_access():
            return self.warn("Очистка выплат доступна владельцу при подключении к серверу.")
        if mode is None:
            dialog,form=self.form_dialog("Управление выплатами",size=(610,370))
            chooser=self.combo([("Очистить закрытую историю","closed"),("Полная очистка финансов","full")])
            form.addRow("Область",chooser)
            form.addRow(label("Закрытая очистка сохраняет долги и резерв. Полная требует отдельного согласия на аннулирование.","muted"))
            if not self.accept(dialog,form,ok="Предпросмотр"):
                return
            mode=chooser.currentData()
        self.network(lambda worker:worker.desktop_finance_cleanup(guild,mode),
                     lambda plan:self.finance_cleanup_confirmation(guild,mode,plan),operation="Предпросмотр очистки выплат")

    def finance_cleanup_confirmation(self,guild,mode,plan):
        from PySide6.QtWidgets import QCheckBox
        from .ui import label
        if not plan["count"]:
            return self.warn("В выбранной области нет выплат для очистки.")
        dialog,form=self.form_dialog("Подтверждение очистки выплат",size=(660,560))
        receipt=uuid4().hex
        names={"closed":"Закрытая история","reserved":"Резерв и экспорт","due":"Обязательства","draft":"Черновики"}
        for key,caption in names.items():
            entry=plan["categories"].get(key)
            if entry:
                form.addRow(caption,label(f"{entry['count']} записей · {entry['amount']:,} $ · без рассчитанной суммы: {entry['unknown']}"))
        status=label("Резервная копия ожидает проверки.","muted")
        form.addRow(status)
        phrase=QLineEdit(placeholderText="ОЧИСТИТЬ ВЫПЛАТЫ")
        form.addRow("Введите фразу",phrase)
        renounce=QCheckBox("Подтверждаю аннулирование указанных обязательств")
        if mode=="full":
            form.addRow(renounce)
        verified=False

        def controls():
            apply_button.setEnabled(verified and phrase.text()=="ОЧИСТИТЬ ВЫПЛАТЫ"
                                    and (mode=="closed" or renounce.isChecked()))

        def prepared(result):
            nonlocal verified
            if dialog.isVisible():
                verified=True
                status.setText("База и вложения восстановлены из проверенной копии. SHA-256: "+result["sha256"])
                controls()

        def failure(error):
            if dialog.isVisible():
                status.setText(str(error))
                backup.setEnabled(not verified)
                controls()

        def prepare():
            backup.setEnabled(False)
            status.setText("Проверяем восстановление копии…")
            self.network(lambda worker:worker.desktop_finance_cleanup(guild,mode,prepare=True,
                         receipt=receipt,digest=plan["digest"]),prepared,failure,operation="Копия выплат")

        def applied(result):
            dialog.accept()
            self.refresh()
            self.statusBar().showMessage(f"История обновлена · исключено записей: {result['count']}",10000)

        def apply():
            apply_button.setEnabled(False)
            self.network(lambda worker:worker.desktop_finance_cleanup(guild,mode,receipt=receipt,
                         digest=plan["digest"],phrase=phrase.text(),renounce=renounce.isChecked()),
                         applied,failure,operation="Очистка выплат")

        backup=self.button("Проверить резервную копию",prepare)
        form.addRow(backup)
        tools=QHBoxLayout()
        tools.addStretch()
        tools.addWidget(self.button("Отмена",dialog.reject))
        apply_button=self.button("Очистить выплаты",apply,True)
        tools.addWidget(apply_button)
        form.addRow(tools)
        phrase.textChanged.connect(controls)
        renounce.toggled.connect(controls)
        controls()
        dialog.exec()
