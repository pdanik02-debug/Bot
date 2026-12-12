"""Windows connection settings and a server-backed application store."""
import asyncio
import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QInputDialog, QLineEdit, QMessageBox

from .server_api import ACTIONS, READS, WRITES, ServerConnection
from .store import Store


class RemoteStore:
    _bonus = staticmethod(Store._bonus)
    validate = staticmethod(Store.validate)

    def __init__(self, connection, empty_store):
        self.connection, self.empty_store = connection, empty_store
        self.cache = {}
        self.online = False

    def __getattr__(self, method):
        if method in READS:
            def read(*args, **kwargs):
                key = (method, repr(args), repr(kwargs))
                entry = self.cache.get(key)
                now = time.monotonic()
                if self.online and (not entry or now-entry[0] > 4):
                    try:
                        result = self.connection.call("read", method, *args, **kwargs)
                    except ValueError:
                        self.online = False
                    else:
                        if len(self.cache) >= 500:
                            self.cache.pop(next(iter(self.cache)))
                        self.cache[key] = (now, result)
                        return result
                if entry:
                    return entry[1]
                return getattr(self.empty_store, method)(*args, **kwargs)
            return read
        if method in WRITES:
            def write(*args, **kwargs):
                result = self.connection.call("write", method, *args, **kwargs)
                self.cache.clear()
                return result
            return write
        raise AttributeError(method)


class RemoteActions:
    def __init__(self, connection):
        self.connection = connection

    def __getattr__(self, method):
        if method not in ACTIONS:
            raise ValueError("Эта операция выполняется на VPS через служебный интерфейс.")
        async def call(*args, **kwargs):
            return await asyncio.to_thread(self.connection.call, "discord", method, *args, **kwargs)
        return call


class RemoteDesktop:
    def setup_remote_connection(self):
        from .ui import frame, horizontal, label
        body = self.bodies["Подключения"]
        card, layout = frame()
        layout.addWidget(label("Подключение к серверу", "title"))
        self.remote_address = label(self.preferences.value("remote_address", "") or "Адрес не задан", "muted")
        self.remote_note = label("Состояние не проверено", "muted")
        layout.addWidget(self.remote_address)
        layout.addWidget(self.remote_note)
        buttons = horizontal(layout)
        buttons.addWidget(self.button("Настроить адрес и ключ", self.configure_remote))
        buttons.addWidget(self.button("Проверить соединение", self.poll_remote, True))
        body.addWidget(card)
        self.remote_timer = QTimer(self, interval=12000)
        self.remote_timer.timeout.connect(self.poll_remote)

    def configure_remote(self):
        from .app import credential_store
        if self.smoke or self.test_profile or self.worker:
            return self.warn("Закройте локальное подключение перед настройкой серверного режима.")
        existing = self.preferences.value("remote_address", "")
        address, accepted = QInputDialog.getText(self, "Режим сервера", "Адрес HTTPS (пусто — локальный режим)", text=existing)
        if not accepted:
            return
        address = address.strip()
        if address:
            key, accepted = QInputDialog.getText(self, "Режим сервера", "Отдельный ключ владельца", QLineEdit.EchoMode.Password)
            if not accepted:
                return
            try:
                if len(key.strip()) < 43:
                    raise ValueError("Ключ владельца должен содержать не менее 43 символов.")
                connection = ServerConnection(address, key.strip())
                credential_store().set_password("CramerHelper Remote", connection.address, key.strip())
                address = connection.address
            except (ValueError, RuntimeError) as error:
                return self.warn(error)
            except Exception:
                return self.warn("Не удалось сохранить ключ в хранилище Windows.")
        self.preferences.setValue("remote_address", address)
        self.remote_address.setText(address or "Адрес не задан")
        self.remote_note.setText("Перезапустите приложение для применения режима.")
        self.remote_pending_restart = True
        self.controls()

    def poll_remote(self):
        connection = getattr(self, "remote_connection", None)
        if not connection:
            self.remote_note.setText("Настройте сервер и перезапустите приложение.")
            return
        if self.job is not None:
            return

        def probe():
            start = time.monotonic()
            health = connection.health()
            return health, round((time.monotonic()-start)*1000)

        def success(result):
            from datetime import datetime
            health, delay = result
            self.store.online = True
            backup = datetime.fromtimestamp(health["last_backup"]).strftime("%d.%m.%Y %H:%M") if health["last_backup"] else "Нет данных"
            self.remote_note.setText(f"Сервер подключён · API {health['version']} · {delay} мс\n"
                                     f"Discord · {health['discord']} · Аптайм {health['uptime']} с · Копия {backup}")
            if self.status != health["discord"]:
                self.set_state(health["discord"])

        def failure(message):
            self.store.online = False
            self.remote_note.setText(message + " Повторное подключение автоматически.")
            if self.status != "Сервер недоступен":
                self.set_state("Сервер недоступен")
        self.submit(probe, success, on_error=failure, operation="Соединение с VPS")
