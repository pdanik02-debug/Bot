"""Capture result review and daily statements in the existing Qt shell."""
from pathlib import Path
import time

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import QCheckBox, QFileDialog, QInputDialog, QLineEdit, QVBoxLayout, QWidget

from .capt_results import OUTCOMES
from .widgets import PageDateEdit, PageSpinBox

SHEET_STATES = {"draft":"Черновик","approved":"Утверждена","exported":"Экспортирована",
                "paid":"Оплачена","cancelled":"Отменена"}


class CaptPages:
    def capt_settings(self):
        from .ui import label
        guild = self.current_guild()
        settings = self.store.settings(guild)
        dialog, form = self.form_dialog("Настройки каптов",size=(620,390))
        rate = PageSpinBox()
        rate.setRange(0,1_000_000_000)
        rate.setValue(settings["capt_rate"])
        roles = self.role_picker(self.inventory.get(guild,{}).get("roles",[]),settings["capt_review_roles"],guild=guild)
        form.addRow("Ставка за килл",rate)
        form.addRow("Роли проверки",roles)
        override=QCheckBox("Также заменить индивидуальные ставки")
        reason=QLineEdit()
        reason.setMaxLength(500)
        form.addRow(override)
        form.addRow("Причина",reason)
        form.addRow(label("Ставка применяется к неоплаченным победам и будущим каптам.","muted"))
        if not self.accept(dialog,form,ok="Предпросмотр"):
            return
        plan=self.store.capt_rate_preview(guild,rate.value(),override.isChecked())
        summary,details=self.form_dialog("Предпросмотр глобальной ставки",size=(760,510))
        details.addRow(label(f"{plan['old']} → {plan['rate']} $ за килл · {len(plan['events'])} каптов","title"))
        details.addRow(label(f"Подтверждённые начисления: {plan['before']:,} → {plan['after']:,} $"))
        for item in plan["events"][:20]:
            details.addRow(label(f"№{item['event']} · {item['title']} · {item['kills']} киллов · {item['rate']} $"))
        exceptions=", ".join(f"№{r['event']}" for r in plan["exceptions"][:30])
        details.addRow(label(f"Индивидуальные исключения: {exceptions or 'нет'}","muted"))
        cancel=QCheckBox("Отменить указанные ведомости и признать прежний TXT устаревшим")
        if plan["sheets"]:
            details.addRow(label("Связанные ведомости: "+", ".join(f"№{n}" for n in plan["sheets"])))
            details.addRow(cancel)
        if self.accept(summary,details,ok="Применить"):
            if not reason.text().strip():
                return self.warn("Укажите причину изменения.")
            if plan["sheets"] and not cancel.isChecked():
                return self.warn("Явно подтвердите отмену указанных ведомостей.")
            self.network(lambda worker:worker.save_capt_settings(guild,rate.value(),list(roles.selected),
                         digest=plan["digest"],reason=reason.text(),overrides=override.isChecked(),
                         cancel_sheets=cancel.isChecked()),lambda _:self.refresh(),operation="Настройки каптов")

    def capt_finish_dialog(self,guild,event,*,historical=False,done=lambda:None):
        from .ui import label
        dialog, form = self.form_dialog("Завершение капта",size=(540,370))
        result = self.combo([("Выберите результат",None),*((title,value) for value,title in OUTCOMES.items())])
        form.addRow("Результат",result)
        form.addRow(label("После подтверждения игроки с фактической отметкой смогут указать киллы.","muted"))
        reason = QLineEdit()
        if historical:
            form.addRow("Причина",reason)
        if self.accept(dialog,form,ok="Сохранить исход"):
            if not result.currentData():
                return self.warn("Выберите победу или поражение.")
            key = "historical" if historical else "finish"
            self.network(lambda worker: worker.desktop_capt(guild,event,key,outcome=result.currentData(),reason=reason.text()),
                         lambda _: (done(),self.refresh()),operation="Завершение капта")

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
            if action in ("rate","correct"):
                local.addRow("Новое значение",value)
            local.addRow("Причина",reason)
            if self.accept(form_modal,local,ok="Подтвердить изменение"):
                run(action,member=player["member"] if player else None,value=value.value(),reason=reason.text())

        table = self.detail_table(("Игрок","Static ID","Киллы","Начисление","Действия"),
            [(p["name"], p["historic_static"] or p["live_static"] or "Не указан",
              str(p["kills"]) + (" · закрыто" if p["locked"] else "") if p["kills"] is not None else "Не указано",
              f"{p['kills']*row['rate'] if row['outcome']=='win' else 0:,} $" if p["kills"] is not None else "—",
              self.button("Исправить",lambda p=p: revision("correct",p))
              if (paid or not row["sheet_state"]) and not row["legacy_paid"] else "—") for p in row["players"]],
            accessible_name="Проверка киллов")
        form.addRow(table)
        if not row["players"]:
            form.addRow(label("Фактически отметившихся игроков нет.","muted"))
        if row["legacy_paid"]:
            form.addRow(label("Сохранена прежняя выплата. Новые начисления заблокированы.","muted"))
        elif row["sheet_state"] in ("approved","exported"):
            form.addRow(self.button(f"Открыть ведомость №{row['sheet_id']}",lambda:self.capt_sheet_dialog(guild,row["sheet_id"])))
        elif not row["sheet_state"]:
            form.addRow(self.button("Изменить ставку капта",lambda: revision("rate")))
            if row["individual"]:
                form.addRow(self.button("Вернуть глобальную ставку",lambda: revision("global_rate")))
            if row["approved"]:
                form.addRow(self.button("Возобновить приём",lambda: revision("reopen")))
            else:
                form.addRow(self.button("Утвердить результаты",lambda: self.confirm_dialog("Утверждение","Закрыть приём киллов?") and run("approve"),True))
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
                values.append(("", f"№{row['id']} · {self.local_date(row['starts']):%H:%M} · {row['title']}",OUTCOMES.get(row["outcome"],"Нет исхода"),
                               row["rate"] if row["rate"] is not None else "—",count,
                               f"{count*row['rate'] if row['outcome']=='win' else 0:,} $" if row["approved"] else "—",status))
            if rows:
                table = self.detail_table(("Выбор","Капт","Исход","Ставка","Киллы","Сумма","Статус"),
                    values,accessible_name="Капты за день",
                    open_row=lambda index:(self.capt_review_dialog(guild,rows[index]["id"]),draw()))
                panel.addWidget(label("Двойной щелчок или Enter открывают проверку капта.","muted"))
                for index,row in enumerate(rows):
                    item = table.item(index,0)
                    if row["approved"] and not row["legacy_paid"] and not row["sheet_state"]:
                        item.setCheckState(Qt.CheckState.Checked)
                panel.addWidget(table)
                def preview():
                    ids = [row["id"] for index,row in enumerate(rows)
                           if table.item(index,0).checkState()==Qt.CheckState.Checked]
                    from uuid import uuid4
                    operation = uuid4().hex
                    def show(result):
                        self.capt_preview_dialog(result,lambda: self.network(
                            lambda worker: worker.desktop_capt_sheet(guild,"draft",day=day,events=ids,digest=result["digest"],
                                                               operation=operation),
                            lambda _: draw(),operation="Черновик ведомости"))
                    self.read_for_dialog("capt_preview",(guild,day,ids),{},show)
                panel.addWidget(self.button("Предпросмотр ведомости",preview,True))
            else:
                panel.addWidget(label("Завершённых каптов на эту дату нет.","muted"))
            panel.addWidget(label("Ведомости","title"))
            for sheet in sheets:
                panel.addWidget(self.button(f"№{sheet['id']} · {SHEET_STATES[sheet['state']]}",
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
                area.addRow(label(f"№{row['event']} · {row['title']} · {OUTCOMES[row['outcome']]} · "
                                  f"{row['kills']} × {row['rate']} · {row['amount']:,} $"))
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
        dialog, form = self.form_dialog(f"Ведомость №{number}",size=(575,450))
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
                if state in ("exported","paid") and not self.confirm_dialog("Повторный экспорт","Будет выдан сохранённый TXT. Не импортируйте его повторно для оплаты."):
                    return
            elif action in ("pay","cancel"):
                prompt = "Подтверждение фактической оплаты" if action=="pay" else "Причина отмены ведомости"
                reason,ok = QInputDialog.getText(dialog,prompt,"Введите подтверждение или причину")
                if not ok or not reason.strip() or not self.confirm_dialog(prompt,"Подтверждаете действие?"):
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
        dialog.exec()
