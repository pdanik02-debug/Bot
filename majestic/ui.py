"""Garpi Helper 2.1 desktop presentation."""
import asyncio
import calendar
import csv
import json
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.request import urlopen
from zoneinfo import ZoneInfo

from PySide6.QtCore import QDate, QDateTime, QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPainter
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDateEdit, QDateTimeEdit, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
    QLayout, QLineEdit, QListWidget, QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton,
    QScrollArea, QSpinBox, QStackedWidget, QStyle, QSystemTrayIcon, QTabWidget, QTextEdit,
    QVBoxLayout, QWidget,
)

from .app import SERVICE, Window as BaseWindow
from .bot import STATES
from .workspace import attendance_rate, date_bounds, percentage

PAGES = ("Главная", "Сборы", "Календарь", "История", "Состав семьи", "Коллеры",
         "Статистика", "Шаблоны", "Каналы и права", "Оформление", "Подключения",
         "Настройки", "Журнал действий")
MONTHS = ("Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август",
          "Сентябрь", "Октябрь", "Ноябрь", "Декабрь")
CHANNEL_KEYS = {"public": "Канал игроков", "control": "Канал коллеров", "history": "История",
                "stats": "Статистика", "audit": "Журнал", "voice": "Голосовой канал"}
ROLE_KEYS = {"family": "Семья", "caller": "Коллеры", "lead": "Руководство", "admin": "Администраторы"}
STYLE = """
QWidget { background: #18181b; color: #f4f4f5; font: 14px 'Segoe UI'; }
QWidget#sidebar, QListWidget#navigation { background: #202024; }
QListWidget { border: 0; outline: 0; }
QListWidget#navigation::item { padding: 12px 14px; border-radius: 9px; }
QListWidget#navigation::item:selected { background: #54212a; color: #ff5365; }
QLabel { background: transparent; }
QLabel#heading { font-size: 32px; font-weight: bold; color: #ff5365; }
QLabel#brand { font-size: 23px; font-weight: bold; color: #ff5365; }
QLabel#title { font-size: 18px; font-weight: bold; }
QLabel#metric { color: #ff5365; font-size: 29px; font-weight: bold; }
QLabel#muted { color: #a1a1aa; }
QLabel#avatar { background: #3c3c45; color: #ff5365; border-radius: 20px; font-weight: bold; }
QFrame#card { background: #28282e; border-radius: 11px; }
QPushButton { background: #3e3e46; border: 0; border-radius: 7px; padding: 7px 13px; }
QPushButton#primary { background: #a72134; }
QPushButton#day { background: #28282e; text-align: left; }
QPushButton#selectedDay { background: #a72134; text-align: left; }
QPushButton:hover { background: #54212a; }
QPushButton:focus, QLineEdit:focus, QComboBox:focus { border: 1px solid #ff5365; }
QPushButton:disabled { color: #a1a1aa; }
QLineEdit, QComboBox, QDateEdit, QDateTimeEdit, QSpinBox, QTextEdit {
 background: #28282e; border: 1px solid #36363e; border-radius: 7px; padding: 6px 9px;
}
QScrollArea { border: 0; }
QProgressBar { border: 0; background: #44444c; border-radius: 4px; }
QProgressBar::chunk { background: #ff5365; border-radius: 4px; }
QTabWidget::pane { border: 0; }
QTabBar::tab { background: #3e3e46; padding: 8px 16px; margin-right: 6px; border-radius: 6px; }
QTabBar::tab:selected { background: #a72134; }
"""


def label(text, role=None):
    item = QLabel(str(text))
    item.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        item.setObjectName(role)
    item.setWordWrap(True)
    return item


def frame(horizontal=False):
    widget = QFrame()
    widget.setObjectName("card")
    box = QHBoxLayout(widget) if horizontal else QVBoxLayout(widget)
    box.setContentsMargins(16, 13, 16, 13)
    box.setSpacing(6)
    return widget, box


def horizontal(parent):
    layout = QHBoxLayout()
    layout.setSpacing(12)
    parent.addLayout(layout)
    return layout


def wrap(page):
    area = QScrollArea()
    area.setWidgetResizable(True)
    body = QWidget()
    box = QVBoxLayout(body)
    box.setContentsMargins(22, 20, 22, 20)
    box.setSpacing(14)
    box.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
    area.setWidget(body)
    page.addWidget(area)
    return box


def clear(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout():
            clear(item.layout())


class Bars(QWidget):
    def __init__(self):
        super().__init__()
        self.data = []
        self.setMinimumHeight(195)

    def set_data(self, data):
        self.data = data[-14:]
        self.setAccessibleName("График: " + ", ".join(f"{key} {value:.0%}" for key, value in self.data))
        self.update()

    def paintEvent(self, _event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QColor("#a1a1aa"))
            if not self.data:
                painter.drawText(4, 38, "Нет данных за выбранный период")
                return
            column = (self.width() - 12) // len(self.data)
            height = self.height() - 34
            for i, (key, value) in enumerate(self.data):
                x = 6 + i * column + column // 5
                bar = max(2, round(height * value))
                painter.setBrush(QColor("#e6344e"))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(x, height - bar, max(4, column * 3 // 5), bar, 4, 4)
                painter.setPen(QColor("#a1a1aa"))
                painter.drawText(x, height + 21, key)


class GarpiWindow(BaseWindow):
    def __init__(self, store, directory, *, smoke=False):
        QMainWindow.__init__(self)
        self.store, self.directory = store, directory
        self.worker = self.job = None
        self.restart = self.exit_requested = False
        self.status, self.telegram_status = "Остановлен", "Не подключён"
        self.preferences = QSettings("Majestic", "FamilyControl")
        self.inventory = {}
        self.selected = None
        self.month = date.today().replace(day=1)
        self.day = date.today()
        self.filters = {}
        self.avatar_cache = {}
        self.avatar_pending = set()
        self.profile_key = None
        self.setWindowTitle("Garpi Helper 2.1")
        self.setMinimumSize(760, 520)
        self.resize(1280, 820)
        icon = self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
        self.setWindowIcon(icon)
        root = QWidget()
        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(234)
        menu = QVBoxLayout(sidebar)
        menu.setContentsMargins(13, 18, 13, 16)
        menu.addWidget(label("GARPI HELPER", "brand"))
        menu.addWidget(label("ВЕРСИЯ 2.1", "muted"))
        self.nav = QListWidget()
        self.nav.setObjectName("navigation")
        self.nav.addItems(PAGES)
        menu.addWidget(self.nav, 1)
        self.discord_badge = label(self.status, "muted")
        self.telegram_badge = label(self.telegram_status, "muted")
        menu.addWidget(self.discord_badge)
        menu.addWidget(self.telegram_badge)
        shell.addWidget(sidebar)
        self.stack = QStackedWidget()
        shell.addWidget(self.stack, 1)
        self.setCentralWidget(root)
        self.layouts = {}
        self.bodies = {}
        for page in PAGES:
            pane = QWidget()
            outer = QVBoxLayout(pane)
            outer.setContentsMargins(0, 0, 0, 0)
            box = wrap(outer)
            box.addWidget(label(page, "heading"))
            self.layouts[page] = box
            body = QVBoxLayout()
            body.setSpacing(12)
            box.addLayout(body)
            box.addStretch(1)
            self.bodies[page] = body
            self.stack.addWidget(pane)
        self.setup_home()
        for page in ("Сборы", "История", "Состав семьи", "Коллеры"):
            self.setup_list(page)
        self.setup_calendar()
        self.setup_stats()
        self.setup_channels()
        self.setup_design()
        self.setup_connections()
        self.setup_settings()
        self.setup_logs()
        self.templates_body = QGridLayout()
        self.templates_body.setSpacing(12)
        self.bodies["Шаблоны"].addWidget(self.button("+ Создать шаблон", lambda: self.template_dialog(), True),
                                        alignment=Qt.AlignmentFlag.AlignRight)
        self.bodies["Шаблоны"].addLayout(self.templates_body)
        self.tray = QSystemTrayIcon(icon, self)
        tray_menu = QMenu(self)
        tray_menu.addAction("Открыть", self.showNormal)
        tray_menu.addAction("Выход", self.quit)
        self.tray.setContextMenu(tray_menu)
        self.tray.activated.connect(self.tray_clicked)
        if QSystemTrayIcon.isSystemTrayAvailable() and not smoke:
            self.tray.show()
        self.nav.currentRowChanged.connect(self.navigate)
        self.nav.setCurrentRow(0)
        self.timer = QTimer(self, interval=5000)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        if not smoke and sys.platform == "win32":
            if self.preferences.value("autostart_bot", False, type=bool):
                QTimer.singleShot(0, self.start_bot)
            elif not self.preferences.value("setup_shown", False, type=bool):
                QTimer.singleShot(0, self.first_run)
            self.daily_backup()

    def current_guild(self):
        return self.selected or next(iter(self.inventory), None) or next(iter(self.store.guild_ids()), None)

    def zone(self):
        return ZoneInfo(self.store.settings(self.current_guild())["zone"])

    def local_date(self, stamp):
        return datetime.fromtimestamp(stamp, self.zone())

    def navigate(self, index):
        if index >= 0:
            self.stack.setCurrentIndex(index)
            self.refresh()

    def go(self, name):
        self.nav.setCurrentRow(PAGES.index(name))

    def network(self, make, done=lambda _: None):
        worker = self.worker
        if not worker or not worker.loop or not worker.bot:
            QMessageBox.information(self, SERVICE, "Сначала подключите Discord-бота.")
            return
        def run():
            future = asyncio.run_coroutine_threadsafe(make(worker), worker.loop)
            return future.result(timeout=45)
        self.submit(run, done)

    def set_state(self, state):
        super().set_state(state)
        if state == "Подключён":
            QTimer.singleShot(500, lambda: self.load_inventory(quiet=True))

    def refresh(self):
        self.discord_badge.setText(f"● Discord · {self.status}")
        self.telegram_badge.setText(f"● Telegram · {self.telegram_status}")
        self.discord_badge.setStyleSheet("color:#4ee38a" if self.status == "Подключён" else "")
        self.telegram_badge.setStyleSheet("color:#4ee38a" if self.telegram_status == "Подключён" else "")
        page = PAGES[self.stack.currentIndex()]
        if page == "Главная":
            self.draw_home()
        elif page in self.filters:
            if page != "Состав семьи" or self.profile_key is None:
                self.draw_list(page)
        elif page == "Календарь":
            self.draw_calendar()
        elif page == "Статистика":
            self.draw_stats()
        elif page == "Шаблоны":
            self.draw_templates()
        elif page == "Журнал действий":
            self.draw_logs()
        elif page == "Подключения":
            self.connection_status["Discord"].setText(self.status)
            self.connection_status["Telegram"].setText(self.telegram_status)
            self.connection_summaries["Discord"].setText(f"{self.status} · Проверить соединение и права")
            self.connection_summaries["Telegram"].setText(f"{self.telegram_status} · Подключение через BotFather")

    def metric_card(self, parent, title, value, page=None):
        card, box = frame()
        box.addWidget(label(title, "title"))
        box.addWidget(label(value, "metric"))
        if page:
            box.addWidget(self.button("Открыть", lambda: self.go(page)))
        parent.addWidget(card, 1)

    def setup_home(self):
        body = self.bodies["Главная"]
        controls = horizontal(body)
        self.start_button = self.button("Запустить", self.start_bot, True)
        self.stop_button = self.button("Остановить", self.stop_bot)
        self.restart_button = self.button("Перезапустить", self.restart_bot)
        controls.addStretch()
        for button in (self.start_button, self.stop_button, self.restart_button):
            controls.addWidget(button)
        self.controls()
        self.home_metrics = horizontal(body)
        chart, box = frame()
        box.addWidget(label("Посещаемость", "title"))
        box.addWidget(label("Последние 7 дней", "muted"))
        self.home_chart = Bars()
        box.addWidget(self.home_chart)
        body.addWidget(chart)
        self.home_details = horizontal(body)

    def series(self, rows, first, last):
        buckets = {}
        for row in rows:
            if row["state"] == "completed" and row["eligible"]:
                buckets.setdefault(self.local_date(row["starts"]).date(), []).append(row)
        if not buckets:
            return []
        first = max(first, last - timedelta(days=13))
        return [((day := first + timedelta(days=i)).strftime("%d.%m"),
                 attendance_rate(buckets.get(day, [])) or 0.0) for i in range((last-first).days + 1)]

    def draw_home(self):
        rows = self.store.event_cards(self.current_guild())
        today = datetime.now(self.zone()).date()
        directory = self.store.directory(self.current_guild())
        active = [row for row in rows if row["state"] == "active"]
        upcoming = next((row for row in active if self.local_date(row["starts"]).date() >= today), None)
        clear(self.home_metrics)
        self.metric_card(self.home_metrics, "Состав семьи", len(directory), "Состав семьи")
        self.metric_card(self.home_metrics, "Активные сборы", len(active), "Сборы")
        self.metric_card(self.home_metrics, "Посещаемость", percentage(attendance_rate(rows)), "Статистика")
        self.metric_card(self.home_metrics, "Коллеры", sum(row["caller"] for row in directory), "Коллеры")
        self.home_chart.set_data(self.series(rows, today-timedelta(days=6), today))
        clear(self.home_details)
        card, box = frame()
        box.addWidget(label("Ближайший сбор", "title"))
        if upcoming:
            box.addWidget(label(f"{upcoming['title']} · {self.local_date(upcoming['starts']):%d.%m %H:%M} · "
                                f"{upcoming['registered']}/{upcoming['capacity']}", "muted"))
            bar = QProgressBar()
            bar.setTextVisible(False)
            bar.setFixedHeight(7)
            bar.setRange(0, upcoming["capacity"])
            bar.setValue(upcoming["registered"])
            box.addWidget(bar)
            box.addWidget(self.button("Открыть сбор", lambda: self.event_dialog(upcoming["id"])))
        else:
            box.addWidget(label("Предстоящих сборов нет", "muted"))
        box.addStretch()
        self.home_details.addWidget(card, 1)
        card, box = frame()
        box.addWidget(label("Последние действия", "title"))
        for row in self.store.audit(self.current_guild())[:4]:
            box.addWidget(label(f"{self.local_date(row['stamp']):%H:%M} · {row['action']}", "muted"))
        if box.count() == 1:
            box.addWidget(label("Действий пока нет", "muted"))
        box.addStretch()
        self.home_details.addWidget(card, 1)

    def row_card(self, parent, title, subtitle, value, action=None, avatar_url=""):
        card, box = frame(True)
        card.setMinimumHeight(68)
        avatar = label(title.strip()[:1].upper() or "•", "avatar")
        avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        avatar.setFixedSize(40, 40)
        box.addWidget(avatar)
        self.show_avatar(avatar, avatar_url)
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(label(title, "title"))
        text.addWidget(label(subtitle, "muted"))
        box.addLayout(text, 1)
        if value:
            badge = label(value)
            badge.setStyleSheet("color:#ff5365")
            box.addWidget(badge)
        if action:
            button = self.button("›", action)
            button.setAccessibleName(f"Открыть {title}")
            box.addWidget(button)
        parent.addWidget(card)

    def show_avatar(self, widget, url):
        if not url.startswith(("https://cdn.discordapp.com/", "https://media.discordapp.net/")):
            return
        from PySide6.QtGui import QPixmap
        if url in self.avatar_cache:
            widget.setPixmap(self.avatar_cache[url])
            return
        if url in self.avatar_pending or len(self.avatar_pending) > 16:
            return
        from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest
        if not hasattr(self, "avatar_network"):
            self.avatar_network = QNetworkAccessManager(self)
        request = QNetworkRequest(QUrl(url))
        request.setTransferTimeout(6000)
        reply = self.avatar_network.get(request)
        self.avatar_pending.add(url)

        def finish():
            self.avatar_pending.discard(url)
            icon = QPixmap()
            if icon.loadFromData(reply.readAll()):
                icon = icon.scaled(40, 40, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
                if len(self.avatar_cache) > 400:
                    self.avatar_cache.clear()
                self.avatar_cache[url] = icon
                from shiboken6 import isValid
                if isValid(widget):
                    widget.setPixmap(icon)
            reply.deleteLater()
        reply.finished.connect(finish)

    def setup_list(self, page):
        body = self.bodies[page]
        bar = horizontal(body)
        search = QLineEdit()
        search.setPlaceholderText("Поиск по названию, нику или статику")
        bar.addWidget(search, 1)
        bar.addWidget(self.button("Фильтры", lambda: self.list_filter_dialog(page), True))
        if page == "Сборы":
            bar.addWidget(self.button("+ Создать сбор", lambda: self.event_form(), True))
        elif page == "Состав семьи":
            bar.addWidget(self.button("Синхронизировать", self.load_inventory))
        content = QVBoxLayout()
        body.addLayout(content)
        self.filters[page] = {"search": search, "body": content, "toolbar": bar}
        search.textChanged.connect(lambda: self.draw_list(page))

    def list_filter_dialog(self, page):
        current = self.filters[page]
        dialog, form = self.form_dialog("Фильтры")
        if page in ("Сборы", "История"):
            status = self.combo([("Все", ""), ("Открыт", "active"), ("Завершён", "completed"), ("Отменён", "cancelled")])
            kind = QLineEdit(current.get("kind", ""))
            organizer = QLineEdit(current.get("organizer", ""))
            days = QSpinBox()
            days.setRange(0, 3650)
            days.setValue(current.get("days", 0))
            days.setSpecialValueText("Всё время")
            status.setCurrentIndex(max(0, status.findData(current.get("status", ""))))
            for name, field in (("Статус", status), ("Тип", kind), ("Организатор", organizer), ("Последние дни", days)):
                form.addRow(name, field)
            if self.accept(dialog, form):
                current.update(status=status.currentData(), kind=kind.text(), organizer=organizer.text(), days=days.value())
        else:
            rank = QLineEdit(current.get("rank", ""))
            form.addRow("Ранг", rank)
            days = QSpinBox()
            days.setRange(0, 3650)
            days.setSpecialValueText("Всё время")
            days.setValue(current.get("days", 0))
            if page == "Коллеры":
                form.addRow("Последние дни", days)
            if self.accept(dialog, form):
                current.update(rank=rank.text(), days=days.value())
        self.draw_list(page)

    def event_subtitle(self, row):
        state = "Регистрация закрыта" if row["closed"] and row["state"] == "active" else STATES[row["state"]]
        return f"{self.local_date(row['starts']):%d.%m.%Y · %H:%M} · {state} · {row['organizer_name']}"

    def draw_list(self, page):
        cfg = self.filters[page]
        query = cfg["search"].text().casefold().strip()
        content = cfg["body"]
        clear(content)
        guild = self.current_guild()
        if page in ("Сборы", "История"):
            rows = self.store.event_cards(guild)
            if page == "История":
                rows = rows[::-1]
            for row in rows:
                if (row["state"] == "active") != (page == "Сборы"):
                    continue
                if cfg.get("status") and cfg["status"] != row["state"]:
                    continue
                if cfg.get("kind", "").casefold() not in row["kind"].casefold():
                    continue
                if cfg.get("organizer", "").casefold() not in row["organizer_name"].casefold():
                    continue
                if cfg.get("days") and self.local_date(row["starts"]).date() < datetime.now(self.zone()).date()-timedelta(days=cfg["days"]-1):
                    continue
                if query not in f"{row['id']} {row['title']} {row['organizer_name']} {row['place']}".casefold():
                    continue
                score = (f"{row['present']}/{row['eligible']}" if row["eligible"] else "—") if page == "История" else f"{row['registered']}/{row['capacity']}"
                self.row_card(content, f"{row['title']} №{row['id']:03d}", self.event_subtitle(row),
                              score, lambda event=row["id"]: self.event_dialog(event))
        else:
            events = self.store.event_cards(guild) if page == "Коллеры" else []
            for row in self.store.directory(guild, callers=page == "Коллеры"):
                if cfg.get("rank", "").casefold() not in row["rank"].casefold():
                    continue
                if query not in " ".join(str(row[key] or "") for key in ("name", "nickname", "static_id")).casefold():
                    continue
                if page == "Коллеры":
                    owned = [event for event in events if event["organizer"] == row["member"] and (
                             not cfg.get("days") or self.local_date(event["starts"]).date() >=
                             datetime.now(self.zone()).date()-timedelta(days=cfg["days"]-1))]
                    counts = Counter(event["state"] for event in owned)
                    self.row_card(content, row["name"], f"Создано: {len(owned)} · Завершено: {counts['completed']} · Отменено: {counts['cancelled']}",
                                  percentage(attendance_rate(owned)), lambda data=owned, name=row["name"]: self.caller_dialog(name, data), row["avatar"])
                else:
                    self.row_card(content, row["name"], f"{row['rank'] or 'Участник'} · Статик: {row['static_id'] or '—'}",
                                  percentage(row["present"]/row["eligible"] if row["eligible"] else None),
                                  lambda player=dict(row): self.show_profile(player), row["avatar"])
        if not content.count():
            content.addWidget(label("Нет данных по выбранным условиям.", "muted"))

    def setup_calendar(self):
        body = self.bodies["Календарь"]
        tools = horizontal(body)
        tools.addWidget(self.button("‹ Назад", lambda: self.move_month(-1)))
        tools.addStretch()
        self.month_title = label("", "title")
        tools.addWidget(self.month_title)
        tools.addStretch()
        tools.addWidget(self.button("Сегодня", self.today))
        tools.addWidget(self.button("Вперёд ›", lambda: self.move_month(1)))
        self.calendar_grid = QGridLayout()
        self.calendar_grid.setSpacing(7)
        body.addLayout(self.calendar_grid)
        self.calendar_details = QVBoxLayout()
        body.addLayout(self.calendar_details)

    def move_month(self, step):
        self.month = (self.month + timedelta(days=32 if step > 0 else -1)).replace(day=1)
        self.day = self.month
        self.draw_calendar()

    def today(self):
        self.day = datetime.now(self.zone()).date()
        self.month = self.day.replace(day=1)
        self.draw_calendar()

    def choose_day(self, day):
        self.day = day
        self.month = day.replace(day=1)
        self.draw_calendar()

    def draw_calendar(self):
        clear(self.calendar_grid)
        clear(self.calendar_details)
        self.month_title.setText(f"{MONTHS[self.month.month-1]} {self.month.year}")
        groups = {}
        for row in self.store.event_cards(self.current_guild()):
            groups.setdefault(self.local_date(row["starts"]).date(), []).append(row)
        for column, name in enumerate(("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")):
            self.calendar_grid.addWidget(label(name, "muted"), 0, column)
            self.calendar_grid.setColumnStretch(column, 1)
        for week, days in enumerate(calendar.Calendar().monthdatescalendar(self.month.year, self.month.month), 1):
            for column, day in enumerate(days):
                count = len(groups.get(day, []))
                button = self.button(str(day.day) + (f"\n● {count} сбор." if count else ""),
                                     lambda selected=day: self.choose_day(selected))
                button.setObjectName("selectedDay" if day == self.day else "day")
                if count and day != self.day and day.month == self.month.month:
                    button.setStyleSheet("color:#ff6373")
                button.setFixedHeight(70)
                button.setEnabled(day.month == self.month.month)
                button.setAccessibleName(f"{day:%d.%m.%Y}, сборов {count}")
                self.calendar_grid.addWidget(button, week, column)
        for row in groups.get(self.day, []):
            self.row_card(self.calendar_details, row["title"], self.event_subtitle(row),
                          f"{row['registered']}/{row['capacity']}", lambda event=row["id"]: self.event_dialog(event))
        if not groups.get(self.day):
            self.calendar_details.addWidget(label(f"{self.day:%d.%m.%Y} · сборов нет", "muted"))
        self.calendar_details.addWidget(self.button("+ Создать на эту дату", lambda: self.event_form(day=self.day), True),
                                        alignment=Qt.AlignmentFlag.AlignRight)

    @staticmethod
    def combo(items):
        widget = QComboBox()
        for title, value in items:
            widget.addItem(title, value)
        return widget

    def form_dialog(self, title):
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(560, 380)
        outer = QVBoxLayout(dialog)
        body = wrap(outer)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        body.addLayout(form)
        return dialog, form

    @staticmethod
    def buttons(dialog, form, *, ok="Сохранить"):
        bar = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bar.button(QDialogButtonBox.StandardButton.Ok).setText(ok)
        bar.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        bar.accepted.connect(dialog.accept)
        bar.rejected.connect(dialog.reject)
        form.addRow(bar)

    def accept(self, dialog, form, *, ok="Сохранить"):
        self.buttons(dialog, form, ok=ok)
        return dialog.exec() == QDialog.DialogCode.Accepted

    def confirm_dialog(self, title, prompt):
        return QMessageBox.question(self, title, prompt, QMessageBox.StandardButton.Yes |
                                    QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    def warn(self, message):
        QMessageBox.warning(self, SERVICE, str(message))

    def write(self, callback):
        try:
            callback()
        except (ValueError, OSError) as exc:
            self.warn(exc)
            return False
        self.refresh()
        return True

    def show_profile(self, player):
        self.profile_key = (player["guild"], player["member"])
        content = self.filters["Состав семьи"]["body"]
        clear(content)
        self.profile_player = player
        toolbar = self.filters["Состав семьи"]["toolbar"]
        for index in range(toolbar.count()):
            widget = toolbar.itemAt(index).widget()
            if widget:
                widget.hide()
        back = self.button("‹ К составу семьи", self.close_profile)
        content.addWidget(back, alignment=Qt.AlignmentFlag.AlignLeft)
        card, box = frame()
        box.addWidget(label(player["nickname"] or player["name"], "title"))
        box.addWidget(label(f"{player['name']} · Статик: {player['static_id'] or '—'} · {player['rank'] or 'Участник'}", "muted"))
        content.addWidget(card)
        metrics = horizontal(content)
        eligible, present = player["eligible"], player["present"]
        for title, value in (("Доступно сборов", eligible), ("Посетил", present), ("Пропустил", eligible-present)):
            self.metric_card(metrics, title, value)
        card, box = frame()
        box.addWidget(label(f"Посещаемость · {percentage(present/eligible if eligible else None)}", "title"))
        bar = QProgressBar()
        bar.setTextVisible(False)
        bar.setValue(round(present/eligible*100) if eligible else 0)
        bar.setFixedHeight(8)
        box.addWidget(bar)
        content.addWidget(card)
        tools = horizontal(content)
        tools.addWidget(self.button("История сборов", lambda: self.profile_history(player), True))
        tools.addWidget(self.button("Редактировать профиль", lambda: self.profile_edit(player), True))
        tools.addWidget(self.button("Копировать Discord ID", lambda: QApplication.clipboard().setText(str(player["member"]))))
        tools.addStretch()

    def close_profile(self):
        self.profile_key = None
        toolbar = self.filters["Состав семьи"]["toolbar"]
        for index in range(toolbar.count()):
            widget = toolbar.itemAt(index).widget()
            if widget:
                widget.show()
        self.draw_list("Состав семьи")

    def profile_edit(self, player):
        dialog, form = self.form_dialog("Редактирование профиля")
        name = QLineEdit(player["nickname"] or "")
        static = QLineEdit(player["static_id"] or "")
        name.setMaxLength(80)
        static.setMaxLength(32)
        form.addRow("Игровой ник", name)
        form.addRow("Статический ID", static)
        if self.accept(dialog, form):
            self.store.profile(player["guild"], player["member"], name.text().strip(), static.text().strip())
            self.show_profile(player | {"nickname": name.text(), "static_id": static.text()})

    def profile_history(self, player):
        dialog, form = self.form_dialog("История игрока")
        rows = self.store.report(player["guild"], member=player["member"])
        form.addRow(label(f"Регистраций: {sum(row['registered'] for row in rows)}", "title"))
        for row in rows:
            form.addRow(f"№{row['id']:03d}", label(f"{row['title']} · {self.local_date(row['starts']):%d.%m.%Y} · "
                        f"{'Посетил' if row['present'] else STATES[row['state']]}"))
        dialog.exec()

    def caller_dialog(self, name, events):
        dialog, form = self.form_dialog(name)
        form.addRow(label(f"Средняя явка · {percentage(attendance_rate(events))}", "title"))
        for row in events[::-1]:
            form.addRow(self.button(f"№{row['id']:03d} · {row['title']} · {self.event_subtitle(row)}",
                                    lambda event=row["id"]: self.event_dialog(event)))
        dialog.exec()

    def setup_stats(self):
        body = self.bodies["Статистика"]
        bar = horizontal(body)
        self.period = self.combo([("Сегодня", 0), ("Последние 7 дней", 7), ("Последние 30 дней", 30),
                                  ("Этот месяц", -1), ("Свой период", None)])
        self.period.setCurrentIndex(1)
        self.first_date = QDateEdit(QDate.currentDate(), calendarPopup=True)
        self.last_date = QDateEdit(QDate.currentDate(), calendarPopup=True)
        for widget in (self.first_date, self.last_date):
            widget.setDisplayFormat("dd.MM.yyyy")
        self.stats_member = QComboBox()
        self.stats_member.setEditable(True)
        self.stats_member.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.stats_member.setMinimumContentsLength(13)
        for widget in (self.period, self.first_date, self.last_date, self.stats_member):
            bar.addWidget(widget, 1)
        tools = horizontal(body)
        self.stats_kind = QLineEdit()
        self.stats_kind.setPlaceholderText("Тип сбора")
        self.stats_caller = QLineEdit()
        self.stats_caller.setPlaceholderText("Имя коллера")
        tools.addWidget(self.stats_kind)
        tools.addWidget(self.stats_caller)
        self.stats_metrics = horizontal(body)
        card, box = frame()
        box.addWidget(label("Активность по дням", "title"))
        self.stats_chart = Bars()
        box.addWidget(self.stats_chart)
        body.addWidget(card)
        tools = horizontal(body)
        tools.addWidget(self.button("Экспорт CSV", self.export_stats, True))
        tools.addWidget(self.button("Детализация", self.stats_detail))
        tools.addStretch()
        self.stats_error = label("", "muted")
        body.addWidget(self.stats_error)
        self.period.currentIndexChanged.connect(self.change_period)
        for widget in (self.first_date, self.last_date):
            widget.dateChanged.connect(self.change_dates)
        for widget in (self.stats_kind, self.stats_caller):
            widget.textChanged.connect(self.draw_stats)
        self.stats_member.currentTextChanged.connect(self.draw_stats)
        self.change_period()

    def change_period(self):
        days = self.period.currentData()
        if days is not None:
            last = datetime.now(self.zone()).date()
            first = last.replace(day=1) if days == -1 else last-timedelta(days=max(0, days-1))
            for widget, value in ((self.first_date, first), (self.last_date, last)):
                widget.blockSignals(True)
                widget.setDate(QDate(value.year, value.month, value.day))
                widget.blockSignals(False)
        self.draw_stats()

    def change_dates(self):
        self.period.blockSignals(True)
        self.period.setCurrentIndex(4)
        self.period.blockSignals(False)
        self.draw_stats()

    def stats_data(self):
        zone = self.zone()
        first, last = self.first_date.date().toPython(), self.last_date.date().toPython()
        begin, end = date_bounds(first, last, zone.key)
        guild = self.current_guild()
        kind, caller = self.stats_kind.text().casefold(), self.stats_caller.text().casefold()
        rows = [row for row in self.store.analytics(guild, begin, end) if row["state"] == "completed"
                and kind in row["kind"].casefold() and caller in row["organizer_name"].casefold()]
        member = self.stats_member.currentData()
        if self.stats_member.findText(self.stats_member.currentText()) < 0:
            member = None
            if self.stats_member.currentText().strip():
                raise ValueError("Выберите участника из результатов поиска.")
        people = [row for row in self.store.report(guild, member=member, since=begin, until=end)
                  if row["member"] is not None and row["id"] in {event["id"] for event in rows}]
        if member:
            eligible = {row["id"]: row["present"] for row in people}
            rows = [dict(row) | {"eligible": 1, "present": eligible[row["id"]]}
                    for row in rows if row["id"] in eligible]
        return rows, people, first, last

    def draw_stats(self):
        choices = [("Все участники", None)] + [
            (f"{row['name']}" + (f" · {row['static_id']}" if row["static_id"] else ""), row["member"])
            for row in self.store.directory(self.current_guild())]
        current_items = [(self.stats_member.itemText(i), self.stats_member.itemData(i))
                         for i in range(self.stats_member.count())]
        if choices != current_items:
            selected = self.stats_member.currentData()
            self.stats_member.blockSignals(True)
            self.stats_member.clear()
            for title, value in choices:
                self.stats_member.addItem(title, value)
            self.stats_member.setCurrentIndex(max(0, self.stats_member.findData(selected)))
            self.stats_member.blockSignals(False)
        clear(self.stats_metrics)
        try:
            rows, people, first, last = self.stats_data()
        except ValueError as exc:
            self.stats_error.setText(str(exc))
            self.stats_chart.set_data([])
            return
        self.stats_error.setText("Подтверждённая явка / зафиксированный основной состав. Для участника — доступные завершённые сборы.")
        self.metric_card(self.stats_metrics, "Проведено", len(rows))
        self.metric_card(self.stats_metrics, "Посещаемость", percentage(attendance_rate(rows)))
        self.metric_card(self.stats_metrics, "Участники", len({row["member"] for row in people}))
        self.stats_chart.set_data(self.series(rows, first, last))

    def export_stats(self):
        try:
            rows, _, _, _ = self.stats_data()
        except ValueError as exc:
            self.warn(exc)
            return
        destination, _ = QFileDialog.getSaveFileName(self, "Сохранить отчёт", "garpi-report.csv", "CSV (*.csv)")
        if destination:
            with open(destination, "w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream, delimiter=";")
                writer.writerow(("Сбор", "Дата", "Тип", "Коллер", "Доступно", "Посетили"))
                for row in rows:
                    writer.writerow([self.safe_csv(value) for value in (row["title"], self.local_date(row["starts"]).isoformat(),
                                     row["kind"], row["organizer_name"], row["eligible"], row["present"])])

    @staticmethod
    def safe_csv(value):
        return "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value

    def stats_detail(self):
        try:
            rows, _, _, _ = self.stats_data()
        except ValueError as exc:
            self.warn(exc)
            return
        dialog, form = self.form_dialog("Детализация")
        for row in rows:
            form.addRow(self.button(f"{row['title']} · {row['present']}/{row['eligible']}",
                                    lambda event=row["id"]: self.event_dialog(event)))
        if not rows:
            form.addRow(label("За этот период завершённых сборов нет.", "muted"))
        dialog.exec()

    def event_dialog(self, event):
        row = next((row for row in self.store.event_cards() if row["id"] == event), None)
        if not row:
            return
        dialog, form = self.form_dialog(f"Сбор №{event:03d}")
        form.addRow(label(row["title"], "title"))
        form.addRow(label(self.event_subtitle(row), "muted"))
        form.addRow("Место", label(row["place"]))
        form.addRow("Описание", label(row["description"] or "—"))
        form.addRow("Участники", label(f"{row['registered']}/{row['capacity']} · Резерв: {row['reserve']}"))
        if row["state"] == "completed":
            form.addRow("Фактическая явка", label(percentage(attendance_rate([row]))))
        if row["message"]:
            url = QUrl(f"https://discord.com/channels/{row['guild']}/{row['channel']}/{row['message']}")
            form.addRow(self.button("Открыть в Discord", lambda: QDesktopServices.openUrl(url)))
        config = self.store.registration(event)
        form.addRow(self.button("Копировать в новый сбор", lambda: self.event_form(dict(row) | config)))
        if row["state"] == "active":
            form.addRow(self.button("Редактировать", lambda: self.event_form(dict(row) | config, event=event), True))
            def action(key, text):
                if self.confirm_dialog(text, f"{text} для сбора №{event:03d}?"):
                    async def apply(worker):
                        await worker.desktop_action(event, key)
                    self.network(apply, lambda _: (dialog.accept(), self.refresh()))
            for key, title in (("quiet", "Закрыть бесшумно"), ("tag", "Закрыть с тегом"), ("open", "Открыть регистрацию"),
                               ("completed", "Завершить"), ("cancelled", "Отменить сбор")):
                form.addRow(self.button(title, lambda key=key,title=title: action(key, title)))
        else:
            def hide():
                if self.confirm_dialog("Скрыть запись", "Скрыть эту запись из истории? Данные останутся в базе."):
                    self.network(lambda worker: worker.desktop_action(event, "hide"),
                                 lambda _: (dialog.accept(), self.refresh()))
            form.addRow(self.button("Скрыть запись", hide))
        for player in self.store.event_detail(event):
            form.addRow(label(f"{player['name']} · {'Резерв' if player['reserved'] else 'Основной состав'}", "title"))
            form.addRow(label(f"Отметка: {'да' if player['self'] else 'нет'} · Войс: {'да' if player['voice'] else 'нет'} · "
                              f"Игра: {'да' if player['present'] else 'нет'}", "muted"))
            if row["state"] == "active":
                form.addRow(self.button(f"Удалить из записи · {player['name']}",
                    lambda member=player["member"]: action(f"kick:{member}", "Удалить игрока")))
            if row["state"] != "cancelled" and row["starts"] <= datetime.now().timestamp():
                form.addRow(self.button("Изменить явку", lambda member=player["member"], present=not player["present"]:
                                       action(f"attendance:{member}:{int(present)}", "Изменить фактическую явку")))
        dialog.exec()

    def event_fields(self, form, data):
        values = {}
        for key, title, limit in (("title", "Название", 150), ("kind", "Тип", 80), ("place", "Место", 250)):
            item = QLineEdit(data.get(key, ""))
            item.setMaxLength(limit)
            form.addRow(title, item)
            values[key] = item
        desc = QTextEdit()
        desc.setPlainText(data.get("description", ""))
        desc.setFixedHeight(85)
        form.addRow("Описание", desc)
        values["description"] = desc
        for key, title, default, minimum, maximum in (
                ("capacity", "Основных мест", 30, 1, 500),
                ("reserve_limit", "Лимит резерва", -1, -1, 500), ("priority_slots", "Приоритетных мест", 0, 0, 500),
                ("close_before", "Закрыть за минут до начала", 0, 0, 1440),
                ("check_before", "Отметка: минут до начала", 15, 0, 1440),
                ("check_after", "Отметка: минут после начала", 60, 0, 1440),
                ("voice_minutes", "Автоотметка: минут в голосе", 0, 0, 1440)):
            widget = QSpinBox()
            widget.setRange(minimum, maximum)
            value = data.get(key, default)
            widget.setValue(default if value is None else value)
            if key == "reserve_limit":
                widget.setSpecialValueText("Без ограничения")
            form.addRow(title, widget)
            values[key] = widget
        for key, title, value in (
            ("intervals", "Напоминания (минуты)", ", ".join(map(str, data.get("intervals") or []))),
            ("embed_color", "Цвет Embed (опционально)", data.get("embed_color") or ""),
            ("image", "Изображение HTTPS", data.get("image") or ""),
        ):
            item = QLineEdit(value)
            item.setPlaceholderText("Настройки сервера")
            form.addRow(title, item)
            values[key] = item
        guild = data.get("guild") or self.current_guild()
        inventory = self.inventory.get(guild, {})
        choices = inventory.get("roles", [])
        for key, title in (("roles", "Допустимые роли"), ("priority_roles", "Приоритетные роли")):
            values[key] = self.role_picker(choices, data.get(key, []))
            form.addRow(title, values[key])
        for key, title, options in (
            ("role", "Роль уведомлений", choices),
            ("voice", "Голосовой канал", inventory.get("voice", [])),
        ):
            fallback = data.get(key, 0)
            selected = options or ([(fallback, "Сохранённый выбор")] if fallback else [])
            item = self.combo([("Не выбран", 0), *((name, value) for value,name in selected)])
            item.setCurrentIndex(max(0, item.findData(fallback)))
            form.addRow(title, item)
            values[key] = item
        for key, title in (("mandatory", "Обязательный сбор"), ("emergency", "Экстренный сбор")):
            item = QCheckBox(title)
            item.setChecked(bool(data.get(key, False)))
            form.addRow(item)
            values[key] = item
        return values

    @staticmethod
    def collect_fields(widgets):
        values = {}
        for key, widget in widgets.items():
            if isinstance(widget, QLineEdit):
                values[key] = widget.text().strip()
            elif isinstance(widget, QTextEdit):
                values[key] = widget.toPlainText().strip()
            elif isinstance(widget, QSpinBox):
                values[key] = widget.value()
            elif isinstance(widget, QComboBox):
                values[key] = widget.currentData()
            elif isinstance(widget, QListWidget):
                values[key] = GarpiWindow.checked_roles(widget)
            else:
                values[key] = widget.isChecked()
        if not all(values[key] for key in ("title", "place", "kind")) or len(values["description"]) > 1500:
            raise ValueError("Заполните название, тип, место. Описание — до 1500 символов.")
        if values["priority_slots"] > values["capacity"] or values["priority_slots"] and not values["priority_roles"]:
            raise ValueError("Проверьте количество приоритетных мест и роли.")
        if values["voice_minutes"] and not values["voice"]:
            raise ValueError("Для автоотметки нужен голосовой канал.")
        values["reserve_limit"] = None if values["reserve_limit"] < 0 else values["reserve_limit"]
        raw = values["intervals"]
        if raw:
            try:
                intervals = sorted({int(value.strip()) for value in raw.split(",")}, reverse=True)
                if len(intervals) > 20 or any(not 0 <= value <= 10080 for value in intervals):
                    raise ValueError()
            except ValueError:
                raise ValueError("Укажите до 20 интервалов от 0 до 10080 минут.") from None
            values["intervals"] = intervals
        else:
            values["intervals"] = None
        if values["embed_color"] and not re.fullmatch(r"#[0-9a-fA-F]{6}", values["embed_color"]):
            raise ValueError("Цвет задаётся в формате #FF5365.")
        if values["image"] and (not values["image"].startswith("https://") or len(values["image"]) > 500):
            raise ValueError("Для изображения нужна HTTPS-ссылка длиной до 500 символов.")
        return values

    def event_form(self, data=None, *, event=None, day=None):
        guild = (data or {}).get("guild") or self.current_guild()
        if not guild:
            self.warn("Подключите Discord и выберите сервер в разделе «Каналы и права».")
            return
        data = dict(data or {})
        if data.get("closes") and data.get("starts"):
            data["close_before"] = max(0, (data["starts"]-data["closes"]) // 60)
        dialog, form = self.form_dialog("Редактирование сбора" if event else "Создание сбора")
        widgets = self.event_fields(form, data)
        start = QDateTimeEdit()
        start.setCalendarPopup(True)
        start.setDisplayFormat("dd.MM.yyyy HH:mm")
        zone = self.zone()
        value = datetime.fromtimestamp(data["starts"], zone) if event else datetime.now(zone)+timedelta(hours=1)
        if day:
            value = value.replace(year=day.year, month=day.month, day=day.day)
        start.setDateTime(QDateTime(QDate(value.year, value.month, value.day), start.time()))
        start.setTime(start.time().fromString(f"{value:%H:%M}", "HH:mm"))
        form.insertRow(0, f"Начало · {zone.key}", start)
        if not self.accept(dialog, form, ok="Предпросмотр"):
            return
        try:
            from .store import parse_date
            fields = self.collect_fields(widgets)
            stamp = parse_date(start.dateTime().toString("dd.MM.yyyy HH:mm"), zone.key)
            self.store.validate(fields["title"], fields["description"], stamp, fields["place"], fields["kind"],
                                check_start=not event or stamp != data.get("starts"))
            fields["starts"] = stamp
        except ValueError as exc:
            self.warn(exc)
            return
        text = (f"GARPI | {fields['title'].upper()}\n{fields['description']}\n"
                f"{start.text()} · {fields['place']}\nМест: {fields['capacity']} · "
                f"Приоритетных: {fields['priority_slots']}\n"
                "При уменьшении лимита лишние игроки будут переведены в резерв.")
        if self.confirm_dialog("Предпросмотр", text):
            self.network(lambda worker: worker.desktop_event(guild, fields, event), lambda _: self.refresh())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "templates_body") and self.stack.currentIndex() == PAGES.index("Шаблоны"):
            count = self.template_columns()
            if count != getattr(self, "rendered_template_columns", None):
                self.draw_templates()

    def template_columns(self):
        return 3 if self.width() >= 1180 else 2 if self.width() >= 875 else 1

    def draw_templates(self):
        clear(self.templates_body)
        guild = self.current_guild()
        columns = self.template_columns()
        self.rendered_template_columns = columns
        for index, (name, data) in enumerate(self.store.templates(guild or 0).items()):
            card, box = frame()
            box.addWidget(label(f"◇  {name}", "title"))
            box.addWidget(label(f"Мест: {data.get('capacity',30)} · Место: {data.get('place','—')}", "muted"))
            buttons = horizontal(box)
            for text, callback in (
                ("Изменить", lambda n=name,v=data: self.template_dialog(n, v)),
                ("Копировать", lambda n=name,v=data: self.template_dialog(None, dict(v)|{"title": f"{n} — копия"})),
                ("Удалить", lambda n=name: self.delete_template(n)),
            ):
                buttons.addWidget(self.button(text, callback))
            box.addWidget(self.button("Использовать", lambda config=dict(data): self.event_form(config), True))
            self.templates_body.addWidget(card, index // columns, index % columns)
        for i in range(3):
            self.templates_body.setColumnStretch(i, int(i < columns))

    def template_dialog(self, name=None, data=None):
        if not (guild := self.current_guild()):
            self.warn("Сначала выберите сервер.")
            return
        dialog, form = self.form_dialog("Шаблон сбора")
        fields = self.event_fields(form, data or {})
        if self.accept(dialog, form):
            try:
                values = self.collect_fields(fields)
                if len(values["title"]) > 80:
                    raise ValueError("Название шаблона — до 80 символов.")
                self.store.edit_template(guild, values["title"], values, previous=name)
            except ValueError as exc:
                self.warn(exc)
            self.draw_templates()

    def delete_template(self, name):
        if self.current_guild() and self.confirm_dialog("Удалить шаблон", f"Удалить «{name}»? Сборы сохранятся."):
            self.store.edit_template(self.current_guild(), name, delete=True)
            self.draw_templates()

    @staticmethod
    def role_picker(options, selected=()):
        from PySide6.QtWidgets import QListWidgetItem
        widget = QListWidget()
        widget.setMaximumHeight(66)
        values = dict(options)
        values.update({value: "Сохранённая роль" for value in selected if value not in values})
        for value, title in values.items():
            item = QListWidgetItem(title)
            item.setData(Qt.ItemDataRole.UserRole, value)
            item.setCheckState(Qt.CheckState.Checked if value in selected else Qt.CheckState.Unchecked)
            widget.addItem(item)
        return widget

    @staticmethod
    def checked_roles(widget):
        return [item.data(Qt.ItemDataRole.UserRole) for i in range(widget.count())
                if (item := widget.item(i)).checkState() == Qt.CheckState.Checked]

    def setup_channels(self):
        body = self.bodies["Каналы и права"]
        form = QFormLayout()
        body.addLayout(form)
        self.server = self.combo([])
        self.server.currentIndexChanged.connect(self.select_server)
        form.addRow("Сервер семьи", self.server)
        self.channels = {}
        for key, title in CHANNEL_KEYS.items():
            self.channels[key] = self.combo([])
            form.addRow(title, self.channels[key])
        card, box = frame()
        box.addWidget(label("Роли с правом управления", "title"))
        self.role_forms = QFormLayout()
        box.addLayout(self.role_forms)
        self.role_pickers = {}
        body.addWidget(card)
        row = horizontal(body)
        for title, callback in (("Обновить", self.load_inventory), ("Проверить разрешения", self.check_permissions),
                                ("Сохранить настройки", self.save_channels), ("Опубликовать панель", self.publish_panel)):
            row.addWidget(self.button(title, callback, title.startswith("Сохранить")))
        self.channel_note = label("Подключите Discord для загрузки серверов, каналов и ролей.", "muted")
        body.addWidget(self.channel_note)

    def load_inventory(self, quiet=False):
        if self.worker and self.worker.loop and self.worker.bot:
            self.network(lambda worker: worker.inventory(), self.receive_inventory)
        elif not quiet:
            self.warn("Подключите Discord для синхронизации.")

    def receive_inventory(self, items):
        self.inventory = {row["id"]: row for row in items}
        previous = self.current_guild()
        self.server.blockSignals(True)
        self.server.clear()
        for row in items:
            self.server.addItem(row["name"], row["id"])
        self.server.setCurrentIndex(max(0, self.server.findData(previous)))
        self.server.blockSignals(False)
        self.select_server()
        self.channel_note.setText("Каналы загружены." if items else "Нет серверов. Проверьте подключение и приглашение бота.")

    def select_server(self, *_):
        self.selected = self.server.currentData()
        self.fill_channels()
        self.fill_design_servers()
        self.change_period()
        self.refresh()

    def fill_channels(self):
        inventory = self.inventory.get(self.current_guild(), {})
        settings = self.store.settings(self.current_guild())
        for key, picker in self.channels.items():
            picker.clear()
            picker.addItem("Не выбран", 0)
            if key == "voice":
                options = inventory.get("voice", [])
            else:
                options = [(channel, f"#{name}") for channel, name, _, _ in inventory.get("channels", [])]
            configured = settings["channels"].get(key, 0)
            if configured and configured not in dict(options):
                options = [*options, (configured, "Сохранённый канал")]
            for channel, name in options:
                picker.addItem(name, channel)
            picker.setCurrentIndex(max(0, picker.findData(configured)))
        clear(self.role_forms)
        for key, title in ROLE_KEYS.items():
            selected = settings.get("family_roles", []) if key == "family" else settings["access"].get(key, [])
            if key == "caller" and settings["organizer_role"]:
                selected = [*selected, settings["organizer_role"]]
            item = self.role_picker(inventory.get("roles", []), selected)
            self.role_pickers[key] = item
            self.role_forms.addRow(title, item)

    def channel_values(self):
        return {key: item.currentData() or 0 for key, item in self.channels.items()}

    def check_permissions(self):
        guild = self.current_guild()
        requested = self.channel_values()
        if not guild:
            self.warn("Выберите сервер Discord.")
            return
        self.network(lambda worker: worker.check_routes(guild, requested),
                     lambda result: self.channel_note.setText("\n".join(result) or "Разрешения и закрытые каналы проверены."))

    def save_channels(self):
        guild, values = self.current_guild(), self.channel_values()
        roles = {key: self.checked_roles(item) for key, item in self.role_pickers.items()}
        if not guild or not self.inventory:
            self.warn("Загрузите сервер Discord.")
            return
        unique = [value for value in values.values() if value]
        if len(set(unique)) != len(unique):
            self.warn("Для разделов требуются разные каналы.")
            return

        async def save(worker):
            issues = await worker.check_routes(guild, values)
            if issues:
                raise ValueError("\n".join(issues))
            operator, _ = await worker.operator(worker.resolve_guild(guild), administrator=True)
            prior = await worker.bot.call("settings", guild)
            configured = {key: value for key,value in roles.items() if key != "family"}
            await worker.bot.call("update_settings", guild, channels=values, access=configured,
                                  family_roles=roles["family"], organizer_role=0)
            await worker.bot.call("audit", guild, None, operator.id,
                                  f"Настроены каналы и права · {prior['channels']} → {values}; "
                                  f"{prior['access']} → {configured}")
            await worker.sync_directory(worker.bot.get_guild(guild))
        self.network(save, lambda _: self.channel_note.setText("Настройки сохранены."))

    def publish_panel(self):
        guild = self.current_guild()
        if guild and self.confirm_dialog("Панель управления", "Опубликовать или обновить закрытую панель?"):
            self.network(lambda worker: worker.publish_control(guild),
                         lambda _: self.channel_note.setText("Панель управления опубликована."))

    def setup_design(self):
        body = self.bodies["Оформление"]
        columns = horizontal(body)
        editor, box = frame()
        columns.addWidget(editor, 1)
        box.addWidget(label("Редактор оформления", "title"))
        form = QFormLayout()
        box.addLayout(form)
        self.design_server = self.combo([])
        form.addRow("Сервер", self.design_server)
        self.style_fields = {}
        self.style_assets = {}
        for key, title, default in (
                ("family", "Название семьи", "GARPI"), ("heading", "Заголовок", "{family} | {title}"),
                ("color", "Цвет Embed", "#ff5365"), ("footer", "Подпись", "GARPI FAMILY"),
                ("logo", "Логотип HTTPS", ""), ("banner", "Баннер HTTPS", "")):
            field = QLineEdit(default)
            field.setMaxLength(500 if key in ("logo", "banner") else 100)
            self.style_fields[key] = field
            form.addRow(title, field)
        for key, title in (("place", "Показывать место"), ("reserve", "Показывать резерв"), ("signature", "Показывать подпись")):
            checkbox = QCheckBox(title)
            checkbox.setChecked(True)
            self.style_fields[key] = checkbox
            box.addWidget(checkbox)
        box.addWidget(self.button("Загрузить логотип", lambda: self.style_upload("logo"), True))
        box.addWidget(self.button("Загрузить баннер", lambda: self.style_upload("banner")))
        box.addWidget(self.button("Сохранить оформление", self.style_save, True))
        box.addWidget(self.button("Отправить тест", self.style_test))
        box.addWidget(self.button("Восстановить сохранённое", self.style_load))
        preview, right = frame()
        columns.addWidget(preview, 1)
        right.addWidget(label("Предпросмотр в реальном времени", "title"))
        self.design_preview = label("")
        right.addWidget(self.design_preview)
        right.addStretch()
        for widget in self.style_fields.values():
            signal = widget.textChanged if isinstance(widget, QLineEdit) else widget.toggled
            signal.connect(self.style_preview)
        self.design_server.currentIndexChanged.connect(self.style_load)
        self.fill_design_servers()
        self.style_preview()

    def fill_design_servers(self):
        old = self.design_server.currentData() or self.current_guild()
        self.design_server.blockSignals(True)
        self.design_server.clear()
        options = self.inventory or {key: {"name": f"Сохранённый сервер {i+1}"}
                                     for i, key in enumerate(self.store.guild_ids())}
        for key, value in options.items():
            self.design_server.addItem(value["name"], key)
        self.design_server.setCurrentIndex(max(0, self.design_server.findData(old)))
        self.design_server.blockSignals(False)
        self.style_load()

    def current_style(self):
        return {key: field.text().strip() if isinstance(field, QLineEdit) else field.isChecked()
                for key, field in self.style_fields.items()}

    def style_preview(self, *_):
        from .render import example, event_embed
        embed = event_embed(*example(), self.current_style())
        lines = [embed.title, embed.description or ""]
        lines.extend(f"{field.name}\n{field.value}" for field in embed.fields)
        lines.append(embed.footer.text or "")
        text = "\n\n".join(line for line in lines if line)
        text = text.replace("<@1>", "@Garpi").replace("<@2>", "@Alex")
        text = re.sub(r"<t:\d+:[A-Za-z]>", "2 декабря, 20:30", text)
        self.design_preview.setText(text.replace("**", ""))
        color = f"#{int(embed.colour):06x}"
        self.design_preview.setStyleSheet(f"background:#303036;border-left:4px solid {color};padding:16px")

    def style_load(self, *_):
        from .render import DEFAULT_STYLE
        settings = self.store.settings(self.design_server.currentData())
        self.style_assets = dict(settings.get("design", {}).get("assets", {}))
        data = DEFAULT_STYLE | {"logo": settings["logo"]} | settings.get("design", {})
        for key, field in self.style_fields.items():
            if isinstance(field, QLineEdit):
                field.setText(data[key])
            else:
                field.setChecked(data[key])

    def validate_style(self):
        style = self.current_style()
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", style["color"]) or not style["heading"] or not style["family"]:
            raise ValueError("Укажите название, заголовок и цвет в формате #FF5365.")
        for key in ("logo", "banner"):
            if style[key] and not style[key].startswith("https://"):
                raise ValueError("Ссылка на изображение должна начинаться с HTTPS.")
        style["assets"] = {key: asset for key, asset in self.style_assets.items()
                           if style.get(key) == asset["url"]}
        return style

    def style_save(self):
        guild = self.design_server.currentData()
        if not guild:
            self.warn("Выберите сервер.")
            return
        try:
            style = self.validate_style()
        except ValueError as exc:
            self.warn(exc)
            return
        self.store.update_settings(guild, design=style, logo=style["logo"])
        worker = self.worker
        if worker and worker.loop and worker.bot:
            async def refresh_cards():
                events = await worker.bot.call("events", guild, True)
                worker.bot.dirty.update(row["id"] for row in events)
            asyncio.run_coroutine_threadsafe(refresh_cards(), worker.loop)
        QMessageBox.information(self, SERVICE, "Оформление сохранено.")

    def style_upload(self, key):
        from PySide6.QtGui import QImageReader
        guild = self.design_server.currentData()
        if not guild:
            self.warn("Выберите сервер.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Изображение", "", "Изображения (*.png *.jpg *.jpeg *.webp)")
        if not path:
            return
        reader = QImageReader(path)
        size = reader.size()
        if not reader.canRead() or max(size.width(), size.height()) > 8000 or Path(path).stat().st_size > 8*1024*1024:
            self.warn("Выберите корректное изображение размером до 8 МБ и 8000 пикселей.")
            return
        if self.confirm_dialog("Загрузить изображение", "Отправить изображение в настроенный закрытый Discord-канал?"):
            def uploaded(asset):
                self.style_assets[key] = asset
                self.style_fields[key].setText(asset["url"])
            self.network(lambda worker: worker.upload_logo(guild, path), uploaded)

    def style_test(self):
        guild = self.design_server.currentData()
        channels = self.inventory.get(guild, {}).get("channels", [])
        if not channels:
            self.warn("Нет доступных каналов. Подключите Discord и обновите список серверов.")
            return
        dialog, form = self.form_dialog("Отправить тестовую карточку")
        picker = self.combo([(name, key) for key,name,_,_ in channels])
        form.addRow("Канал", picker)
        if self.accept(dialog, form, ok="Отправить тест"):
            try:
                style = self.validate_style()
            except ValueError as exc:
                self.warn(exc)
                return
            self.network(lambda worker: worker.test_embed(guild, picker.currentData(), style),
                         lambda _: QMessageBox.information(self, SERVICE, "Тестовая карточка отправлена."))

    def setup_connections(self):
        body = self.bodies["Подключения"]
        tabs = QTabWidget()
        self.connection_status = {}
        self.connection_summaries = {}
        for platform, text in (("Discord", "Проверить соединение и права"),
                               ("Telegram", "Необязательное подключение через BotFather"),
                               ("Диагностика", "Проверить Gateway Intents и доступ к каналам")):
            card, box = frame(True)
            copy = QVBoxLayout()
            copy.addWidget(label(platform, "title"))
            summary = label(text, "muted")
            self.connection_summaries[platform] = summary
            copy.addWidget(summary)
            box.addLayout(copy, 1)
            box.addWidget(self.button("Настроить", lambda platform=platform: self.connection_dialog(platform)))
            card.setMinimumHeight(116)
            body.addWidget(card)
        self.connection_tabs = tabs
        self.connection_popup = QDialog(self)
        self.connection_popup.setWindowTitle("Подключения")
        self.connection_popup.resize(680, 320)
        QVBoxLayout(self.connection_popup).addWidget(tabs)
        for platform, guide in (
            ("Discord", "Developer Portal → Bot → Server Members Intent. Добавьте бота с областями bot и applications.commands."),
            ("Telegram", "@BotFather → /newbot. Для привязки используйте /код_привязки в Discord и /link КОД в Telegram."),
        ):
            pane = QWidget()
            box = QVBoxLayout(pane)
            card, content = frame()
            content.addWidget(label(platform, "title"))
            status = label("Не подключён", "muted")
            self.connection_status[platform] = status
            content.addWidget(status)
            content.addWidget(label(guide, "muted"))
            buttons = horizontal(content)
            buttons.addWidget(self.button("Ввести токен", lambda platform=platform: self.configure_token(platform.lower()), True))
            buttons.addWidget(self.button("Запустить", self.start_bot))
            buttons.addWidget(self.button("Остановить", self.stop_bot))
            if platform == "Discord":
                buttons.addWidget(self.button("Проверить каналы", lambda: self.go("Каналы и права")))
            else:
                buttons.addWidget(self.button("Проверить состояние", lambda: QMessageBox.information(self, SERVICE, self.telegram_status)))
            box.addWidget(card)
            box.addStretch()
            tabs.addTab(pane, platform)

    def connection_dialog(self, platform):
        if platform == "Диагностика":
            self.go("Каналы и права")
            return
        self.connection_tabs.setCurrentIndex(platform == "Telegram")
        self.connection_popup.exec()

    def settings_card(self, parent, title, text, callback):
        card, box = frame(True)
        text_box = QVBoxLayout()
        text_box.addWidget(label(title, "title"))
        text_box.addWidget(label(text, "muted"))
        box.addLayout(text_box, 1)
        box.addWidget(self.button("Настроить", callback))
        card.setMinimumHeight(116)
        parent.addWidget(card)

    def setup_settings(self):
        body = self.bodies["Настройки"]
        self.in_tray = QCheckBox()
        self.in_tray.setChecked(self.preferences.value("tray", True, type=bool))
        for title, text, callback in (
            ("Запуск", "Системный трей · Автозапуск Windows и бота", self.startup_settings),
            ("Резервное копирование", "Автоматическая копия · Сохранение и восстановление", self.backup_settings),
            ("Время и уведомления", "Часовой пояс · Интервалы напоминаний · Тестовый режим", self.reminder_settings),
            ("Обновления", "Проверка опубликованной сборки на GitHub", self.updates),
        ):
            self.settings_card(body, title, text, callback)
        self.settings_status = label("", "muted")
        body.addWidget(self.settings_status)

    def startup_settings(self):
        dialog, form = self.form_dialog("Запуск")
        tray = QCheckBox("Сворачивать в трей")
        tray.setChecked(self.in_tray.isChecked())
        auto = QCheckBox("Запускать бота при открытии приложения")
        auto.setChecked(self.preferences.value("autostart_bot", False, type=bool))
        windows = QCheckBox("Запускать приложение при входе в Windows")
        windows.setEnabled(sys.platform == "win32")
        windows.setChecked(sys.platform == "win32" and self.run_registry().contains("MajesticFamilyControl"))
        reconnect = QCheckBox("Автоматически переподключать Discord")
        reconnect.setChecked(self.preferences.value("reconnect", True, type=bool))
        for widget in (tray, auto, windows, reconnect):
            form.addRow(widget)
        if self.accept(dialog, form):
            self.in_tray.setChecked(tray.isChecked())
            for key, enabled in (("tray", tray), ("autostart_bot", auto), ("reconnect", reconnect)):
                self.preferences.setValue(key, enabled.isChecked())
            if sys.platform == "win32":
                self.toggle_autostart(windows.isChecked())
            self.settings_status.setText("Настройки запуска сохранены.")

    def daily_backup(self):
        if not self.preferences.value("daily_backup", False, type=bool):
            return
        folder = self.directory / "backups"
        folder.mkdir(exist_ok=True)
        target = folder / f"garpi-{date.today().isoformat()}.sqlite3"
        if not target.exists():
            self.store.backup(target)

    def backup_settings(self):
        dialog, form = self.form_dialog("Резервное копирование")
        auto = QCheckBox("Создавать одну копию в день при запуске")
        auto.setChecked(self.preferences.value("daily_backup", False, type=bool))
        form.addRow(auto)
        form.addRow(self.button("Сохранить копию", self.backup))
        form.addRow(self.button("Восстановить из копии", self.restore_database))
        if self.accept(dialog, form):
            self.preferences.setValue("daily_backup", auto.isChecked())
            self.daily_backup()
            self.settings_status.setText("Параметры резервного копирования сохранены.")

    def restore_database(self):
        if self.worker or self.job:
            self.warn("Перед восстановлением остановите ботов и дождитесь текущих операций.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Выберите копию", "", "SQLite (*.sqlite3)")
        if path and self.confirm_dialog("Восстановление", "Заменить базу после сохранения копии текущих данных?"):
            self.submit(lambda: self.store.restore(path), lambda _: self.settings_status.setText("База восстановлена."))

    def reminder_settings(self):
        guild = self.current_guild()
        if not guild:
            self.warn("Выберите сервер в разделе «Каналы и права».")
            return
        dialog, form = self.form_dialog("Время и уведомления")
        current = self.store.settings(guild)
        zone = QLineEdit(current["zone"])
        intervals = QLineEdit(", ".join(map(str, current["intervals"])))
        test = QCheckBox("Тестовый режим")
        test.setChecked(current["test"])
        form.addRow("Часовой пояс IANA", zone)
        form.addRow("Напоминания, минут", intervals)
        form.addRow(test)
        if self.accept(dialog, form):
            try:
                ZoneInfo(zone.text().strip())
                numbers = sorted({int(value) for value in intervals.text().split(",")}, reverse=True)
                if len(numbers)>20 or any(not 0<=value<=10080 for value in numbers):
                    raise ValueError()
            except (ValueError, KeyError):
                self.warn("Укажите часовой пояс IANA и до 20 интервалов от 0 до 10080 минут.")
                return
            self.store.update_settings(guild, zone=zone.text().strip(), intervals=numbers, test=test.isChecked())
            self.settings_status.setText("Часовой пояс и напоминания сохранены.")
            self.change_period()

    def updates(self):
        def latest():
            try:
                with urlopen("https://api.github.com/repos/pdanik02-debug/Bot/releases/latest", timeout=8) as result:
                    return json.load(result)["tag_name"]
            except OSError:
                raise ValueError("GitHub недоступен. Откройте страницу релизов из README.") from None
        def show(version):
            self.settings_status.setText(f"Последний выпуск GitHub: {version}. Установлено: 2.1.")
        self.submit(latest, show)

    def setup_logs(self):
        body = self.bodies["Журнал действий"]
        tools = horizontal(body)
        self.log_search = QLineEdit()
        self.log_search.setPlaceholderText("Поиск по журналу")
        self.log_level = self.combo([("Все уровни", ""), ("Ошибки", "ERROR"), ("Предупреждения", "WARNING"), ("Сведения", "INFO")])
        tools.addWidget(self.log_search, 1)
        tools.addWidget(self.log_level)
        tools.addWidget(self.button("Экспорт", self.export_logs, True))
        self.log_tabs = QTabWidget()
        self.log_widgets = []
        for title in ("Действия семьи", "Технический журнал"):
            pane = QWidget()
            outer = QVBoxLayout(pane)
            content = wrap(outer)
            content.setSpacing(8)
            self.log_widgets.append(content)
            self.log_tabs.addTab(pane, title)
        self.log_tabs.setMinimumHeight(515)
        body.addWidget(self.log_tabs)
        self.log_search.textChanged.connect(self.draw_logs)
        self.log_tabs.currentChanged.connect(self.draw_logs)
        self.log_level.currentIndexChanged.connect(self.draw_logs)

    def log_entries(self):
        term = self.log_search.text().casefold()
        if self.log_tabs.currentIndex():
            return [(line, "") for line in self.read_log().splitlines()[::-1] if term in line.casefold()
                    and (not self.log_level.currentData() or f" {self.log_level.currentData()} " in line)]
        members = {row["member"]: row["name"] for row in self.store.directory(self.current_guild())}
        return [(f"{members.get(row['actor'], 'Garpi')} · {row['action']}",
                 f"{self.local_date(row['stamp']):%d.%m %H:%M} · Сбор №{row['event']:03d}" if row["event"]
                 else f"{self.local_date(row['stamp']):%d.%m %H:%M}")
                for row in self.store.audit(self.current_guild()) if term in
                f"{row['action']} {row['event']} {members.get(row['actor'], '')}".casefold()]

    def draw_logs(self, *_):
        content = self.log_widgets[self.log_tabs.currentIndex()]
        clear(content)
        for text, stamp in self.log_entries():
            self.row_card(content, text, stamp, "")
        if not content.count():
            content.addWidget(label("Записей нет", "muted"))
        content.addStretch()

    def export_logs(self):
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт журнала", "garpi-log.csv", "CSV (*.csv)")
        if path:
            with open(path, "w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream, delimiter=";")
                writer.writerow(("Запись", "Время"))
                writer.writerows((self.safe_csv(text), stamp) for text, stamp in self.log_entries())
