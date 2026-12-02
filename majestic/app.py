import asyncio
import logging
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import discord
from PySide6.QtCore import QDate, QEasingCurve, QPropertyAnimation, QSettings, QStandardPaths, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDateEdit, QFileDialog, QFormLayout,
    QGraphicsOpacityEffect, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QMainWindow, QMenu, QMessageBox, QPushButton, QStackedWidget, QStyle,
    QSystemTrayIcon, QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget,
)

from .bot import FamilyBot, STATES, missing_permissions
from .desktop import ChannelSettings, Chart, calendar_rows, caller_rows
from .store import Store, summarize, write_csv

SERVICE = "Garpi Helper"
LEGACY_SERVICE = "Majestic Family Control"
LOG = logging.getLogger(__name__)
PAGES = ("Главная", "Активные сборы", "Календарь", "История", "Состав семьи", "Личные дела",
         "Статистика", "Коллеры", "Шаблоны", "Каналы и права доступа", "Discord", "Telegram",
         "Оформление", "Настройки", "Журнал действий")
STYLE = """
QWidget { background: #17171b; color: #ecedf2; font: 14px 'Segoe UI'; }
QListWidget { background: #111114; border: 0; padding: 8px; outline: 0; }
QListWidget::item { padding: 11px; border-radius: 5px; }
QListWidget::item:selected { background: #391e25; color: #ff6677; }
QLabel#heading { font-size: 26px; font-weight: 700; color: #ff6677; }
QPushButton { background: #333642; border: 0; border-radius: 6px; padding: 9px 14px; }
QPushButton:hover { background: #484c5d; }
QPushButton:disabled { color: #858899; }
QPushButton#primary { background: #d93446; color: #ffffff; font-weight: 650; }
QLineEdit, QComboBox, QTextEdit, QTableWidget {
 background: #20232e; border: 1px solid #343746; border-radius: 5px; padding: 5px;
}
QHeaderView::section { background: #272b38; border: 0; padding: 8px; }
QTableWidget { gridline-color: #343746; selection-background-color: #52242c; }
"""


def credential_store():
    if sys.platform != "win32":
        raise RuntimeError("Хранилище учётных данных Windows недоступно.")
    from keyring.backends.Windows import WinVaultKeyring
    return WinVaultKeyring()


class BotThread(QThread):
    state = Signal(str)
    telegram_state = Signal(str)
    stop_requested = False

    def __init__(self, store, token, telegram_token=None):
        super().__init__()
        self.store, self.token = store, token
        self.telegram_token = telegram_token
        self.loop = None
        self.bot = None

    def run(self):
        try:
            asyncio.run(self.serve())
        except discord.PrivilegedIntentsRequired:
            self.state.emit("Включите Server Members Intent в Discord Developer Portal")
        except discord.LoginFailure:
            self.state.emit("Discord отклонил токен")
        except Exception as exc:
            LOG.error("Ошибка работы бота (%s)", type(exc).__name__)
            self.state.emit("Ошибка подключения")
        finally:
            self.token = None
            self.telegram_token = None
            self.telegram_state.emit("Остановлен")
            self.loop = None

    async def serve(self):
        self.loop = asyncio.get_running_loop()
        self.loop.set_exception_handler(self.log_async_error)
        self.state.emit("Подключение")
        async with FamilyBot(self.store, self.state.emit) as self.bot:
            telegram_task = None
            if self.telegram_token and not self.stop_requested:
                try:
                    from .telegram import Telegram
                    logging.getLogger("aiogram").setLevel(logging.CRITICAL + 1)
                    self.bot.telegram = Telegram(self.bot, self.telegram_token, self.telegram_state.emit)
                    telegram_task = asyncio.create_task(self.bot.telegram.run())
                except Exception as exc:
                    LOG.warning("Telegram недоступен (%s)", type(exc).__name__)
                    self.telegram_state.emit("Ошибка настройки")
            try:
                if not self.stop_requested:
                    await self.bot.start(self.token, reconnect=True)
            finally:
                if telegram_task:
                    telegram_task.cancel()
                    await asyncio.gather(telegram_task, return_exceptions=True)
        self.state.emit("Остановлен")

    async def upload_logo(self, guild_id, path):
        guild = self.bot.get_guild(guild_id)
        if not guild:
            raise ValueError("Сервер недоступен.")
        settings = await self.bot.call("settings", guild_id)
        channel = guild.get_channel(settings["channels"].get("control", 0))
        if not channel or channel.permissions_for(guild.default_role).view_channel:
            raise ValueError("Настройте закрытый канал управления для загрузки изображения.")
        if not channel.permissions_for(guild.me).attach_files:
            raise ValueError("Для загрузки логотипа разрешите боту прикреплять файлы в закрытом канале.")
        message = await channel.send("Логотип семьи Garpi", file=discord.File(path))
        return message.attachments[0].url

    async def inventory(self):
        if not self.bot.is_ready():
            return []
        return [
            {"id": guild.id, "name": guild.name,
             "settings": await self.bot.call("settings", guild.id),
             "channels": [(channel.id, channel.name,
                           not channel.permissions_for(guild.default_role).view_channel,
                           missing_permissions(channel)) for channel in guild.text_channels],
             "roles": [(role.id, role.name) for role in guild.roles if not role.is_default()]}
            for guild in self.bot.guilds
        ]

    @staticmethod
    def log_async_error(_loop, context):
        LOG.error("Ошибка фоновой задачи Discord (%s)", type(context.get("exception")).__name__)

    def stop(self):
        self.stop_requested = True
        loop, bot = self.loop, self.bot
        if loop and bot and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(lambda: asyncio.create_task(bot.close()))
            except RuntimeError:
                pass


class Job(QThread):
    result = Signal(object)
    error = Signal(str)

    def __init__(self, task):
        super().__init__()
        self.task = task

    def run(self):
        try:
            self.result.emit(self.task())
        except Exception as exc:
            LOG.error("Ошибка локальной операции (%s)", type(exc).__name__)
            self.error.emit(str(exc) if isinstance(exc, ValueError) else "Операция не выполнена. Откройте журнал работы.")


class Window(QMainWindow):
    def __init__(self, store, directory, *, smoke=False):
        super().__init__()
        self.store, self.directory = store, directory
        self.worker = None
        self.job = None
        self.restart = False
        self.exit_requested = False
        self.status = "Остановлен"
        self.telegram_status = "Не подключён"
        self.preferences = QSettings("Majestic", "FamilyControl")
        self.setWindowTitle(SERVICE)
        self.setMinimumSize(780, 510)
        self.resize(1100, 690)
        icon = self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
        self.setWindowIcon(icon)
        root = QWidget()
        layout = QHBoxLayout(root)
        self.nav = QListWidget()
        self.nav.setFixedWidth(205)
        self.nav.addItems(PAGES)
        self.stack = QStackedWidget()
        layout.addWidget(self.nav)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(root)
        self.layouts = {}
        self.tables = {}
        for name in PAGES:
            page = QWidget()
            box = QVBoxLayout(page)
            box.setContentsMargins(18, 12, 18, 12)
            heading = QLabel(name)
            heading.setObjectName("heading")
            box.addWidget(heading)
            self.layouts[name] = box
            self.stack.addWidget(page)
        self.dashboard()
        self.table("Активные сборы", ("№", "Название", "Начало", "Статус", "Канал"))
        self.table("Календарь", ("Дата", "Сборов"))
        self.table("Коллеры", ("Discord ID", "Создано", "Завершено", "Отменено", "Явка"))
        self.table("Шаблоны", ("Сервер", "Шаблон", "Место", "Мест"))
        from .control import STANDARD
        self.layouts["Шаблоны"].addWidget(QLabel("Шаблоны меняются в Discord командой /шаблон."))
        self.standard_templates = STANDARD
        self.layouts["Каналы и права доступа"].addWidget(ChannelSettings(self))
        self.table("История", ("№", "Название", "Начало", "Статус", "Канал"))
        self.table("Состав семьи", ("Discord ID", "Имя", "Сервер"))
        self.table("Личные дела", ("Discord ID", "Имя", "Игровой ник", "Статический ID", "Доступно", "Посещено"))
        self.layouts["Личные дела"].addWidget(QLabel("Редактирование в Discord через /личное_дело."))
        self.stats()
        self.appearance()
        self.discord_page()
        self.layouts["Telegram"].addWidget(QLabel(
            "Введите токен из @BotFather, затем перезапустите бота.\n"
            "Привязка · /код_привязки в Discord, затем /link КОД в Telegram."))
        self.layouts["Telegram"].addWidget(self.button("Настроить токен Telegram",
            lambda: self.configure_token("telegram"), True))
        self.layouts["Telegram"].addStretch()
        self.settings_page()
        self.log = QTextEdit(readOnly=True)
        self.layouts["Журнал действий"].addWidget(self.log)
        self.tray = QSystemTrayIcon(icon, self)
        menu = QMenu(self)
        menu.addAction("Открыть", self.showNormal)
        menu.addAction("Выход", self.quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.tray_clicked)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()
        self.nav.currentRowChanged.connect(self.navigate)
        self.nav.setCurrentRow(0)
        self.timer = QTimer(self, interval=3000)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        if not smoke and sys.platform == "win32" and not self.preferences.value("setup_shown", False, type=bool):
            QTimer.singleShot(0, self.first_run)

    def button(self, text, callback, primary=False):
        button = QPushButton(text)
        button.clicked.connect(callback)
        if primary:
            button.setObjectName("primary")
        return button

    def dashboard(self):
        box = self.layouts["Главная"]
        bar = QHBoxLayout()
        self.start_button = self.button("Запустить бота", self.start_bot, True)
        self.stop_button = self.button("Остановить", self.stop_bot)
        self.restart_button = self.button("Перезапустить", self.restart_bot)
        for button in (self.start_button, self.stop_button, self.restart_button):
            bar.addWidget(button)
        bar.addStretch()
        box.addLayout(bar)
        self.overview = QLabel()
        self.overview.setWordWrap(True)
        self.overview.setTextFormat(Qt.TextFormat.PlainText)
        box.addWidget(self.overview)
        self.chart = Chart()
        box.addWidget(self.chart)
        box.addStretch()
        self.controls()

    def table(self, page, headers):
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.horizontalHeader().setStretchLastSection(True)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.layouts[page].addWidget(table)
        self.tables[page] = table

    def stats(self):
        box = self.layouts["Статистика"]
        form = QFormLayout()
        self.period = QComboBox()
        self.period.addItems(("Всё время", "Последний день", "Последние 7 дней", "Последние 30 дней",
                              "Произвольный период"))
        today = QDate.currentDate()
        self.date_from = QDateEdit(today.addDays(-30), calendarPopup=True)
        self.date_until = QDateEdit(today, calendarPopup=True)
        for picker in (self.date_from, self.date_until):
            picker.setDisplayFormat("dd.MM.yyyy")
            picker.setEnabled(False)
        self.period.currentIndexChanged.connect(self.toggle_dates)
        self.member = QLineEdit()
        self.member.setPlaceholderText("ID участника Discord")
        form.addRow("Период", self.period)
        form.addRow("Начало", self.date_from)
        form.addRow("Конец", self.date_until)
        form.addRow("Участник", self.member)
        box.addLayout(form)
        box.addWidget(self.button("Обновить", self.refresh))
        box.addWidget(self.button("Экспортировать CSV", self.export))
        self.totals = QLabel()
        box.addWidget(self.totals)
        self.stats_chart = Chart()
        box.addWidget(self.stats_chart)
        box.addStretch()

    def toggle_dates(self, index):
        for picker in (self.date_from, self.date_until):
            picker.setEnabled(index == 4)

    def appearance(self):
        form = QFormLayout()
        self.guild = QLineEdit()
        self.guild.setPlaceholderText("ID сервера Discord")
        self.theme = QComboBox()
        self.theme.addItem("Красный")
        self.logo = QLineEdit()
        form.addRow("Сервер", self.guild)
        form.addRow("Цвет Discord Embed", self.theme)
        form.addRow("HTTPS-ссылка на логотип", self.logo)
        preview = QLabel("GARPI | КАПТ\nМесто · Штаб\nУчастники (0/30)\nGARPI FAMILY • Сбор №001")
        preview.setStyleSheet("background:#25252a; border-left:4px solid #d93446; padding:12px")
        form.addRow("Предпросмотр карточки", preview)
        box = self.layouts["Оформление"]
        box.addLayout(form)
        self.logo_preview = QLabel()
        box.addWidget(self.logo_preview)
        box.addWidget(self.button("Загрузить изображение в Discord", self.upload_logo))
        box.addWidget(self.button("Загрузить оформление", self.load_style))
        box.addWidget(self.button("Сохранить оформление", self.save_style, True))
        box.addStretch()

    def upload_logo(self):
        guild = self.guild_id()
        worker = self.worker
        if not guild:
            return
        if not worker or not worker.loop or not worker.bot:
            QMessageBox.warning(self, SERVICE, "Сначала подключите Discord-бота.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Логотип семьи", "", "Изображения (*.png *.jpg *.jpeg *.webp)")
        if not path:
            return
        image = QPixmap(path)
        if image.isNull() or Path(path).stat().st_size > 8 * 1024 * 1024:
            QMessageBox.warning(self, SERVICE, "Выберите изображение размером до 8 МБ.")
            return
        future = asyncio.run_coroutine_threadsafe(worker.upload_logo(guild, path), worker.loop)

        def show(url):
            self.logo.setText(url)
            self.logo_preview.setPixmap(image.scaledToHeight(56, Qt.TransformationMode.SmoothTransformation))
        self.submit(lambda: future.result(timeout=15), show)

    def discord_page(self):
        box = self.layouts["Discord"]
        hint = QLabel("Добавьте приложение на сервер с областями bot и applications.commands. "
                      "Включите Server Members Intent. Для проверки прав в канале используйте /настройки.")
        hint.setWordWrap(True)
        box.addWidget(hint)
        box.addWidget(self.button("Ввести или заменить токен", self.configure_token, True))
        box.addStretch()

    def settings_page(self):
        box = self.layouts["Настройки"]
        self.in_tray = QCheckBox("При закрытии сворачивать в системный трей")
        self.in_tray.setChecked(self.preferences.value("tray", True, type=bool))
        self.in_tray.toggled.connect(lambda enabled: self.preferences.setValue("tray", enabled))
        box.addWidget(self.in_tray)
        self.autostart = QCheckBox("Открывать панель при входе в Windows")
        self.autostart.setEnabled(sys.platform == "win32")
        if sys.platform == "win32":
            run = self.run_registry()
            self.autostart.setChecked(run.contains("MajesticFamilyControl"))
            self.autostart.toggled.connect(self.toggle_autostart)
        box.addWidget(self.autostart)
        box.addWidget(self.button("Сохранить резервную копию базы", self.backup))
        box.addStretch()

    @staticmethod
    def run_registry():
        return QSettings(r"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run",
                         QSettings.Format.NativeFormat)

    def toggle_autostart(self, enabled):
        registry = self.run_registry()
        if enabled:
            import subprocess
            command = [sys.executable]
            if not getattr(sys, "frozen", False):
                command.append(str(Path(__file__).resolve().parents[1] / "run.py"))
            registry.setValue("MajesticFamilyControl", subprocess.list2cmdline(command))
        else:
            registry.remove("MajesticFamilyControl")
        registry.sync()
        if registry.status() != QSettings.Status.NoError:
            QMessageBox.warning(self, SERVICE, "Не удалось изменить автозапуск Windows.")

    def navigate(self, index):
        self.stack.setCurrentIndex(index)
        page = self.stack.currentWidget()
        effect = QGraphicsOpacityEffect(page)
        page.setGraphicsEffect(effect)
        self.animation = QPropertyAnimation(effect, b"opacity", self)
        self.animation.setStartValue(0.78)
        self.animation.setEndValue(1.0)
        self.animation.setDuration(140)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
        self.refresh()

    def submit(self, task, done=lambda _: None, *, quiet=False):
        if self.job is not None:
            if not quiet:
                QMessageBox.information(self, SERVICE, "Дождитесь завершения текущей операции.")
            return
        job = self.job = Job(task)
        job.result.connect(done)
        if not quiet:
            job.error.connect(lambda message: QMessageBox.warning(self, SERVICE, message))
        job.finished.connect(self.job_finished)
        job.finished.connect(job.deleteLater)
        job.start()

    def job_finished(self):
        self.job = None
        if self.exit_requested:
            self.quit()

    def filter_report(self):
        value = self.member.text().strip()
        if value and (not value.isascii() or not value.isdecimal() or not 0 < int(value) < 2**63):
            raise ValueError("Укажите числовой ID участника Discord.")
        index = self.period.currentIndex()
        options = {"member": int(value) if value else None}
        if index == 4:
            first = self.date_from.date().toPython()
            last = self.date_until.date().toPython()
            if last < first:
                raise ValueError("Дата завершения периода должна быть не раньше его начала.")
            options["since"] = int(datetime.combine(first, datetime.min.time()).timestamp())
            options["until"] = int(datetime.combine(last + timedelta(days=1), datetime.min.time()).timestamp()) - 1
        elif index:
            options["days"] = (None, 1, 7, 30)[index]
        return options

    def refresh(self):
        page = PAGES[self.nav.currentRow()]
        if page in ("Оформление", "Discord", "Telegram", "Настройки", "Каналы и права доступа"):
            return
        try:
            filters = self.filter_report() if page == "Статистика" else {}
        except ValueError as exc:
            self.totals.setText(str(exc))
            return

        def read():
            if page == "Календарь":
                return calendar_rows(self.store.events(active=True))
            if page == "Коллеры":
                return caller_rows(self.store.analytics())
            if page == "Шаблоны":
                guilds = {row["guild"] for row in self.store.events()}
                result = [("Стандартный", name, "—", 30) for name in self.standard_templates]
                for guild in guilds:
                    result.extend((guild, name, data.get("place", "—"), data.get("capacity", 30))
                                  for name, data in self.store.template(guild).items())
                return result
            if page in ("Состав семьи", "Личные дела"):
                with self.store.db() as db:
                    if page == "Состав семьи":
                        return db.execute("SELECT member,name,guild FROM members ORDER BY name").fetchall()
                    return db.execute("""
                        SELECT m.member,m.name,COALESCE(p.nickname,'—'),COALESCE(p.static_id,'—'),
                          COUNT(e.id),COUNT(a.member) FROM members m
                        LEFT JOIN profiles p ON p.guild=m.guild AND p.member=m.member
                        LEFT JOIN roster r ON r.member=m.member
                        LEFT JOIN events e ON e.id=r.event AND e.guild=m.guild AND e.state='completed'
                        LEFT JOIN attendance a ON a.event=e.id AND a.member=m.member
                        GROUP BY m.guild,m.member ORDER BY m.name
                    """).fetchall()
            if page in ("Активные сборы", "История"):
                events = self.store.events(active=page == "Активные сборы")
                zones = {guild: ZoneInfo(self.store.settings(guild)["zone"])
                         for guild in {row["guild"] for row in events}}
                return [(row["id"], row["title"],
                         datetime.fromtimestamp(row["starts"], zones[row["guild"]]).strftime("%d.%m.%Y %H:%M"),
                         STATES[row["state"]], row["channel"]) for row in events]
            if page == "Журнал действий":
                actions = "\n".join(f"{datetime.fromtimestamp(row['stamp']):%d.%m %H:%M} · "
                                    f"{row['actor']} · №{row['event']} · {row['action']}"
                                    for row in self.store.audit())
                return f"{actions}\n\nЖурнал приложения\n{self.read_log()}"
            if page == "Главная":
                event = next((row for row in self.store.events(active=True) if row["starts"] >= time.time()), None)
                if event:
                    zone = ZoneInfo(self.store.settings(event["guild"])["zone"])
                    start = datetime.fromtimestamp(event["starts"], zone).strftime("%d.%m.%Y %H:%M")
                    event = f"№{event['id']} · {event['title']} · {start} ({zone.key})"
                return (event, summarize(self.store.report()), self.read_log(),
                        self.store.analytics(), self.store.audit()[:3])
            rows = self.store.report(**filters)
            since, until = filters.get("since"), filters.get("until")
            if filters.get("days"):
                until = int(time.time())
                since = until - filters["days"] * 86400
            analytics = self.store.analytics(since=since, until=until)
            return summarize(rows), analytics

        self.submit(read, lambda data: self.show_data(page, data), quiet=True)

    def read_log(self):
        try:
            with (self.directory / "app.log").open("rb") as handle:
                handle.seek(max(0, handle.seek(0, 2) - 24000))
                return handle.read().decode("utf-8", errors="replace")
        except OSError:
            return ""

    def show_data(self, page, data):
        if page in self.tables:
            table = self.tables[page]
            table.setRowCount(len(data))
            for row, values in enumerate(data):
                for column, value in enumerate(values):
                    table.setItem(row, column, QTableWidgetItem(str(value)))
        elif page == "Журнал действий":
            if data != self.log.toPlainText():
                self.log.setPlainText(data)
                scrollbar = self.log.verticalScrollBar()
                scrollbar.setValue(scrollbar.maximum())
        elif page == "Статистика":
            counts, analytics = data
            self.totals.setText("   ·   ".join(f"{key} {value}" for key, value in counts.items()))
            self.stats_chart.update_data(analytics)
        elif page == "Главная":
            event, totals, log, analytics, actions = data
            self.chart.update_data(analytics)
            recent_actions = "\n".join(f"№{row['event']} · {row['action']}" for row in actions) or "—"
            active = sum(row["state"] == "active" for row in analytics)
            recent = next((line for line in reversed(log.splitlines()) if " ERROR " in line or " WARNING " in line), "—")
            counts = "   ·   ".join(f"{key} {value}" for key, value in totals.items())
            self.overview.setText(f"Discord · {self.status}   Telegram · {self.telegram_status}\n"
                                  f"Активных сборов · {active}\nБлижайший сбор · {event or 'нет'}"
                                  f"\n\n{counts}\n\nПоследние действия\n{recent_actions}"
                                  f"\n\nПоследнее предупреждение · {recent}")

    def export(self):
        try:
            filters = self.filter_report()
        except ValueError as exc:
            QMessageBox.warning(self, SERVICE, str(exc))
            return
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт статистики", "statistics.csv", "CSV (*.csv)")
        if path:
            self.submit(lambda: write_csv(path, self.store.report(**filters)),
                        lambda _: QMessageBox.information(self, SERVICE, "CSV сохранён."))

    def backup(self):
        path, _ = QFileDialog.getSaveFileName(self, "Резервная копия", "majestic-backup.sqlite3", "SQLite (*.sqlite3)")
        if path and Path(path).resolve() == Path(self.store.path).resolve():
            QMessageBox.warning(self, SERVICE, "Выберите отдельный файл для резервной копии.")
        elif path:
            self.submit(lambda: self.store.backup(path),
                        lambda _: QMessageBox.information(self, SERVICE, "Резервная копия сохранена."))

    def guild_id(self):
        try:
            guild = int(self.guild.text())
            if 0 < guild < 2**63:
                return guild
        except ValueError:
            pass
        QMessageBox.warning(self, SERVICE, "Укажите числовой ID сервера Discord.")
        return None

    def load_style(self):
        guild = self.guild_id()
        if guild:
            def display(settings):
                self.theme.setCurrentText(settings["theme"])
                self.logo.setText(settings["logo"])
            self.submit(lambda: self.store.settings(guild), display)

    def save_style(self):
        guild, theme, logo = self.guild_id(), self.theme.currentText(), self.logo.text().strip()
        if not guild:
            return
        if logo and (not logo.startswith("https://") or len(logo) > 500):
            QMessageBox.warning(self, SERVICE, "Укажите HTTPS-ссылку на логотип.")
            return
        self.submit(lambda: self.store.update_settings(guild, theme=theme, logo=logo),
                    lambda _: QMessageBox.information(self, SERVICE, "Оформление сохранено."))

    @staticmethod
    def discord_token():
        vault = credential_store()
        return vault.get_password(SERVICE, "discord") or vault.get_password(LEGACY_SERVICE, "discord")

    def first_run(self):
        self.preferences.setValue("setup_shown", True)
        try:
            if not self.discord_token():
                self.configure_token()
        except Exception:
            QMessageBox.warning(self, SERVICE, "Хранилище учётных данных Windows недоступно.")

    def configure_token(self, platform="discord"):
        platform = "telegram" if platform == "telegram" else "discord"
        if sys.platform != "win32":
            QMessageBox.information(self, SERVICE, "Ввод токена доступен в Windows.")
            return
        token, ok = QInputDialog.getText(self, "Первоначальная настройка", f"Токен бота · {platform.title()}",
                                         QLineEdit.EchoMode.Password)
        if ok and token.strip():
            try:
                credential_store().set_password(SERVICE, platform, token.strip())
            except Exception:
                QMessageBox.warning(self, SERVICE, "Не удалось сохранить токен в хранилище Windows.")

    def start_bot(self):
        if self.worker:
            return
        try:
            token = self.discord_token()
        except Exception:
            self.set_state("Хранилище Windows недоступно")
            return
        if not token:
            self.configure_token()
            return
        try:
            telegram_token = credential_store().get_password(SERVICE, "telegram")
        except Exception:
            telegram_token = None
        self.worker = BotThread(self.store, token, telegram_token)
        self.worker.telegram_state.connect(self.set_telegram_state)
        self.worker.state.connect(self.set_state)
        self.worker.finished.connect(self.bot_finished)
        self.worker.finished.connect(self.worker.deleteLater)
        self.worker.start()
        self.controls()

    def set_telegram_state(self, state):
        self.telegram_status = state
        self.refresh()

    def set_state(self, state):
        self.status = state
        self.refresh()

    def stop_bot(self):
        if self.worker:
            self.worker.stop()
            self.set_state("Остановка")

    def restart_bot(self):
        self.restart = True
        self.stop_bot()

    def bot_finished(self):
        self.worker = None
        self.controls()
        if self.exit_requested:
            self.quit()
        elif self.restart:
            self.restart = False
            self.start_bot()

    def controls(self):
        self.start_button.setEnabled(self.worker is None)
        self.stop_button.setEnabled(self.worker is not None)
        self.restart_button.setEnabled(self.worker is not None)

    def tray_clicked(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.showNormal()
            self.raise_()
            self.activateWindow()

    def closeEvent(self, event: QCloseEvent):
        event.ignore()
        if self.tray.isVisible() and self.in_tray.isChecked():
            self.hide()
        else:
            self.quit()

    def quit(self):
        self.exit_requested = True
        self.timer.stop()
        if self.worker:
            self.stop_bot()
        elif not self.job:
            QApplication.instance().quit()


def main():
    from logging.handlers import RotatingFileHandler
    from tempfile import TemporaryDirectory

    smoke = "--smoke-test" in sys.argv
    temporary = TemporaryDirectory() if smoke else None

    app = QApplication(sys.argv)
    app.setApplicationName("MajesticFamilyControl")
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(STYLE)
    directory = Path(temporary.name if temporary else QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.AppLocalDataLocation))
    directory.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO,
        handlers=[RotatingFileHandler(directory / "app.log", maxBytes=1_000_000,
                                      backupCount=2, encoding="utf-8")],
    )
    # Emit application-owned Discord summaries only. Library errors can include request URLs.
    logging.getLogger("discord").setLevel(logging.CRITICAL + 1)
    window = Window(Store(directory / "majestic.sqlite3"), directory, smoke=smoke)
    window.show()
    if smoke:
        from .telegram import Telegram

        def check():
            if not callable(Telegram) or window.stack.count() != len(PAGES) or not window.overview.text():
                app.exit(1)
            else:
                window.quit()
        QTimer.singleShot(1200, check)
    return app.exec()
