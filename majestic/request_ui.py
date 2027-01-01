"""Owner-only review. Content is kept out of logs and Qt settings."""
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QDialog, QTextEdit, QPlainTextEdit, QComboBox
from shiboken6 import isValid

from .private_requests import STATES, TOPICS


def review_requests(window, topic):
    from .ui import label
    guild = window.current_guild()
    if not guild or not window.owner_access():
        return window.warn("Выберите сервер с доступом владельца.")
    dialog, form = window.form_dialog(TOPICS[topic], size=(680,590))
    selector = QComboBox()
    original = QTextEdit(readOnly=True)
    answer = QPlainTextEdit()
    answer.setPlaceholderText("Текст увидит только автор обращения.")
    status = label("", "muted")
    status.setTextFormat(Qt.TextFormat.PlainText)
    state = {"offset":0, "rows":[], "busy":False, "index":-1}

    def valid():
        return isValid(dialog) and dialog.isVisible() and window.current_guild()==guild and window.owner_access()

    def can_leave():
        return not state["busy"] and (not answer.toPlainText() or window.confirm_dialog(
            "Несохранённый ответ", "Отбросить текст ответа?"))

    def close():
        if can_leave():
            QDialog.reject(dialog)

    def selection(index):
        if state["index"]!=index and not can_leave():
            selector.blockSignals(True)
            selector.setCurrentIndex(state["index"])
            selector.blockSignals(False)
            return
        state["index"]=index
        answer.clear()
        display()

    def display():
        row = selector.currentData()
        active = not state["busy"]
        editable = active and bool(row) and row["state"]!="closed"
        start.setEnabled(editable and row["state"]=="received")
        send.setEnabled(editable)
        answer.setEnabled(editable)
        selector.setEnabled(active)
        before.setEnabled(active and state["offset"]>0)
        after.setEnabled(active and len(state["rows"])>5)
        reload.setEnabled(active)
        text = ""
        if row:
            text=f'Участник {row["member"]} · {window.local_date(row["created"]):%d.%m.%Y %H:%M}\n'
            if row["source"]:
                text+=f'Начисление {row["source"]}\n'
            text+=row["body"]
            if row["response"]:
                text+="\n\nОтвет\n"+row["response"]
        original.setPlainText(text)

    def run(action="list",step=0):
        if not valid() or state["busy"]:
            return
        row=selector.currentData()
        offset=max(0,state["offset"]+step)
        if action=="list" and not can_leave():
            return
        if action!="list" and not row:
            return
        params={"offset":offset}
        if action!="list":
            reply=answer.toPlainText().strip() if action=="reply" else None
            if reply is not None and not 1<=len(reply)<=900:
                return status.setText("Введите ответ до 900 символов.")
            if reply and not window.confirm_dialog("Отправить ответ", f"Закрыть обращение №{row['id']} с этим ответом?"):
                return
            params={"number":row["id"],"expected":row["revision"],"response":reply}
        state["busy"]=True
        display()
        status.setText("Проверяем данные…")

        def fail(message):
            state["busy"]=False
            if valid():
                status.setText(str(message))
                display()

        def done(result):
            if not valid():
                return
            state["busy"]=False
            if action=="list":
                if not isinstance(result,list) or any(not isinstance(item,dict) or item.get("topic")!=topic
                        or item.get("state") not in STATES or not {"member","id","body","source","created",
                            "revision","response"}<=item.keys() for item in result):
                    return fail("Не удалось проверить список обращений.")
                state.update(rows=result,offset=offset)
                answer.clear()
                selector.blockSignals(True)
                selector.clear()
                for item in result[:5]:
                    selector.addItem(f'№{item["id"]} · {STATES[item["state"]]} · {item["member"]}',item)
                selector.blockSignals(False)
                selection(selector.currentIndex())
                status.setText(f"Страница {offset//5+1}" if result else "Обращений нет.")
            else:
                expected={"id":row["id"],"revision":row["revision"]+1,"response":params["response"] or "",
                          "state":"closed" if action=="reply" else "working"}
                if result != expected:
                    return fail("Сервер не подтвердил решение. Обновите список.")
                row.update(result)
                selector.setItemData(selector.currentIndex(),row)
                selector.setItemText(selector.currentIndex(),f'№{row["id"]} · {STATES[row["state"]]} · {row["member"]}')
                if action=="reply":
                    answer.clear()
                status.setText("Ответ сохранён и доступен автору." if action=="reply" else "В работе.")
                display()
        window.rc12_request("v42-inbox",lambda worker,g:worker.desktop_inbox(g,topic,**params),done,status,on_error=fail)

    before=window.button("Назад",lambda:run(step=-5))
    after=window.button("Далее",lambda:run(step=5))
    start=window.button("Взять в работу",lambda:run("start"))
    send=window.button("Ответить и закрыть",lambda:run("reply"),True)
    reload=window.button("Обновить",lambda:run())
    form.addRow("Обращение",selector)
    form.addRow(before,after)
    form.addRow(original)
    form.addRow("Ответ",answer)
    form.addRow(status)
    form.addRow(start,send)
    form.addRow(reload,window.button("Закрыть",close))
    selector.currentIndexChanged.connect(selection)
    dialog.reject=close
    watch=QTimer(dialog,interval=200)
    watch.timeout.connect(lambda:None if valid() else QDialog.reject(dialog))
    watch.start()
    display()
    QTimer.singleShot(0,run)
    dialog.exec()
    watch.stop()
    selector.blockSignals(True)
    selector.clear()
    state.clear()
    original.clear()
    answer.clear()
    dialog.deleteLater()
