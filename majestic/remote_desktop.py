"""Windows connection settings and a server-backed application store."""
import asyncio
import sqlite3
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
import time
import threading

from PySide6.QtCore import QProcess, QTimer
from PySide6.QtWidgets import QFileDialog, QInputDialog, QLineEdit

from .server_api import ACTIONS, READS, WRITES, ServerConnection, TransportError
from .store import Store


def cache_render(method):
    @wraps(method)
    def run(self, *args, **kwargs):
        if not isinstance(self.store, RemoteStore):
            return method(self, *args, **kwargs)
        with self.store.render():
            return method(self, *args, **kwargs)
    return run


class RemoteStore:
    _bonus = staticmethod(Store._bonus)
    validate = staticmethod(Store.validate)

    def __init__(self, connection, empty_store):
        self.connection, self.empty_store = connection, empty_store
        self.cache = {}
        self.online = False
        self.rendering = False
        self.ui_thread = threading.get_ident()
        self.pending = {}
        self.render_keys = set()
        self.read_errors = {}
        self.last_received = {}
        self.generation = 0
        self.retry_after = 0
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="cramer-read")

    @contextmanager
    def render(self):
        previous = self.rendering
        self.rendering = True
        try:
            yield
        finally:
            self.rendering = previous

    def cached(self, method, *args, **kwargs):
        with self.render():
            return getattr(self, method)(*args, **kwargs)

    def invalidate(self, *, drop=False):
        self.generation += 1
        self.read_errors.clear()
        if drop:
            self.last_received.clear()
        self.cache = {} if drop else {key: (0,entry[1]) for key,entry in self.cache.items()}
        for future, _ in self.pending.values():
            future.cancel()
        self.pending.clear()

    def drain(self):
        changed = False
        for key, (future, generation) in tuple(self.pending.items()):
            if not future.done():
                continue
            del self.pending[key]
            if future.cancelled() or generation != self.generation:
                continue
            try:
                result = future.result()
            except (ValueError, OSError, TimeoutError):
                self.retry_after = time.monotonic() + 4
                self.read_errors[key] = "Не удалось получить данные API"
                changed |= key in self.render_keys
                continue
            changed |= key in self.render_keys and key in self.read_errors
            self.read_errors.pop(key, None)
            old = self.cache.get(key)
            if old is None and len(self.cache) >= 500:
                oldest = next(iter(self.cache))
                self.cache.pop(oldest)
                self.last_received.pop(oldest, None)
            self.last_received[key] = time.time()
            self.cache[key] = time.monotonic(), result
            changed |= key in self.render_keys and (old is None or old[1] != result)
        return changed

    def snapshot_status(self):
        """Return availability and the oldest receipt time for the visible queries."""
        keys = self.render_keys
        missing = not keys or any(key not in self.cache for key in keys)
        stamp = None if missing else min((self.last_received.get(k, 0) for k in keys), default=0)
        if not self.online or any(key in self.read_errors for key in keys):
            return ("Нет связи с API" if not self.online else "Ошибка чтения API"), stamp
        if missing:
            return "Получаем данные с сервера…", None
        if any(key in self.pending or not self.cache[key][0] for key in keys):
            return "Обновляем данные…", stamp
        return "Данные получены", stamp

    def fresh(self, method, *args, **kwargs):
        return self.connection.call("read", method, *args, **kwargs)

    def __getattr__(self, method):
        if method in READS:
            def read(*args, **kwargs):
                key = (method, repr(args), repr(kwargs))
                entry = self.cache.get(key)
                now = time.monotonic()
                if threading.get_ident() != self.ui_thread:
                    return self.fresh(method,*args,**kwargs)
                if self.online and not self.rendering:
                    return self.fresh(method, *args, **kwargs)
                self.render_keys.add(key)
                if (self.online and now >= self.retry_after and (not entry or now-entry[0] > 4)
                        and key not in self.pending and len(self.pending) < 40):
                    self.pending[key] = (self.executor.submit(self.fresh, method, *args, **kwargs), self.generation)
                if entry:
                    return entry[1]
                return getattr(self.empty_store, method)(*args, **kwargs)
            return read
        if method in WRITES:
            def write(*args, **kwargs):
                result = self.connection.call("write", method, *args, **kwargs)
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
        buttons.addWidget(self.button("Проверить соединение", lambda: self.poll_remote(manual=True), True))
        diagnostics = horizontal(layout)
        diagnostics.addWidget(self.button("Туннель SSH",self.configure_tunnel))
        diagnostics.addWidget(self.button("Диагностика задержки",self.latency_dialog))
        self.tunnel_started = self.tunnel_ready = None
        self.remote_capabilities = set()
        self.remote_health_due = 0
        self.remote_failures = 0
        self.remote_retry_at = 0
        self.network_metric = "Нет измерения"
        self.remote_render_timer = QTimer(self, interval=220)
        self.remote_render_timer.timeout.connect(self.finish_remote_reads)
        self.remote_render_timer.start()
        self.tunnel_status = label("SSH · ручное подключение","muted")
        layout.addWidget(self.tunnel_status)
        body.addWidget(card)
        self.tunnel = QProcess(self)
        self.tunnel.setStandardOutputFile(QProcess.nullDevice())
        self.tunnel.setStandardErrorFile(QProcess.nullDevice())
        self.tunnel.errorOccurred.connect(lambda _: self.tunnel_status.setText("SSH недоступен. Проверьте OpenSSH, ключ и known_hosts."))
        self.tunnel.finished.connect(self.tunnel_finished)
        self.remote_timer = QTimer(self, interval=12000)
        self.remote_timer.timeout.connect(self.poll_remote)

    def configure_tunnel(self):
        from .ssh_tunnel import arguments
        if self.smoke or self.test_profile or self.worker:
            return self.warn("Настройте туннель для отдельного подключения к VPS.")
        address = self.preferences.value("remote_address","")
        if not address:
            return self.warn("Сначала сохраните HTTPS-адрес и ключ владельца.")
        old = self.preferences.value("ssh_target","")
        target,ok = QInputDialog.getText(self,"Туннель SSH",
            "Пользователь@сервер (пусто для ручного туннеля)",text=old)
        if not ok:
            return
        target = target.strip()
        port = self.preferences.value("ssh_port",22,type=int)
        if target:
            port,ok = QInputDialog.getInt(self,"Туннель SSH","Порт SSH",port,1,65535)
            if not ok:
                return
            try:
                arguments(target,address,ssh_port=port)
            except ValueError as error:
                return self.warn(error)
        self.preferences.setValue("ssh_target",target)
        self.preferences.setValue("ssh_port",port)
        self.remote_pending_restart = True
        self.controls()
        self.tunnel_status.setText("Перезапустите приложение для изменения режима SSH.")

    def start_tunnel(self):
        from .ssh_tunnel import arguments
        target = self.preferences.value("ssh_target","")
        if not target or self.tunnel.state()!=QProcess.ProcessState.NotRunning:
            return
        try:
            args = arguments(target,self.remote_connection.address,ssh_port=self.preferences.value("ssh_port",22,type=int))
        except ValueError as error:
            self.tunnel_status.setText(str(error))
            return
        self.tunnel_status.setText("SSH · подключение через проверенный ключ хоста")
        self.tunnel_started, self.tunnel_ready = time.monotonic(), None
        self.tunnel.start("ssh",args)

    def configure_remote(self):
        from .app import credential_store
        if self.smoke or self.test_profile or self.worker:
            return self.warn("Закройте локальное подключение перед настройкой серверного режима.")
        dialog,form=self.form_dialog("Режим подключения",size=(550,360))
        address=QLineEdit(self.preferences.value("remote_address",""))
        key=QLineEdit()
        key.setEchoMode(QLineEdit.EchoMode.Password)
        mode=self.combo([("Локальный режим",False),("Сервер через HTTPS",True)])
        mode.setCurrentIndex(int(bool(address.text())))
        form.addRow("Режим",mode)
        form.addRow("Адрес HTTPS",address)
        form.addRow("Ключ владельца",key)
        for field in (address,key):
            field.setEnabled(mode.currentData())
        def changed():
            for field in (address,key):
                field.setEnabled(mode.currentData())
        mode.currentIndexChanged.connect(changed)

        def save(configured,secret=None):
            if configured:
                try:
                    credential_store().set_password("CramerHelper Remote",configured,secret)
                except Exception:
                    return self.warn("Не удалось сохранить ключ в хранилище Windows.")
            self.preferences.setValue("remote_address",configured)
            self.remote_address.setText(configured or "Адрес не задан")
            self.remote_note.setText("Перезапустите приложение для применения режима.")
            self.remote_pending_restart=True
            self.controls()
            dialog.accept()

        def verify():
            if not mode.currentData():
                return save("")
            secret=key.text().strip()
            if len(secret)<43:
                return self.warn("Укажите ключ владельца длиной не менее 43 символов.")
            try:
                connection=ServerConnection(address.text().strip(),secret)
            except ValueError as error:
                return self.warn(error)
            self.submit(connection.health,lambda _:save(connection.address,secret),operation="Проверка HTTPS")
        form.addRow(self.button("Проверить и сохранить",verify,True))
        form.addRow(self.button("Отмена",dialog.reject))
        dialog.exec()

    def tunnel_finished(self, *_):
        self.tunnel_started = self.tunnel_ready = None
        self.tunnel_status.setText("SSH · соединение закрыто. Повтор по таймеру.")

    def finish_remote_reads(self):
        if isinstance(self.store, RemoteStore) and self.store.drain():
            self.refresh()

    def load_dialog_data(self, task, done):
        if isinstance(self.store, RemoteStore):
            if self.job is not None:
                self.job_continuation = lambda: self.load_dialog_data(task,done)
                return
            self.submit(task, done, operation="Получение данных VPS")
        else:
            try:
                result = task()
            except ValueError as error:
                return self.warn(error)
            done(result)

    def read_for_dialog(self, method, args, kwargs, done):
        self.load_dialog_data(lambda:getattr(self.store,method)(*args,**kwargs),done)

    def store_write(self, task, done, *, on_error=None):
        fail = on_error or self.warn
        if isinstance(self.store, RemoteStore):
            if self.job is not None:
                return fail("Дождитесь завершения текущей операции.")
            def finished(result):
                self.store.invalidate()
                done(result)
            self.submit(task, finished, operation="Сохранение на VPS", on_error=on_error)
        else:
            try:
                result = task()
            except sqlite3.Error as error:
                from .persistence import sqlite_message
                return fail(sqlite_message(error))
            except (ValueError, OSError) as error:
                return fail(str(error))
            done(result)

    def latency_target(self):
        from urllib.parse import urlsplit
        url = urlsplit(self.remote_connection.address)
        target = self.preferences.value("ssh_target", "")
        if target:
            return target.split("@", 1)[-1], self.preferences.value("ssh_port",22,type=int), "TCP к порту SSH"
        scope = "TCP к порту HTTPS"
        if url.hostname in ("localhost", "127.0.0.1", "::1"):
            return None, None, "Внешний RTT при ручном туннеле недоступен"
        return url.hostname, url.port or 443, scope

    def latency_dialog(self):
        from .latency import diagnose
        from .ui import label
        connection = getattr(self, "remote_connection", None)
        if not connection:
            return self.warn("Сначала настройте HTTPS-подключение к серверу.")
        host, port, scope = self.latency_target()
        tunnel = self.tunnel_status.text()
        def show(report):
            report.update(network_tcp_target=scope, tunnel=tunnel)
            names = {"icmp":"ICMP RTT","network_tcp":scope,"dns":"DNS HTTPS","tcp":"TCP HTTPS",
                     "tls":"TLS","ttfb":"TTFB","total":"API HTTPS","server":"Время на сервере",
                     "gateway":"Discord Gateway"}
            dialog, form = self.form_dialog("Диагностика задержки", size=(690,520))
            form.addRow(label(f"Замеры {report['samples']} · ошибки HTTPS {report['https_errors']}", "title"))
            form.addRow(label(tunnel,"muted"))
            loss = report["icmp_loss_pct"]
            form.addRow(label(f"Потери ICMP · {loss} %" if loss is not None else "Потери ICMP · нет данных"))
            for key, title in names.items():
                item = report["measurements"][key]
                details = " · ".join(f"{name} {item[name]} мс" for name in ("min","median","p95","max")) if item else "Нет данных"
                form.addRow(title, label(details))
            def save():
                path, _ = QFileDialog.getSaveFileName(dialog, "Экспорт диагностики", "cramer-latency.json", "JSON (*.json)")
                if path:
                    try:
                        Path(path).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
                    except OSError:
                        self.warn("Не удалось сохранить отчёт.")
            form.addRow(self.button("Экспорт JSON", save, True))
            dialog.exec()
        self.submit(lambda: diagnose(connection, host, port), operation="Диагностика задержки", done=show)

    def poll_remote(self, *, manual=False):
        from .latency import network_sample
        connection = getattr(self, "remote_connection", None)
        if not connection:
            self.remote_note.setText("Настройте сервер и перезапустите приложение.")
            return
        if self.job is not None or (not manual and time.monotonic() < self.remote_retry_at):
            return
        self.start_tunnel()
        health_due = time.monotonic() >= self.remote_health_due or manual
        host, port, scope = self.latency_target()

        def probe():
            health = None
            try:
                status, timings = connection.probe()
            except TransportError as error:
                if error.status != 404:
                    raise
                start = time.perf_counter()
                health = connection.health()
                status, timings = {"discord":health["discord"],"gateway_ms":None}, {"total":(time.perf_counter()-start)*1000}
            if health_due and health is None:
                health = connection.health()
            return status, timings, health, network_sample(host,port) if health_due else None

        def success(result):
            from datetime import datetime
            status, timings, health, network = result
            self.remote_capabilities=set((health or status).get("capabilities",()))
            was_online = self.store.online
            self.store.online = True
            self.remote_failures = self.remote_retry_at = 0
            revision=status.get("reset_revision")
            reset_changed=revision is not None and revision != getattr(self,"remote_reset_revision",None)
            self.remote_reset_revision=revision
            if reset_changed or not was_online:
                self.store.invalidate(drop=reset_changed)
            if self.tunnel_started:
                now = time.monotonic()
                if self.tunnel_ready is None:
                    self.tunnel_ready = now
                self.tunnel_status.setText(
                    f"SSH · подключён · доступ к HTTPS через {self.tunnel_ready-self.tunnel_started:.1f} с"
                    f" · возраст {int(now-self.tunnel_ready)} с")
            if network is not None:
                if "icmp" in network:
                    self.network_metric = f"ICMP RTT {network['icmp']:.1f} мс"
                elif "network_tcp" in network:
                    self.network_metric = f"{scope} {network['network_tcp']:.1f} мс"
                else:
                    self.network_metric = scope if not host else "Сетевой RTT · нет ответа"
            gateway = status["gateway_ms"]
            server_time = timings.get("server")
            rows = [self.network_metric, f"API HTTPS · {timings['total']:.1f} мс",
                    f"Обработка на сервере · {server_time:.1f} мс" if server_time is not None else "Обработка на сервере · нет данных",
                    f"Discord Gateway · {gateway:.1f} мс" if gateway is not None else "Discord Gateway · нет данных"]
            if health:
                self.remote_health_due = time.monotonic() + 60
                timestamp = health.get("last_backup")
                backup = datetime.fromtimestamp(timestamp).strftime("%d.%m.%Y %H:%M") if timestamp else "Нет данных"
                self.remote_health_note = f"Версия {health['version']} · Аптайм {health['uptime']} с · Копия {backup}"
                if not was_online or not self.inventory:
                    guilds=health.get("guilds", [])
                    if guilds or not self.inventory:
                        connected=status["discord"]=="Подключён"
                        self.receive_inventory([row|{"available":connected} for row in guilds])
            rows.append(getattr(self,"remote_health_note",""))
            self.remote_note.setText("\n".join(rows))
            if self.status != status["discord"]:
                self.set_state(status["discord"])
            if not was_online:
                self.load_inventory(quiet=True)
            if reset_changed or not was_online:
                self.refresh()

        def failure(message):
            self.store.online = False
            self.remote_health_due = 0
            self.remote_failures += 1
            self.remote_retry_at = time.monotonic() + min(120, 12 * 2**min(self.remote_failures-1,4))
            self.remote_note.setText(message + " Повторное подключение автоматически.")
            if self.status != "Сервер недоступен":
                self.set_state("Сервер недоступен")
        self.submit(probe, success, on_error=failure, operation="Соединение с VPS")
