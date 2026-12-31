"""Native desktop client for the separate Staff HTTPS API."""
import json
import re
import sys
import time
from datetime import datetime

from PySide6.QtCore import QByteArray, QSignalBlocker, QTimer, Qt, QUrl, QUrlQuery
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
                              QLineEdit, QMainWindow, QMessageBox, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem,
                              QVBoxLayout, QWidget)

STYLE = """
QWidget { background:#14161b; color:#f3f4f7; font: 10pt 'Segoe UI'; }
QWidget#sidebar { background:#191c22; }
QLabel#heading { font-size:22pt; font-weight:600; }
QWidget#staffcard {background:#1c1f26;border:1px solid #343944;border-radius:7px;}
QWidget#staffcard QLabel {background:transparent;}
QLabel#metric {font-size:22pt;font-weight:600;}
QPushButton,QLineEdit,QComboBox { background:#242831; border:1px solid #343944; padding:7px; border-radius:5px; }
QPushButton:checked {background:#502b37; border-color:#c52d46;}
QPushButton:disabled {color:#9298a4;}
QPushButton#primary {background:#f3f4f7; color:#14161b;}
QHeaderView::section {background:#1c1f26;color:#f3f4f7;padding:6px;}
QTableWidget {background:#1c1f26;gridline-color:#343944;selection-background-color:#502b37;}
"""
PAGES = {
    "Обзор": ("overview", (("Активных мероприятий", "event_count"), ("Открытых заявок", "open_applications"))),
    "Состав семьи": ("directory", (("Discord ID", "id"), ("Никнейм", "nickname"), ("Static ID", "static_id"))),
    "Обычные сборы": ("events/regular", (("№", "id"), ("Сбор", "title"), ("Начало", "starts"), ("Записано", "registered"))),
    "Капты": ("events/capt", (("№", "id"), ("Капт", "title"), ("Начало", "starts"), ("Записано", "registered"))),
    "Рекрутинг": ("work/recruitment", (("№", "id"), ("Участник", "member"), ("Ник", "nick"),
                                       ("Статус", "status"), ("Подано", "created"))),
    "Повышения": ("work/promotions", (("№", "id"), ("Участник", "member"), ("Ранг", "rank"),
                                       ("Статус", "state"), ("Подано", "stamp"))),
    "Должности": ("work/duties", (("Участник", "member"), ("Никнейм", "nickname"), ("Должности", "duties"))),
    "Взыскания": ("work/sanctions", (("№", "id"), ("Участник", "member"), ("Статус", "state"),
                                      ("Подтверждено", "confirmed"), ("Выдано", "stamp"))),
    "Апелляции": ("work/appeals", (("№", "id"), ("Участник", "member"), ("Статус", "state"),
                                    ("Причина", "note"), ("Подано", "stamp"))),
    "Передачи ресурсов": ("claims", (("№", "id"), ("Взыскание", "sanction"), ("Количество", "amount"),
                                     ("Комментарий", "note"), ("Подано", "stamp"))),
    "Отпуска": ("leave", (("№", "id"), ("Участник", "member"), ("Начало", "starts"), ("До", "ends"),
                         ("Статус", "status"), ("Причина", "reason"))),
    "Статистика": ("work/statistics", (("Категория · 30 дней", "kind"), ("Посещения", "visits"),
                                       ("Ожидаемые", "eligible"), ("Явка", "rate"))),
    "Финансы": ("work/finance", (("Начислено", "accrued"), ("Оплачено", "paid"),
                                 ("К выплате", "reserved"), ("Без расчёта", "unpriced"))),
    "Публикации": ("work/publications", (("№", "id"), ("Заголовок", "title"), ("Канал", "channel"),
                                         ("Дата", "stamp"), ("Состояние", "state"))),
    "Журналы": ("work/journal", (("Категория", "area"), ("Время", "stamp"), ("Автор", "actor"),
                                  ("Участник", "member"), ("Действие", "action"), ("Подробности", "detail"))),
    "Голосовая активность": ("voice", (("Участник", "member"), ("Из", "previous"), ("В", "channel"),
                                     ("Время", "stamp"), ("Длительность, с", "duration"))),
}
GROUPS = {
    "Семья": ("Обзор", "Состав семьи", "Обычные сборы", "Капты", "Рекрутинг"),
    "Персонал": ("Повышения", "Должности", "Взыскания", "Передачи ресурсов", "Апелляции", "Отпуска"),
    "Рабочие разделы": ("Статистика", "Финансы", "Публикации", "Журналы", "Голосовая активность"),
}
OPERATIONS = {
    "Обычные сборы": ("events", {"Закрыть запись": "quiet", "Открыть запись": "open",
                                  "Завершить сбор": "completed", "Отменить сбор": "cancelled"}),
    "Капты": ("events", {"Закрыть запись": "quiet", "Открыть запись": "open", "Отменить капт": "cancelled"}),
    "Рекрутинг": ("recruitment", {"Назначить собеседование": "interview", "Завершить собеседование": "finish_interview",
                                  "Принять": "accepted", "Отклонить": "rejected"}),
    "Повышения": ("promotions", {"Отклонить заявку": "reject"}),
    "Взыскания": ("sanctions", {"Снять взыскание": "remove"}),
    "Апелляции": ("appeals", {"Одобрить": "approve", "Отклонить": "reject"}),
}

LEAVE_STATUS = {"pending": "На рассмотрении", "scheduled": "Запланирован", "active": "Активен",
                "completed": "Завершён", "rejected": "Отклонён", "cancelled": "Отменён"}


def staff_origin(text):
    url = QUrl(text.strip(), QUrl.ParsingMode.StrictMode)
    if (not url.isValid() or url.scheme() != "https" or not url.host() or url.userName()
            or url.password() or url.path() not in ("", "/") or url.hasQuery() or url.hasFragment()
            or "@" in url.authority()):
        raise ValueError("Укажите HTTPS-адрес Staff, например https://staff.example:8444")
    return url


class StaffWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Cramer Staff")
        self.resize(1200, 760)
        self.setStyleSheet(STYLE)
        self.http = QNetworkAccessManager(self)
        self.http.setTransferTimeout(12000)
        self.token = ""
        self.attempt = None
        self.generation = 0
        self.load_generation = 0
        self.page = "Обзор"
        self.rows = []
        root = QWidget()
        self.setCentralWidget(root)
        horizontal = QHBoxLayout(root)
        sidebar = QWidget(objectName="sidebar")
        sidebar.setFixedWidth(228)
        nav = QVBoxLayout(sidebar)
        nav.addWidget(QLabel("CRAMER STAFF"))
        self.guild = QComboBox()
        self.guild.currentIndexChanged.connect(self.reload)
        nav.addWidget(self.guild)
        self.buttons = {}
        self.group_labels = []
        for group, titles in GROUPS.items():
            label = QLabel(group)
            self.group_labels.append(label)
            nav.addWidget(label)
            for title in titles:
                button = QPushButton(title, checkable=True)
                button.clicked.connect(lambda _, page=title: self.select(page))
                nav.addWidget(button)
                self.buttons[title] = button
        nav.addStretch()
        self.logout = QPushButton("Выйти")
        self.logout.clicked.connect(self.sign_out)
        nav.addWidget(self.logout)
        scroll = QScrollArea()
        scroll.setFixedWidth(246)
        scroll.setWidgetResizable(True)
        scroll.setWidget(sidebar)
        horizontal.addWidget(scroll)
        body = QVBoxLayout()
        horizontal.addLayout(body, 1)
        self.heading = QLabel("Вход в Cramer Staff", objectName="heading")
        body.addWidget(self.heading)
        self.endpoint = QLineEdit(placeholderText="https://staff.example:8444")
        body.addWidget(self.endpoint)
        self.login = QPushButton("Войти через Discord", objectName="primary")
        self.login.clicked.connect(self.sign_in)
        body.addWidget(self.login)
        self.cancel = QPushButton("Отменить вход")
        self.cancel.clicked.connect(self.sign_out)
        body.addWidget(self.cancel)
        self.status = QLabel("Укажите адрес сервера Staff.")
        self.status.setWordWrap(True)
        body.addWidget(self.status)
        self.search = QLineEdit(maxLength=100, placeholderText="Искать по действию, автору или участнику")
        self.search.returnPressed.connect(self.reload)
        body.addWidget(self.search)
        self.dashboard = QWidget()
        dashboard = QVBoxLayout(self.dashboard)
        dashboard.setContentsMargins(0, 0, 0, 0)
        grid = QGridLayout()
        dashboard.addLayout(grid)
        self.metrics = {}
        for index, (key, text) in enumerate((("members", "Участники"), ("promotions", "Заявки на повышение"),
                ("sanctions", "Активные взыскания"), ("leave", "Активные отпуска"),
                ("event_count", "Активные мероприятия"), ("open_applications", "Заявки рекрутинга"))):
            card = QWidget(objectName="staffcard")
            content = QVBoxLayout(card)
            content.addWidget(QLabel(text))
            metric = QLabel("—", objectName="metric")
            content.addWidget(metric)
            self.metrics[key] = metric
            grid.addWidget(card, index // 3, index % 3)
        self.upcoming = QLabel()
        self.upcoming.setWordWrap(True)
        self.upcoming.setTextFormat(Qt.TextFormat.PlainText)
        dashboard.addWidget(QLabel("Ближайшие мероприятия"))
        dashboard.addWidget(self.upcoming)
        dashboard.addStretch(1)
        body.addWidget(self.dashboard, 1)
        self.table = QTableWidget()
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        body.addWidget(self.table, 1)
        actions = QHBoxLayout()
        body.addLayout(actions)
        self.actions = {}
        for label, callback in (("Обновить", self.reload), ("Скриншот", self.show_evidence),
                                ("Одобрить", lambda: self.decide("approve")),
                                ("Отклонить", lambda: self.decide("reject")),
                                ("Продлить", lambda: self.decide("extend")),
                                ("Завершить", lambda: self.decide("finish")),
                                ("Действие…", self.run_operation)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            actions.addWidget(button)
            self.actions[label] = button
        self.update_state()

    def update_state(self):
        signed_in = bool(self.token)
        for widget in (self.guild, self.logout, self.table, *self.buttons.values(), *self.group_labels):
            widget.setVisible(signed_in)
        self.endpoint.setVisible(not signed_in)
        self.login.setVisible(not signed_in and self.attempt is None)
        self.cancel.setVisible(not signed_in and self.attempt is not None)
        self.dashboard.setVisible(signed_in and self.page == "Обзор")
        self.table.setVisible(signed_in and self.page != "Обзор")
        self.search.setVisible(signed_in and self.page != "Обзор")
        self.search.setPlaceholderText("Поиск по журналу" if self.page == "Журналы" else
                                       "Поиск по загруженным записям")
        for label, button in self.actions.items():
            visible = label == "Обновить" or (self.page == "Передачи ресурсов" and label in (
                "Скриншот", "Одобрить", "Отклонить")) or (self.page == "Отпуска" and label != "Скриншот")
            if label == "Скриншот" and self.page == "Повышения":
                visible = True
            if label == "Действие…":
                visible = self.page in OPERATIONS
            button.setVisible(signed_in and visible)

    def request(self, path, done, *, method="GET", data=None, token=None, query=None, raw=False, pending=False):
        generation = self.generation
        url = QUrl(self.origin)
        url.setPath("/staff/" + path)
        if query:
            params = QUrlQuery()
            for key, value in query.items():
                params.addQueryItem(key, value)
            url.setQuery(params)
        request = QNetworkRequest(url)
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        credential = self.token if token is None else token
        if credential:
            request.setRawHeader(b"Authorization", b"Bearer " + credential.encode("ascii"))
        if method == "POST":
            request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
            reply = self.http.post(request, QByteArray(json.dumps(data or {}).encode()))
        else:
            reply = self.http.get(request)

        def finish():
            body = bytes(reply.readAll())
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            reply.deleteLater()
            if generation != self.generation:
                return
            if status in (200, 202, 204):
                try:
                    result = body if raw else json.loads(body) if body else None
                    done(result)
                except (KeyError, TypeError, ValueError, OverflowError, OSError):
                    if pending or path == "guilds":
                        self.sign_out(send=False)
                    self.status.setText("Некорректный ответ сервера Staff.")
                return
            if status == 401 or pending:
                self.sign_out(send=False)
            messages = {401: "Сессия истекла или отозвана.", 403: "Доступ запрещён. Проверьте роль в Discord.",
                        404: "Запись или доказательство недоступны.", 409: "Запись изменилась или действие недоступно."}
            self.status.setText(messages.get(status, "Сервер Staff недоступен или не прошёл проверку HTTPS."))

        reply.finished.connect(finish)

    def sign_in(self):
        try:
            self.origin = staff_origin(self.endpoint.text())
        except ValueError as error:
            self.status.setText(str(error))
            return
        self.attempt = {}
        self.update_state()
        self.status.setText("Открываем вход через Discord…")

        def started(reply):
            if not isinstance(reply, dict) or not all(
                    isinstance(reply.get(key), str) and re.fullmatch(r"[A-Za-z0-9_-]+", reply[key])
                    for key in ("state", "client_key")):
                raise ValueError
            url = QUrl(reply["authorize"], QUrl.ParsingMode.StrictMode)
            if (not url.isValid() or url.scheme() != "https" or url.host() != "discord.com"
                    or url.port(-1) not in (-1, 443) or url.path() != "/oauth2/authorize"
                    or "@" in url.authority()):
                self.sign_out(send=False)
                self.status.setText("Сервер вернул недопустимый адрес Discord.")
                return
            self.attempt = {"state": reply["state"], "key": reply["client_key"], "until": time.monotonic()+300}
            if not QDesktopServices.openUrl(url):
                self.sign_out(send=False)
                self.status.setText("Не удалось открыть системный браузер.")
                return
            self.status.setText("Подтвердите доступ в открывшемся браузере.")
            self.poll()

        self.request("login", started, method="POST", token="", pending=True)

    def poll(self):
        if not self.attempt:
            return
        if time.monotonic() >= self.attempt["until"]:
            self.sign_out(send=False)
            self.status.setText("Время ожидания входа истекло.")
            return

        def completed(payload):
            if not isinstance(payload, dict):
                raise ValueError
            if payload.get("pending") is True:
                attempt = self.attempt
                QTimer.singleShot(1500, lambda: self.poll() if self.attempt is attempt else None)
            else:
                if not isinstance(payload.get("token"), str) or not re.fullmatch(r"[A-Za-z0-9_-]+", payload["token"]):
                    raise ValueError
                self.token = payload["token"]
                self.attempt = None
                self.update_state()
                self.request("guilds", self.load_guilds)

        self.request("session", completed, method="POST", token=self.attempt["key"],
                     query={"state": self.attempt["state"]}, pending=True)

    def load_guilds(self, guilds):
        if not isinstance(guilds, list) or not all(
                isinstance(guild, dict) and isinstance(guild.get("name"), str)
                and isinstance(guild.get("id"), str) and re.fullmatch("[0-9]+", guild["id"])
                for guild in guilds):
            raise ValueError
        with QSignalBlocker(self.guild):
            self.guild.clear()
            for guild in guilds:
                self.guild.addItem(guild["name"], guild["id"])
        if not guilds:
            self.sign_out(send=False)
            self.status.setText("Нет доступных серверов.")
        else:
            self.select("Обзор")

    def sign_out(self, *, send=True):
        token = self.token
        self.generation += 1
        self.load_generation += 1
        self.token = ""
        self.attempt = None
        self.guild.clear()
        self.table.clear()
        self.search.clear()
        self.rows = []
        for metric in self.metrics.values():
            metric.setText("—")
        self.upcoming.clear()
        self.heading.setText("Вход в Cramer Staff")
        self.status.setText("Сессия закрыта.")
        self.update_state()
        if token and send:
            self.request("logout", lambda _: None, method="POST", token=token)

    def select(self, page):
        self.page = page
        for label, button in self.buttons.items():
            button.setChecked(label == page)
        self.heading.setText(page)
        self.update_state()
        self.reload()

    def guild_path(self):
        return f"guilds/{self.guild.currentData()}"

    def reload(self):
        if not self.token or not self.guild.currentData():
            return
        self.load_generation += 1
        version = self.load_generation
        self.rows = []
        self.table.setRowCount(0)
        self.status.setText("Загрузка…")
        endpoint, fields = PAGES[self.page]
        query = self.search.text().strip()

        def display(payload):
            if version != self.load_generation:
                return
            if self.page == "Обзор":
                if not isinstance(payload, dict):
                    raise ValueError
                for key, metric in self.metrics.items():
                    value = payload.get(key)
                    metric.setText("—" if value is None else str(value))
                events = payload.get("events", [])
                self.upcoming.setText("\n".join(f"{row['title']} · {datetime.fromtimestamp(row['starts']):%d.%m %H:%M}"
                                                for row in events[:5]) or "Нет активных мероприятий.")
                self.status.setText("Обзор обновлён.")
                return
            rows = [payload] if isinstance(payload, dict) else payload
            if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                raise ValueError
            if query and self.page != "Журналы":
                needle = query.casefold()
                rows = [row for row in rows
                        if any(needle in str(row.get(key, "")).casefold() for _, key in fields)]
            self.rows = rows
            self.table.setColumnCount(len(fields))
            self.table.setHorizontalHeaderLabels([label for label, key in fields])
            self.table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                for column, (_, key) in enumerate(fields):
                    value = row.get(key)
                    if key in ("starts", "stamp", "ends", "created") and value is not None:
                        value = datetime.fromtimestamp(value - (key == "ends")).strftime("%d.%m.%Y %H:%M")
                    elif key == "status":
                        value = LEAVE_STATUS.get(value, value)
                    self.table.setItem(index, column, QTableWidgetItem(str(value) if value is not None else "—"))
            self.table.resizeColumnsToContents()
            self.status.setText(f"Строк: {len(rows)}" if rows else "Записей нет.")

        if self.page == "Журналы" and query:
            self.request(f"{self.guild_path()}/{endpoint}", display, query={"q": query})
        else:
            self.request(f"{self.guild_path()}/{endpoint}", display)

    def selected(self):
        index = self.table.currentRow()
        if 0 <= index < len(self.rows):
            return self.rows[index]
        self.status.setText("Выберите запись.")
        return None

    def show_evidence(self):
        row = self.selected()
        if row is None:
            return

        version = self.load_generation
        path = self.guild_path()

        def display(image):
            if version != self.load_generation:
                return
            picture = QPixmap()
            if not picture.loadFromData(image, "PNG"):
                self.status.setText("Скриншот не читается.")
                return
            dialog = QDialog(self)
            dialog.setWindowTitle("Скриншот доказательства")
            layout = QVBoxLayout(dialog)
            label = QLabel()
            label.setPixmap(picture.scaled(1050, 700, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation))
            layout.addWidget(label)
            dialog.exec()

        if self.page != "Повышения":
            self.request(f"{path}/claims/{row['id']}/evidence", display, raw=True)
            return

        base = f"{path}/promotions/{row['id']}/evidence"

        def choose(indexes):
            if version != self.load_generation:
                return
            if not indexes:
                self.status.setText("Сохранённых скриншотов по заявке нет.")
                return
            options = {f"Ручное условие №{index + 1}": index for index in indexes}
            label, accepted = QInputDialog.getItem(self, "Доказательства повышения",
                                                    "Условие", list(options), editable=False)
            if accepted and version == self.load_generation:
                self.request(f"{base}/{options[label]}", display, raw=True)

        self.request(base, choose)

    def run_operation(self):
        row = self.selected()
        if row is None:
            return
        version, guild_path = self.load_generation, self.guild_path()
        section, choices = OPERATIONS[self.page]
        caption, accepted = QInputDialog.getItem(self, "Действие", "Выберите операцию", list(choices), editable=False)
        if not accepted:
            return
        action = choices[caption]
        if section == "events":
            confirmed = QMessageBox.question(self, "Подтвердить", f"{caption} для мероприятия №{row['id']}?")
            if confirmed != QMessageBox.StandardButton.Yes:
                return
            reason = ""
        else:
            reason, accepted = QInputDialog.getText(self, caption, "Причина решения")
            if not accepted:
                return
        if version != self.load_generation:
            return
        self.request(f"{guild_path}/work/{section}/{row['id']}", lambda _: self.reload(),
                     method="POST", data={"action": action, "reason": reason})

    def decide(self, action):
        row = self.selected()
        if row is None:
            return
        version, guild_path, page = self.load_generation, self.guild_path(), self.page
        reason, confirmed = QInputDialog.getText(self, "Решение", "Причина")
        if not confirmed:
            return
        if page == "Отпуска":
            data = {"action": action, "revision": row["revision"], "reason": reason}
            if action == "extend":
                date, confirmed = QInputDialog.getText(self, "Продление", "Последний день · ГГГГ-ММ-ДД")
                if not confirmed:
                    return
                data["end_date"] = date
            path = f"leave/{row['id']}/decision"
        else:
            data = {"approve": action == "approve", "reason": reason}
            path = f"claims/{row['id']}/decision"
        if version == self.load_generation:
            self.request(f"{guild_path}/{path}", lambda _: self.reload(), method="POST", data=data)


def main():
    app = QApplication(sys.argv)
    window = StaffWindow()
    window.show()
    if "--smoke-test" in sys.argv:
        QTimer.singleShot(250, app.quit)
    return app.exec()
