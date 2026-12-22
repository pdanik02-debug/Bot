"""Windows calculator using the same settlement operations as Discord."""
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QSignalBlocker, QTimer, Qt
from PySide6.QtWidgets import QCheckBox, QFileDialog, QGridLayout, QLineEdit, QHBoxLayout, QScrollArea, QWidget

from .capt_ui import SHEET_STATES
from .compact_stats import RoundAvatar


class RecipientScroll(QScrollArea):
    """Wrap compact recipient choices to the available workspace width."""
    relayout = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.relayout:
            self.relayout()


class PayoutPages:
    def payout_calculator(self, people=None, *, area=None):
        from .ui import horizontal,label
        from .rc12_workspace import Columns, form_for, guarded
        guild=self.current_guild()
        if people is None:
            return self.read_for_dialog("payout_candidates",(guild,),{},
                                        guarded(area,lambda rows:self.payout_calculator(rows,area=area)))
        people=list(people)
        dialog=None
        if area is None:
            dialog,form=self.form_dialog("Калькулятор выплат",size=(860,640))
        else:
            columns=Columns(area.layout_box)
            form=form_for(columns.add("Параметры выплаты",3))
            result_box=columns.add("Результат",2)
        values={}
        for key,caption,initial in (("comment","Причина","Премия"),("amount","Фонд / прибыль, $","1000000"),
                                     ("percent","Процент","35")):
            edit=QLineEdit(initial)
            edit.setMaxLength(500 if key=="comment" else 25)
            edit.setAccessibleName(caption)
            if area is None:
                form.addRow(caption,edit)
            values[key]=edit
        if area is not None:
            form.addRow("Причина",values["comment"])
            amounts=QGridLayout()
            for column,key in enumerate(("amount","percent")):
                amounts.addWidget(label(values[key].accessibleName()),0,column)
                amounts.addWidget(values[key],1,column)
            form.addRow(amounts)
            form.addRow(label("Участники","title"))
        search=QLineEdit()
        search.setPlaceholderText("Ник или Static ID")
        form.addRow(search)
        selected=set()
        summary=label("Выберите получателей.","title")
        request=uuid4().hex
        chips=[]
        if area is not None:
            container=QWidget()
            choices=QGridLayout(container)
            choices.setContentsMargins(2,2,2,2)
            choices.setSpacing(7)
            for person in people:
                name=person["nickname"] or "Без имени"
                chip=QCheckBox()
                chip.setText(chip.fontMetrics().elidedText(name,Qt.TextElideMode.ElideRight,88))
                chip.setAccessibleName(name)
                chip.setToolTip(f"{name} · Static ID {person['static_id'] or '—'}")
                chip.setStyleSheet("QCheckBox {background:#242831;border:1px solid #343944;border-radius:7px;padding:6px;}")
                chips.append(chip)
            scroll=RecipientScroll()
            scroll.setWidgetResizable(True)
            scroll.setWidget(container)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setFixedHeight(99)
            form.addRow(scroll)
            form.addRow(label("Состав и исключения проверяются по текущим правилам.","muted"))
        else:
            rows=[]
            for p in people:
                avatar=RoundAvatar((p["nickname"] or "—")[:1].upper(),objectName="avatar")
                avatar.setFixedSize(34,34)
                self.show_avatar(avatar,p["avatar"])
                rows.append(("",avatar,p["nickname"] or "Без имени",p["static_id"] or "Не указан"))
            table=self.detail_table(("Выбор","Фото","Игрок","Static ID"),rows,accessible_name="Получатели независимой выплаты")
            for index in range(len(rows)):
                table.item(index,0).setCheckState(Qt.CheckState.Unchecked)
            form.addRow(table)
        if area is None:
            form.addRow(summary)
        else:
            results=form_for(result_box)
            result_count=label("0")
            result_amount=label("—")
            result_fund=label("—")
            results.addRow("Выбранные участники",result_count)
            results.addRow("Сумма фонда",result_amount)
            results.addRow("Распределяемая сумма",result_fund)
            result_box.addWidget(summary)
            result_box.addWidget(label("Экспорт TXT не означает оплату.","muted"))

        def payload():
            return {key:edit.text() for key,edit in values.items()}|{"members":sorted(selected)}

        def calculate():
            timer.stop()
            if dialog is not None:
                if not dialog.isVisible():
                    return
            elif not area.active or not area.isVisible():
                return
            if area is not None:
                result_count.setText(str(len(selected)))
                result_amount.setText("—")
                result_fund.setText("—")
            if not selected:
                summary.setText("Выберите получателей.")
                return
            params=payload()
            def show(result):
                if payload()!=params:
                    return
                if area is not None:
                    result_amount.setText(f"{params['amount']} $")
                    result_fund.setText(f"{result['fund']} $")
                summary.setText(f"Фонд {result['fund']} $ · Каждому {result['each']} $ · Получателей {len(selected)}\n"
                                f"Остаток фонда {result['fund_remainder']} $ · Остаток суммы {result['remainder']} $\n"
                                +"\n".join(result["problems"][:5]))
            self.read_for_dialog("payout_preview",(guild,),params,guarded(area,show))
        timer=QTimer(dialog or area,interval=300,singleShot=True)
        timer.timeout.connect(calculate)
        def changed(item):
            if item.column()==0:
                member=people[item.row()]["member"]
                if item.checkState()==Qt.CheckState.Checked:
                    selected.add(member)
                else:
                    selected.discard(member)
                timer.start()
        def toggle(member,enabled):
            if enabled:
                selected.add(member)
            else:
                selected.discard(member)
            timer.start()
        if area is None:
            table.itemChanged.connect(changed)
        else:
            for person,chip in zip(people,chips):
                chip.toggled.connect(lambda enabled, member=person["member"]:toggle(member,enabled))
        for edit in values.values():
            edit.textChanged.connect(lambda _:timer.start())

        def filter_rows(term):
            visible=0
            columns=max(1,scroll.viewport().width()//130) if area is not None else 1
            for index,p in enumerate(people):
                haystack=f"{p['nickname']} {p['static_id']}".casefold()
                matches=all(word in haystack for word in term.casefold().split())
                if area is None:
                    table.setRowHidden(index,not matches)
                else:
                    chip=chips[index]
                    choices.removeWidget(chip)
                    chip.setVisible(matches)
                    if matches:
                        choices.addWidget(chip,visible//columns,visible%columns,Qt.AlignmentFlag.AlignLeft)
                        visible+=1
        search.textChanged.connect(filter_rows)
        if area is not None:
            scroll.relayout=lambda:filter_rows(search.text())
        filter_rows("")

        def all_members(enabled):
            selected.clear()
            if enabled:
                selected.update(p["member"] for p in people)
            if area is None:
                with QSignalBlocker(table):
                    for index in range(len(rows)):
                        table.item(index,0).setCheckState(Qt.CheckState.Checked if enabled else Qt.CheckState.Unchecked)
            else:
                for chip in chips:
                    with QSignalBlocker(chip):
                        chip.setChecked(enabled)
            calculate()

        tools=QWidget()
        buttons=QHBoxLayout(tools)
        buttons.setContentsMargins(0,0,0,0)
        buttons.addWidget(self.button("Выбрать всех",lambda:all_members(True)))
        buttons.addWidget(self.button("Снять выбор",lambda:all_members(False)))
        form.addRow(tools)
        def preview():
            params=payload()
            def show(result):
                if result["problems"]:
                    return self.warn("\n".join(result["problems"][:8]))
                def done(row):
                    if dialog is not None:
                        dialog.accept()
                    self.payout_item(guild,row["id"])
                self.network(lambda worker:worker.desktop_payout(guild,"quick_export",operation=request,
                             digest=result["digest"],parameters=params),
                             guarded(area,done),operation="Сформировать TXT")
            self.read_for_dialog("payout_preview",(guild,),params,guarded(area,show))
        if dialog is not None:
            footer=horizontal(dialog.layout())
            footer.addWidget(self.button("История выплат",lambda:self.payout_history_dialog(guild)))
            footer.addWidget(self.button("Сформировать TXT",preview,True))
            dialog.exec()
        else:
            def confirm_export():
                if self.confirm_dialog("Сформировать TXT","Создать ведомость для выбранных получателей? Оплата подтверждается отдельно."):
                    preview()
            result_box.addWidget(self.button("Сформировать TXT",confirm_export))
            self.rc12_footer(("Сбросить",self.rc12_reload_area,False),("Предпросмотр расчёта",calculate,True))

    def payout_snapshot(self,result,*,approve=False):
        from .ui import label
        dlg,form=self.form_dialog("Предпросмотр TXT",size=(750,560))
        form.addRow(label(f"{result['comment']} · Фонд {result['fund']} $ · Каждому {result['each']} $","title"))
        form.addRow(label(f"Остаток фонда {result['fund_remainder']} $ · Остаток суммы {result['remainder']} $","muted"))
        form.addRow(self.detail_table(("Игрок","Static ID","К выплате"),
                    [(r["nickname"],r["static_id"],result["each"]) for r in result["recipients"]],
                    accessible_name="Утверждаемые получатели"))
        form.addRow(label("\n".join(result["text"].splitlines()[:6]),"muted"))
        if approve:
            return self.accept(dlg,form,ok="Сохранить черновик")
        dlg.exec()
        return False

    def payout_history_dialog(self,guild,offset=0,rows=None):
        from .ui import horizontal,label
        if rows is None:
            return self.read_for_dialog("payout_history",(guild,offset),{},
                                        lambda result:self.payout_history_dialog(guild,offset,result))
        dialog,form=self.form_dialog("История самостоятельных выплат",size=(815,550))
        rows=list(rows)
        if rows:
            form.addRow(self.detail_table(("Дата","Причина","Автор","Сумма","Статус"),
                [(self.local_date(r["stamp"]).strftime("%d.%m.%Y %H:%M"),r["comment"],r["actor"],
                  r["total"],SHEET_STATES[r["state"]]) for r in rows[:25]],accessible_name="История выплат",
                open_row=lambda i:self.payout_item(guild,rows[i]["id"])))
        else:
            form.addRow(label("Записей пока нет.","muted"))
        footer=horizontal(dialog.layout())
        for title,delta,visible in (("Назад",-25,offset>0),("Далее",25,len(rows)>25)):
            if visible:
                footer.addWidget(self.button(title,lambda step=delta:(dialog.accept(),self.payout_history_dialog(guild,offset+step))))
        dialog.exec()

    def payout_item(self,guild,number,item=None):
        from .ui import label
        if item is None:
            return self.read_for_dialog("payout_record",(guild,number),{},
                                        lambda result: self.payout_item(guild,number,result))
        state=item["state"]
        dialog,form=self.form_dialog("Самостоятельная выплата",size=(570,445))
        form.addRow(label(f"{SHEET_STATES[state]} · {item['snapshot']['total']} $","title"))
        form.addRow(label("Экспорт сохраняет файл. Подтверждайте оплату после перевода.","muted"))
        form.addRow(self.button("Детализация",lambda:self.payout_snapshot(item["snapshot"])))

        def apply(action):
            path=""
            reason=""
            if action=="export":
                path,_=QFileDialog.getSaveFileName(dialog,"Сохранить TXT",f"payout-{number}.txt","Текст (*.txt)")
                if not path:
                    return
            elif action in ("pay","cancel"):
                prompt = "Фактический перевод выполнен?" if action=="pay" else "Подтвердите, что деньги не переводились."
                if not self.confirm_dialog("Ведомость выплат",prompt):
                    return
            elif not self.confirm_dialog("Утверждение","Зафиксировать этот состав и сумму?"):
                return
            def done(result):
                if path:
                    try:
                        with Path(path).open("xb") as file:
                            file.write(result["snapshot"]["text"].encode("utf-8"))
                    except OSError:
                        self.warn("Файл не записан. Выберите другое имя или скачайте сохранённую копию.")
                dialog.accept()
            self.network(lambda worker:worker.desktop_payout(guild,action,number=number,reason=reason),done,
                         operation="Самостоятельная выплата")

        for key,title,states in (("approve","Утвердить",("draft",)),("export","Скачать TXT",("approved","exported","paid")),
                ("pay","Подтвердить оплату",("exported",)),("cancel","Отменить",("draft","approved","exported"))):
            if state in states:
                form.addRow(self.button(title,lambda op=key:apply(op),key in ("approve","export")))
        dialog.exec()
