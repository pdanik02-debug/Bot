"""Capture result review and daily statements in the existing Qt shell."""
from pathlib import Path
import time

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import QCheckBox, QFileDialog, QInputDialog, QLineEdit, QVBoxLayout, QWidget

from .capt_results import OUTCOMES, combat_number
from .widgets import PageDateEdit, PageSpinBox

SHEET_STATES = {"draft":"Черновик","approved":"Утверждена","exported":"Экспортирована",
                "paid":"Оплачена","cancelled":"Отменена"}


class CaptPages:
    def capt_settings(self, *, area=None):
        from .ui import clear,label
        from .rc12_workspace import Columns, form_for, guarded

        guild = self.current_guild()
        settings = self.store.settings(guild)
        dialog=None
        if area is None:
            dialog, form = self.form_dialog("Настройки каптов",size=(620,390))
        else:
            columns=Columns(area.layout_box)
            form=form_for(columns.add("Глобальные ставки",3))
            preview=columns.add("Предварительная проверка",2)
            messages=QVBoxLayout()
            preview.addLayout(messages)
        rate = PageSpinBox()
        rate.setRange(0,1_000_000_000)
        rate.setValue(settings["capt_rate"])
        damage=PageSpinBox()
        damage.setRange(0,1_000_000_000)
        damage.setValue(settings["capt_damage_rate"])
        roles = self.role_picker(self.inventory.get(guild,{}).get("roles",[]),settings["capt_review_roles"],guild=guild)
        form.addRow("Ставка за килл",rate)
        form.addRow("Ставка за 500 урона",damage)
        form.addRow("Роли проверки",roles)
        override=QCheckBox("Также заменить индивидуальные ставки")
        reason=QLineEdit()
        reason.setMaxLength(500)
        form.addRow(override)
        form.addRow("Причина",reason)
        form.addRow(label("Ставка применяется к неоплаченным победам и будущим каптам.","muted"))
        from .rate_preview import amount, event_lines, summary_lines

        def values():
            return rate.value(), damage.value(), override.isChecked(), list(roles.selected), reason.text()

        baseline=values()

        def check(commit=False):
            chosen_rate,damage_rate,rewrite,chosen_roles,reason_text=parameters=values()

            def show(plan):
                if parameters!=values():
                    return
                summary=None
                if area is None or commit:
                    summary,details=self.form_dialog("Предпросмотр глобальной ставки",size=(760,510))
                    add=details.addRow
                else:
                    clear(messages)
                    add=messages.addWidget
                for line in filter(None,summary_lines(plan)):
                    add(label(line))
                for event,captions in event_lines(plan):
                    add(label(event["title"],"title"))
                    for caption in captions:
                        add(label(caption))
                    for player in event["players"]:
                        add(label(f"{player['name']} · {player['kills']} к. / {player['damage']} ур. · "
                                  f"{amount(player['before'])} → {amount(player['after'])} $"))
                for item in plan["exclusions"]:
                    add(label(f"{item['title']} · {item['reason']}","muted"))
                if summary is None or not self.accept(summary,details,ok="Применить"):
                    return
                if not reason_text.strip():
                    return self.warn("Укажите причину изменения.")
                approval=dict(digest=plan["digest"],reason=reason_text,overrides=rewrite,damage_rate=damage_rate)
                def saved(_):
                    self.refresh()
                    if area is not None:
                        self.rc12_reload_area()
                self.network(lambda worker:worker.save_capt_settings(guild,chosen_rate,chosen_roles,**approval),
                             guarded(area,saved),operation="Настройки каптов")

            self.read_for_dialog("capt_rate_preview",(guild,chosen_rate,rewrite,damage_rate),{},guarded(area,show))

        if dialog is not None:
            if self.accept(dialog,form,ok="Предпросмотр"):
                check(True)
        else:
            preview.addWidget(self.button("Проверить последствия",check))
            area.guard(lambda:values()!=baseline,lambda:check(True))
            self.rc12_footer(("Отменить",self.rc12_reload_area,False),("Проверить и сохранить",lambda:check(True),True))

    def capt_finish_dialog(self,guild,event,*,historical=False,done=lambda:None):
        from .ui import label
        dialog, form = self.form_dialog("Завершение капта",size=(540,370))
        result = self.combo([("Выберите результат",None),*((title,value) for value,title in OUTCOMES.items())])
        form.addRow("Результат",result)
        form.addRow(label("В ведомость входят только участники с фактической отметкой. Пустые киллы и урон считаются нулём.","muted"))
        reason = QLineEdit()
        if historical:
            form.addRow("Причина",reason)
        if self.accept(dialog,form,ok="Сохранить исход"):
            if not result.currentData():
                return self.warn("Выберите победу или поражение.")
            outcome=result.currentData()
            config=self.store.registration(event)
            if config.get("rc4_finish_minutes") and not historical:
                self.network(lambda worker:worker.desktop_capt(guild,event,"finish",outcome=outcome),
                    lambda _:(done(),self.refresh()),operation="Открыть приём результатов")
                return
            if not historical:
                return self.read_for_dialog("capt_finish_preview",(guild,event,outcome),{},
                                            lambda draft:self.capt_finish_results(guild,event,draft,done))
            self.network(lambda worker:worker.desktop_capt(guild,event,"historical",outcome=outcome,reason=reason.text()),
                         lambda _:(done(),self.refresh()),operation="Завершение капта")

    def capt_finish_results(self,guild,event,draft,done):
        from .ui import label
        outcome=draft["outcome"]
        dialog,form=self.form_dialog("Результаты игроков",size=(760,580))
        players=draft["players"]
        fields={}
        rows=[]
        for player in players:
            kills,damage=QLineEdit(),QLineEdit()
            kills.setPlaceholderText("0")
            damage.setPlaceholderText("0")
            kills.setMaxLength(7)
            damage.setMaxLength(10)
            fields[player["member"]]=(kills,damage)
            rows.append((player["name"],player["static_id"] or "—",kills,damage))
        form.addRow(label(f"{OUTCOMES[outcome]} · Фактически отметились: {len(players)}","title"))
        form.addRow(self.detail_table(("Игрок","Static ID","Киллы","Урон"),rows,accessible_name="Ввод результатов капта"))
        def preview():
            try:
                entries={key:(combat_number(kills.text(),1_000_000),combat_number(damage.text()))
                         for key,(kills,damage) in fields.items()}
            except ValueError as error:
                return self.warn(error)
            def show(result):
                if {p["member"] for p in result["players"]}!=set(entries):
                    return self.warn("Состав изменился. Закройте окно и откройте завершение заново.")
                summary,area=self.form_dialog("Предпросмотр начислений",size=(670,500))
                area.addRow(label(f"{OUTCOMES[outcome]} · Всего {result['total']:,} $","title"))
                area.addRow(self.detail_table(("Игрок","Киллы","Урон","Выплата"),
                    [(p["name"],p["kills"],p["damage"],p["amount"]) for p in result["players"]],
                    accessible_name="Предпросмотр начислений"))
                if self.accept(summary,area,ok="Подтвердить завершение"):
                    self.network(lambda worker:worker.desktop_capt(guild,event,"finish_results",outcome=outcome,
                        entries=entries,digest=result["digest"]),lambda _:(dialog.accept(),done(),self.refresh()),
                        operation="Завершение капта")
            self.read_for_dialog("capt_finish_preview",(guild,event,outcome,entries),{},show)
        form.addRow(self.button("Предпросмотр выплат",preview,True))
        dialog.exec()

    def capt_review_dialog(self,guild,event,row=None):
        from .ui import label
        if row is None:
            return self.read_for_dialog("capt_detail", (guild,event), {},
                                        lambda result: self.capt_review_dialog(guild,event,result))
        if not row["outcome"]:
            return self.capt_finish_dialog(guild,event,historical=True)
        dlg, form = self.form_dialog(f"Проверка киллов · {row['title']}",size=(790,565))
        paid = row["sheet_state"]=="paid"
        form.addRow(label(f"{OUTCOMES[row['outcome']]} · {row['rate']:,} $ за килл","title"))
        form.addRow(label("Оплачено. Корректировки фиксируются отдельно." if paid else
                          "Приём закрыт." if row["approved"] else "Приём открыт.", "muted"))

        def run(action,**fields):
            self.network(lambda worker: worker.desktop_capt(guild,event,action,expected=row["revision"],**fields),
                         lambda _: (dlg.accept(),self.refresh()),operation="Проверка капта")

        def revision(action,player=None):
            form_modal, local = self.form_dialog("Изменение результата",size=(490,330))
            reason = QLineEdit()
            reason.setMaxLength(500)
            value = PageSpinBox()
            value.setRange(0,1_000_000_000 if action=="rate" else 1_000_000)
            value.setValue(row["rate"] if action=="rate" else player["kills"] or 0 if player else 0)
            extra={}
            if action in ("rate","correct"):
                local.addRow("Ставка за килл" if action=="rate" else "Киллы",value)
                if row["damage_rate"] is not None:
                    damage=PageSpinBox()
                    damage.setRange(0,1_000_000_000)
                    damage.setValue(row["damage_rate"] if action=="rate" else player["damage"] or 0)
                    local.addRow("Ставка за 500 урона" if action=="rate" else "Урон",damage)
            local.addRow("Причина",reason)
            if self.accept(form_modal,local,ok="Подтвердить изменение"):
                if action in ("rate","correct") and row["damage_rate"] is not None:
                    extra["damage_rate" if action=="rate" else "damage"]=damage.value()
                run(action,member=player["member"] if player else None,value=value.value(),reason=reason.text(),**extra)

        table = self.detail_table(("Игрок","Static ID","Киллы","Урон","Начисление","Действия"),
            [(p["name"], p["historic_static"] or p["live_static"] or "Не указан",
              str(p["kills"]) + (" · закрыто" if p["locked"] else "") if p["kills"] is not None else "Не указано",
              p["damage"] if p["damage"] is not None else "—",
              f"{p['amount']:,} $" if p["kills"] is not None else "—",
              self.button("Исправить",lambda p=p: revision("correct",p))
              if (paid or not row["sheet_state"]) and not row["legacy_paid"] else "—") for p in row["players"]],
            accessible_name="Проверка киллов")
        form.addRow(table)
        if not row["players"]:
            form.addRow(label("Фактически отметившихся игроков нет.","muted"))
        if row["legacy_paid"]:
            form.addRow(label("Сохранена прежняя выплата. Новые начисления заблокированы.","muted"))
        elif row["sheet_state"] in ("approved","exported"):
            form.addRow(self.button("Открыть ведомость",lambda:self.capt_sheet_dialog(guild,row["sheet_id"])))
        elif not row["sheet_state"]:
            form.addRow(self.button("Изменить ставку капта",lambda: revision("rate")))
            if row["individual"]:
                form.addRow(self.button("Вернуть глобальную ставку",lambda: revision("global_rate")))
            if row["approved"]:
                form.addRow(self.button("Возобновить приём",lambda: revision("reopen")))
            else:
                action="close_intake" if row.get("rc4_review") and not row.get("intake_closed") else "approve"
                title="Закрыть приём" if action=="close_intake" else "Утвердить результат"
                form.addRow(self.button(title,lambda:self.confirm_dialog(title,"Подтвердить действие?") and run(action),True))
                locked = [p for p in row["players"] if p["locked"]]
                if locked:
                    def unlock():
                        names = [f"{p['name']} · {p['member']}" for p in locked]
                        name,ok = QInputDialog.getItem(dlg,"Открыть ввод","Игрок",names,0,False)
                        if ok:
                            revision("unlock",locked[names.index(name)])
                    form.addRow(self.button("Разрешить игроку изменить киллы",unlock))
        dlg.exec()

    def capt_day_dialog(self):
        from .ui import clear, label
        guild = self.current_guild()
        dialog, form = self.form_dialog("Дневные выплаты · Капты",size=(875,650))
        today = self.local_date(time.time()).date()
        when = PageDateEdit(QDate(today.year,today.month,today.day),calendarPopup=True)
        when.setDisplayFormat("dd.MM.yyyy")
        form.addRow("Дата завершения",when)
        content = QWidget()
        panel = QVBoxLayout(content)
        panel.setContentsMargins(0,0,0,0)
        form.addRow(content)

        def draw(*_):
            day = when.date().toPython().isoformat()
            self.read_for_dialog("capt_day",(guild,day),{},lambda result:render(day,result))
        def render(day,result):
            if day != when.date().toPython().isoformat():
                return
            clear(panel)
            rows,sheets = result
            values = []
            for row in rows:
                count = sum(p["kills"] or 0 for p in row["players"])
                status = SHEET_STATES.get(row["sheet_state"]) or ("Прежняя выплата" if row["legacy_paid"] else
                         "Утверждены" if row["approved"] else "Ожидает проверки")
                values.append(("", f"{self.local_date(row['starts']):%H:%M} · {row['title']}",OUTCOMES.get(row["outcome"],"Нет исхода"),
                               row["rate"] if row["rate"] is not None else "—",count,
                               f"{sum(p['amount'] for p in row['players']):,} $" if row["approved"] else "—",status))
            if rows:
                table = self.detail_table(("Выбор","Капт","Исход","Ставка","Киллы","Сумма","Статус"),
                    values,accessible_name="Капты за день",
                    open_row=lambda index:(self.capt_review_dialog(guild,rows[index]["id"]),draw()))
                panel.addWidget(label("Двойной щелчок или Enter открывают проверку капта.","muted"))
                for index,row in enumerate(rows):
                    item = table.item(index,0)
                    eligible = (row["approved"] and row["outcome"] == "win"
                                and not row["legacy_paid"] and not row["sheet_state"]
                                and any(player["amount"] for player in row["players"]))
                    if eligible:
                        item.setCheckState(Qt.CheckState.Checked)
                panel.addWidget(table)

                def export():
                    ids = [row["id"] for index,row in enumerate(rows)
                           if table.item(index,0).checkState()==Qt.CheckState.Checked]
                    if not ids:
                        return self.warn("Выберите капты с начислениями.")
                    from uuid import uuid4
                    operation = uuid4().hex
                    def save(result):
                        if result["problems"]:
                            return self.warn("\n".join(result["problems"]))
                        self.network(lambda worker: worker.desktop_capt_sheet(
                            guild,"quick_export",day=day,events=ids,digest=result["digest"],operation=operation),
                            lambda sheet: (draw(),self.capt_sheet_dialog(guild,sheet["id"],sheet)),
                            operation="Сформировать TXT")
                    self.read_for_dialog("capt_preview",(guild,day,ids),{},save)
                panel.addWidget(self.button("Сформировать TXT",export,True))
            else:
                panel.addWidget(label("Завершённых каптов на эту дату нет.","muted"))
            panel.addWidget(label("Ведомости","title"))
            for sheet in sheets:
                panel.addWidget(self.button(f"{self.local_date(sheet['stamp']):%d.%m %H:%M:%S} · {SHEET_STATES[sheet['state']]}",
                                            lambda number=sheet["id"]: (self.capt_sheet_dialog(guild,number),draw())))
            if not sheets:
                panel.addWidget(label("Ведомостей пока нет.","muted"))
        when.dateChanged.connect(draw)
        draw()
        dialog.exec()

    def capt_preview_dialog(self,result,create):
        from .ui import label
        dialog,form = self.form_dialog("Предпросмотр ведомости",size=(845,620))
        form.addRow(label(f"Всего к выплате · {result['total']:,} $","title"))
        entries = result["entries"]
        def detail(index):
            item = entries[index]
            info,area = self.form_dialog(item["name"],size=(620,450))
            for row in item["details"]:
                formula=(f"{row['damage']//500} × {row['damage_rate']} за урон" if row.get("basis")=="damage"
                         else f"{row['kills']} × {row['rate']} за киллы" if row["outcome"]=="win" else "без выплат")
                area.addRow(label(f"{row['title']} · {OUTCOMES[row['outcome']]} · {formula} · {row['amount']:,} $"))
            info.exec()
        form.addRow(self.detail_table(("Игрок","Static ID","Посещения","Все киллы","К оплате","Сумма"),
                    [(p["name"],p["static"] or "—",p["visits"],p["kills"],p["paid_kills"],p["amount"]) for p in entries],
                    accessible_name="Получатели ведомости",open_row=detail))
        for item in entries:
            if item["amount"] and item["identity_source"]=="Профиль Discord":
                form.addRow(label(f"{item['name']} · Static ID {item['static']} из профиля Discord.","muted"))
        for issue in result["problems"]:
            form.addRow(label(issue))
        if result["text"]:
            form.addRow(label("Двойной щелчок по игроку открывает расчёт по каптам. Экспорт TXT не переводит деньги.","muted"))
        if create and not result["problems"]:
            form.addRow(self.button("Подтвердить данные и создать черновик",lambda: (dialog.accept(),create()),True))
        dialog.exec()

    def capt_sheet_dialog(self,guild,number,sheet=None):
        from .ui import label
        if sheet is None:
            return self.read_for_dialog("capt_sheet",(guild,number),{},
                                        lambda result: self.capt_sheet_dialog(guild,number,result))
        state = sheet["state"]
        dialog, form = self.form_dialog("Ведомость каптов",size=(575,450))
        form.addRow(label(f"{SHEET_STATES[state]} · {sheet['snapshot']['total']:,} $","title"))
        form.addRow(label("Отметьте оплату только после фактического перевода. Повторный TXT не является новой выплатой.","muted"))
        form.addRow(self.button("Посмотреть расчёт",lambda: self.capt_preview_dialog(sheet["snapshot"],None)))
        def apply(action):
            reason = ""
            path = ""
            if action=="export":
                path,_ = QFileDialog.getSaveFileName(dialog,"Сохранить TXT",f"capt-{number}.txt","Текст (*.txt)")
                if not path:
                    return
            elif action in ("pay","cancel"):
                prompt = "Фактический перевод выполнен?" if action=="pay" else "Подтвердите, что деньги не переводились."
                if not self.confirm_dialog("Ведомость каптов",prompt):
                    return
            elif not self.confirm_dialog("Утверждение","Закрепить начисления за этой ведомостью?"):
                return
            def saved(data):
                if path:
                    try:
                        with Path(path).open("xb") as stream:
                            stream.write(data["file_text"].encode("utf-8"))
                    except OSError:
                        self.warn("Файл не записан. Выберите другое имя. Сохранённый TXT доступен для повторного скачивания.")
                dialog.accept()
            self.network(lambda worker: worker.desktop_capt_sheet(guild,action,sheet=number,reason=reason),
                         saved,operation="Дневная ведомость")
        if state=="draft":
            form.addRow(self.button("Утвердить ведомость",lambda: apply("approve"),True))
        if state in ("approved","exported","paid"):
            form.addRow(self.button("Скачать TXT",lambda: apply("export"),True))
        if state=="exported":
            form.addRow(self.button("Подтвердить оплату",lambda: apply("pay")))
        if state in ("draft","approved","exported"):
            form.addRow(self.button("Отменить ведомость",lambda: apply("cancel")))
        form.addRow(self.button("Назад",dialog.accept))
        dialog.exec()
