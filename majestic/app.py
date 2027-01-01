import asyncio
import json
import logging
import os
import sqlite3
import sys
import traceback
from pathlib import Path

import discord
from PySide6.QtCore import QSettings, QStandardPaths, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (QApplication, QFileDialog, QInputDialog, QLineEdit,
                               QMainWindow, QMessageBox, QPushButton, QSystemTrayIcon)

from .bot import FamilyBot
from .discord_desktop import DiscordDesktopActions
from .store import Store

SERVICE = "Cramer Helper"
from .server_api import VERSION
LEGACY_SERVICE = "Majestic Family Control"
LOG = logging.getLogger(__name__)
def log_traceback(message, error):
    # Exception messages and source snippets can contain API URLs or credentials.
    frames = "\n".join(f'  File "{frame.filename}", line {frame.lineno}, in {frame.name}'
                       for frame in traceback.extract_tb(error.__traceback__))
    LOG.error("%s (%s)\nTraceback (most recent call last):\n%s\n%s",
              message, type(error).__name__, frames, type(error).__name__)


def credential_store():
    if sys.platform != "win32":
        raise RuntimeError("Хранилище учётных данных Windows недоступно.")
    from keyring.backends.Windows import WinVaultKeyring
    return WinVaultKeyring()


class BotThread(QThread, DiscordDesktopActions):
    state = Signal(str)
    telegram_state = Signal(str)
    stop_requested = False

    def __init__(self, store, token, telegram_token=None, *, reconnect=True, test_profile=None):
        super().__init__()
        self.store, self.token = store, token
        self.telegram_token = telegram_token
        self.reconnect = reconnect
        self.test_profile = test_profile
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
            log_traceback("Ошибка работы бота", exc)
            self.state.emit("Ошибка подключения")
        finally:
            self.token = None
            self.telegram_token = None
            self.telegram_state.emit("Остановлен")
            self.loop = None

    async def serve(self):
        self.loop = asyncio.get_running_loop()
        self.loop.set_exception_handler(self.log_async_error)
        LOG.info("Запуск подключения к Discord")
        self.state.emit("Подключение")
        guild_id = self.test_profile.guild_id if self.test_profile else None
        async with FamilyBot(self.store, self.state.emit, test_guild=guild_id) as self.bot:
            telegram_task = None
            if not self.test_profile and self.telegram_token and not self.stop_requested:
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
                    if self.test_profile:
                        try:
                            await self.test_profile.connect(self.bot, self.token, reconnect=self.reconnect)
                        except ValueError as error:
                            self.state.emit(str(error))
                            return
                    else:
                        await self.bot.start(self.token, reconnect=self.reconnect)
            finally:
                if telegram_task:
                    telegram_task.cancel()
                    await asyncio.gather(telegram_task, return_exceptions=True)
        self.state.emit("Остановлен")

    @staticmethod
    def inventory_error(error):
        log_traceback("Не удалось обновить состав Discord", error)

    @staticmethod
    def log_async_error(_loop, context):
        if error := context.get("exception"):
            log_traceback("Ошибка фоновой задачи Discord", error)
        else:
            LOG.error("Ошибка фоновой задачи Discord")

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

    def __init__(self, task, operation=""):
        super().__init__()
        self.task = task
        self.operation = operation

    def run(self):
        try:
            self.result.emit(self.task())
        except Exception as exc:
            log_traceback("Ошибка локальной операции" + (f" · {self.operation}" if self.operation else ""), exc)
            from .persistence import sqlite_message
            if isinstance(exc, sqlite3.Error):
                self.error.emit(sqlite_message(exc))
            else:
                self.error.emit(str(exc) if isinstance(exc, ValueError) else
                                "Ошибка операции (%s). Результат не подтверждён." % type(exc).__name__)


class Window(QMainWindow):
    def button(self, text, callback, primary=False):
        button = QPushButton(text)
        button.clicked.connect(lambda _checked=False: callback())
        if primary:
            button.setObjectName("primary")
        return button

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
        # Read through Win32 independently of the QSettings process cache.
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
                actual = winreg.QueryValueEx(key, "MajesticFamilyControl")[0]
        except FileNotFoundError:
            actual = None
        if (registry.status() != QSettings.Status.NoError
                or actual != (subprocess.list2cmdline(command) if enabled else None)):
            raise ValueError("Не удалось подтвердить автозапуск Windows. Проверьте права на запись в реестр.")

    def submit(self, task, done=lambda _: None, *, quiet=False, on_error=None, operation=""):
        if self.job is not None:
            if not quiet:
                QMessageBox.information(self, SERVICE, "Дождитесь завершения текущей операции.")
            return
        job = self.job = Job(task, operation)
        self.job_callback = done
        self.job_error_callback = on_error
        job.result.connect(self.deliver_job, Qt.ConnectionType.QueuedConnection)
        if not quiet:
            job.error.connect(self.job_error, Qt.ConnectionType.QueuedConnection)
        job.finished.connect(self.job_finished)
        job.finished.connect(job.deleteLater)
        job.start()

    def deliver_job(self, data):
        try:
            self.job_callback(data)
        except Exception as exc:
            log_traceback("Ошибка обработки результата в Qt", exc)
            self.job_error("Не удалось обновить интерфейс. Подробности в техническом журнале.")

    def job_error(self, message):
        if self.job_error_callback:
            self.job_error_callback(message)
        else:
            QMessageBox.warning(self, SERVICE, message)

    def job_finished(self):
        self.job = None
        continuation = getattr(self, "job_continuation", None)
        self.job_continuation = None
        if continuation and not self.exit_requested:
            continuation()
        if self.exit_requested:
            self.quit()

    def read_log(self):
        try:
            with (self.directory / "app.log").open("rb") as handle:
                handle.seek(max(0, handle.seek(0, 2) - 24000))
                return handle.read().decode("utf-8", errors="replace")
        except OSError:
            return ""

    def backup_snapshot(self, destination):
        profile = getattr(self, "test_profile", None)
        if profile and not Path(destination).resolve().is_relative_to(self.directory.resolve()):
            raise ValueError("Сохраняйте копии TEST внутри каталога тестового профиля.")
        self.store.backup(destination)
        metadata = {"application_version": VERSION}
        Path(str(destination) + ".json").write_text(json.dumps(metadata, ensure_ascii=False) + "\n", encoding="utf-8")

    def backup(self):
        path, _ = QFileDialog.getSaveFileName(self, "Резервная копия", "majestic-backup.sqlite3", "SQLite (*.sqlite3)")
        if path and Path(path).resolve() == Path(self.store.path).resolve():
            QMessageBox.warning(self, SERVICE, "Выберите отдельный файл для резервной копии.")
        elif path:
            self.submit(lambda: self.backup_snapshot(path),
                        lambda _: QMessageBox.information(self, SERVICE, "Резервная копия сохранена."))

    @staticmethod
    def saved_token(platform):
        vault = credential_store()
        for service in (SERVICE, "Garpi Helper", LEGACY_SERVICE):
            token = vault.get_password(service, platform)
            if token:
                return token
        return None

    def discord_token(self):
        profile = getattr(self, "test_profile", None)
        if not profile:
            return self.saved_token("discord")
        token = credential_store().get_password(profile.name, "discord")
        if token and token == self.saved_token("discord"):
            raise ValueError("Для TEST требуется отдельный токен Discord.")
        return token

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
            profile = getattr(self, "test_profile", None)
            try:
                if profile and (platform != "discord" or token.strip() == self.saved_token("discord")):
                    QMessageBox.warning(self, SERVICE, "Для TEST требуется отдельный токен Discord.")
                    return
                credential_store().set_password(profile.name if profile else SERVICE, platform, token.strip())
            except Exception:
                QMessageBox.warning(self, SERVICE, "Не удалось сохранить токен в хранилище Windows.")

    def start_bot(self):
        if getattr(self, "remote_connection", None) or getattr(self, "remote_pending_restart", False):
            self.controls()
            return
        if self.worker:
            return
        try:
            token = self.discord_token()
        except ValueError as error:
            self.set_state(str(error))
            return
        except Exception:
            self.set_state("Хранилище Windows недоступно")
            return
        if not token:
            self.configure_token()
            return
        try:
            telegram_token = None if self.test_profile else self.saved_token("telegram")
        except Exception:
            telegram_token = None
        self.worker = BotThread(self.store, token, telegram_token,
                                reconnect=self.preferences.value("reconnect", True, type=bool), test_profile=self.test_profile)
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
        local = not getattr(self,"remote_connection",None) and not getattr(self,"remote_pending_restart",False)
        self.start_button.setEnabled(self.worker is None and local)
        for button, action in getattr(self,"local_connection_buttons",()):
            button.setEnabled(local and (self.worker is not None if action=="stop" else self.worker is None))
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


def configure_fonts(app):
    if sys.platform != "win32" or app.platformName() != "offscreen":
        return
    from PySide6.QtGui import QFont, QFontDatabase, QFontMetrics
    font_dir = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Fonts"
    loaded = [QFontDatabase.addApplicationFont(str(font_dir / name))
              for name in ("segoeui.ttf", "segoeuib.ttf", "arial.ttf", "arialbd.ttf")]
    families = {family for font_id in loaded if font_id >= 0
                for family in QFontDatabase.applicationFontFamilies(font_id)}
    for family in ("Segoe UI", "Arial"):
        if family in families and QFontMetrics(QFont(family)).inFont("Я"):
            app.setFont(QFont(family, 10))
            return
    raise RuntimeError("Qt offscreen не загрузил шрифт с кириллицей.")


def migrate_data_directory(destination):
    """Take a consistent copy of the previous local database, keeping the original."""
    import shutil
    from contextlib import closing
    from tempfile import TemporaryDirectory, mkdtemp

    if (destination / "majestic.sqlite3").exists():
        return
    old = destination.parent / "MajesticFamilyControl"
    source = old / "majestic.sqlite3"
    if not source.is_file():
        return
    destination.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination) as folder:
        staged = Path(folder) / "majestic.sqlite3"
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as incoming, \
                closing(sqlite3.connect(staged)) as outgoing:
            incoming.backup(outgoing)
            if outgoing.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("Не удалось проверить прежнюю базу данных.")
        # Publish without replacing a database created by a concurrent first start.
        try:
            publish = os.rename if os.name == "nt" else os.link
            publish(staged, destination / "majestic.sqlite3")
        except FileExistsError:
            return
    if (old / "backups").is_dir():
        backups = destination / "backups"
        try:
            backups.mkdir()
        except FileExistsError:
            # Keep SQLite files and their sidecars together, without merging sets.
            backups = Path(mkdtemp(prefix="legacy-", dir=backups))
        shutil.copytree(old / "backups", backups, dirs_exist_ok=True)


def main():
    from logging.handlers import RotatingFileHandler
    from tempfile import TemporaryDirectory
    from .ui import GarpiWindow, PAGES, STYLE

    from .test_profile import database_guilds, read_test_profile

    profile = read_test_profile(sys.argv[1:])
    smoke = "--smoke-test" in sys.argv
    temporary = TemporaryDirectory() if smoke else None

    app = QApplication(sys.argv)
    configure_fonts(app)
    app.setApplicationName("CramerHelper")
    if profile:
        stable = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
        try:
            stable_guilds = database_guilds(stable / "majestic.sqlite3") | database_guilds(
                stable.parent / "MajesticFamilyControl" / "majestic.sqlite3")
            if profile.guild_id in stable_guilds:
                raise ValueError("Этот сервер уже используется в рабочей базе Cramer.")
        except (ValueError, OSError, sqlite3.Error) as error:
            QMessageBox.warning(None, SERVICE, str(error) if isinstance(error, ValueError)
                                else "Не удалось проверить изоляцию рабочего профиля.")
            return 1
        app.setApplicationName(profile.name)
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(STYLE)
    directory = Path(temporary.name if temporary else QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.AppLocalDataLocation))
    if not smoke and not profile and not QSettings("Majestic", "FamilyControl").value("remote_address", ""):
        migrate_data_directory(directory)
    if profile:
        try:
            profile.check_database(directory / "majestic.sqlite3")
        except (ValueError, OSError, sqlite3.Error):
            QMessageBox.warning(None, SERVICE, "Не удалось подтвердить принадлежность базы профилю TEST.")
            return 1
    directory.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO,
        handlers=[RotatingFileHandler(directory / "app.log", maxBytes=1_000_000,
                                      backupCount=2, encoding="utf-8")],
    )
    # Emit application-owned Discord summaries only. Library errors can include request URLs.
    logging.getLogger("discord").setLevel(logging.CRITICAL + 1)
    LOG.info("Запуск Cramer Helper")
    address = QSettings("Majestic", "FamilyControl").value("remote_address", "") if not smoke and not profile else ""
    connection = None
    if address:
        from .remote_desktop import RemoteStore
        from .server_api import ServerConnection
        temporary = TemporaryDirectory()
        try:
            key = credential_store().get_password("CramerHelper Remote", address)
            if not key:
                raise ValueError("Ключ владельца недоступен.")
            settings = QSettings("Majestic", "FamilyControl")
            connection = ServerConnection(address,key,loopback=bool(settings.value("ssh_target","")))
        except Exception:
            QMessageBox.warning(None, SERVICE, "Нет действующих настроек подключения к VPS.")
        isolated = Store(Path(temporary.name) / "offline.sqlite3")
        store = RemoteStore(connection, isolated) if connection else isolated
    else:
        store = Store(directory / "majestic.sqlite3")
    window = GarpiWindow(store, directory, smoke=smoke, test_profile=profile)
    if address:
        window.remote_pending_restart = True
        window.remote_connection = connection
        window.controls()
        if connection:
            window.remote_timer.start()
            QTimer.singleShot(0, window.poll_remote)
    window.show()
    if smoke:
        from .rc12_navigation import SECTIONS
        from .navigation import DESTINATIONS, PARENT
        from .telegram import Telegram

        # Only the isolated smoke database is used here, never the user's profile.
        from .persistence import save_preferences
        preferences = QSettings(str(directory / "smoke.ini"), QSettings.Format.IniFormat)
        save_preferences(preferences, {"tray":False}, {"tray":True})
        if not preferences.value("tray",False,type=bool):
            return 1
        store.update_settings(1, zone="Asia/Tokyo")
        if Store(directory / "majestic.sqlite3").settings(1)["zone"] != "Asia/Tokyo":
            return 1
        routes=[(section,tab,target) for section,tabs in SECTIONS.items() for tab,target in tabs.items()]
        window.receive_inventory([dict(id=1,name="Cramer Smoke Test",owner_access=True,
                                       available=True,channels=[],roles=[],voice=[])])

        def check(index=0):
            if (not callable(Telegram) or window.stack.count()!=len(PAGES)
                    or list(window.rc12_nav_items)!=list(DESTINATIONS)
                    or len(DESTINATIONS)!=12 or len(routes)!=65):
                app.exit(1)
                return
            if index==len(routes):
                window.event_form({"event_type":"regular"})
                if window.stack.currentIndex()!=window.rc12_event_index:
                    app.exit(1)
                    return
                window.event_form({"event_type":"capt"})
                if window.stack.currentIndex()!=window.rc12_event_index:
                    app.exit(1)
                    return
                window.quit()
                return
            section,tab,target=routes[index]
            window.open_rc12_route(section,tab)
            if (window.stack.currentIndex()!=PAGES.index(target)
                    or window.nav.currentItem().data(Qt.ItemDataRole.UserRole)!=PARENT[section,tab]):
                app.exit(1)
                return
            QTimer.singleShot(50, lambda: check(index+1))
        QTimer.singleShot(100, check)
    return app.exec()
