"""Headless single-instance Cramer process for a dedicated Linux host."""
import argparse
import asyncio
from contextlib import contextmanager
import hashlib
import discord
import hmac
import logging
import json
import shutil
import os
from pathlib import Path
import signal
import sqlite3
import ssl
import time

from aiohttp import web

from .bot import FamilyBot
from .discord_desktop import DiscordDesktopActions
from .server_api import ACTIONS, CAPABILITIES, PROTOCOL, READS, VERSION, WRITES, pack, unpack
from .store import Store
from .test_profile import TestProfile

LOG = logging.getLogger(__name__)


@contextmanager
def token_lock(directory, token):
    import fcntl

    path = directory / (".discord-" + hashlib.sha256(token.encode()).hexdigest() + ".lock")
    with path.open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Этот токен уже используется в данном каталоге блокировок.") from None
        yield


class Server(DiscordDesktopActions):
    def __init__(self, store, secret, profile=None):
        self.store = store
        self.secret = secret
        self.test_profile = profile
        self.started = time.monotonic()
        self.state = "Остановлен"
        self.bot = None

    def app(self, staff=None):
        @web.middleware
        async def authenticate(request, handler):
            expected = ("Bearer " + self.secret).encode()
            presented = request.headers.get("Authorization", "").encode()
            if not hmac.compare_digest(presented, expected):
                raise web.HTTPUnauthorized()
            return await handler(request)

        @web.middleware
        async def measure(request,handler):
            started=time.perf_counter()
            reply=await handler(request)
            reply.headers["Server-Timing"]=f"cramer;dur={(time.perf_counter()-started)*1000:.3f}"
            return reply

        app = web.Application(middlewares=[measure,authenticate], client_max_size=12 * 1024 * 1024)
        app.router.add_get("/v1/health", self.health)
        app.router.add_get("/v1/probe",self.probe)
        app.router.add_post("/v1/rpc", self.rpc)
        if staff is not None:
            app.router.add_post("/v1/staff/revoke", staff.revoke_all)
        return app

    def gateway_latency(self):
        import math
        bot=self.bot
        if self.state!="Подключён" or not bot or not bot.is_ready():
            return None
        latency=bot.latency
        return round(latency*1000,2) if math.isfinite(latency) and latency>=0 else None

    async def probe(self,_):
        guild=self.test_profile.guild_id if self.test_profile else None
        revision=await asyncio.to_thread(self.store.reset_revision,guild)
        return web.json_response(pack({"version":VERSION,"protocol":PROTOCOL,"discord":self.state,
                                       "gateway_ms":self.gateway_latency(),"reset_revision":revision,"capabilities":CAPABILITIES}))

    async def health(self, _):
        def health_details():
            folder = self.store.path.parent/"backups"
            try:
                backup = json.loads((folder/"status.json").read_text(encoding="utf-8"))
            except (OSError,ValueError):
                backup = {}
            backup["free"] = shutil.disk_usage(self.store.path.parent).free
            if not backup.get("stamp"):
                latest = max(folder.glob("*.sqlite3"),key=lambda p:p.stat().st_mtime,default=None)
                if latest:
                    meta = latest.stat()
                    backup.update(stamp=int(meta.st_mtime),size=meta.st_size)
            guilds = [{"id":key,"name":row["name"],"available":False} for key,row in self.store.guild_info().items()
                      if not self.test_profile or key==self.test_profile.guild_id]
            return backup,guilds
        backup,guilds = await asyncio.to_thread(health_details)
        connected={guild.id:guild for guild in self.bot.guilds if not guild.unavailable
                   and (not self.test_profile or guild.id==self.test_profile.guild_id)} if self.bot and hasattr(self.bot,"guilds") and self.bot.is_ready() else {}
        merged={row["id"]:row for row in guilds}
        merged.update((key,{"id":key,"name":guild.name,"available":True}) for key,guild in connected.items())
        guilds=list(merged.values())
        return web.json_response(pack(dict(protocol=PROTOCOL,version=VERSION,discord=self.state,capabilities=CAPABILITIES,
            uptime=round(time.monotonic()-self.started),last_backup=backup.get("stamp",0),backup=backup,guilds=guilds,gateway_ms=self.gateway_latency())))

    def read_value(self, method, args, kwargs):
        if method in ("lineup","registration","event_scope","event_detail"):
            event=args[0] if args else kwargs.get("event")
            guild=self.test_profile.guild_id if self.test_profile else None
            if not self.store.event(event,guild,include_hidden=True):
                raise ValueError("Мероприятие недоступно.")
        if method=="capt_blocking_sheets":
            # RC6 Windows uses this list solely to offer cancellation during deletion.
            # RC7 deletion keeps the linked statements and does not offer this choice.
            return []
        if method == "event" and self.test_profile:
            event=args[0] if args else kwargs.get("event")
            return self.store.event(event,self.test_profile.guild_id,include_hidden=kwargs.get("include_hidden",False))
        return getattr(self.store,method)(*args,**kwargs)

    async def rpc(self, request):
        try:
            version, kind, method, args, kwargs = unpack(await request.json())
            if version != PROTOCOL or not isinstance(args, list) or not isinstance(kwargs, dict):
                raise ValueError("Версии клиента и API несовместимы.")
            allowed = {"read": READS, "write": WRITES, "discord": ACTIONS}.get(kind, ())
            if method not in allowed:
                raise ValueError("Операция API недоступна.")
            if method == "update_settings" and {"capt_review_roles","capt_rate","capt_damage_rate"}.intersection(kwargs):
                raise ValueError("Роли и ставки каптов сохраняются через настройки с проверкой Discord.")
            if self.test_profile and (kind == "write" or method.startswith(("rc12_","capt_","payout_","desktop_capt","desktop_payout","desktop_settlement","settlement")) or method in ("attendance_summary","statistics_period","publish_statistics","publish_family_hub","statistics_reset","statistics_periods","reset_statistics_period","finance_history","finance_overview","family_rating","personal_paid","desktop_finance_cleanup","legacy_finance_file","archive_test_rows","people_config","combined_log_routes","personnel_settings","combined_logs","personnel_baseline")):
                guild = args[0] if args else kwargs.get("guild")
                if guild != self.test_profile.guild_id:
                    raise ValueError("Запись вне TEST-сервера недоступна.")
            if kind == "discord":
                if method == "update_bot_identity":
                    avatar = args[2] if len(args) > 2 else kwargs.get("avatar")
                    if avatar is not None and (not isinstance(avatar, bytes) or len(avatar)>8*1024*1024):
                        raise ValueError("Недопустимый размер изображений профиля.")
                if not self.bot:
                    raise ValueError("Discord ещё подключается.")
                value = await getattr(self, method)(*args, **kwargs)
            elif kind == "read":
                value = await asyncio.to_thread(self.read_value, method, args, kwargs)
                if (method=="people_config" and value.get("catalog") and
                        request.headers.get("X-Cramer-Version") is None):
                    value=dict(value)
                    value["ranks"]=value.pop("legacy_ranks")
                    value.pop("catalog")
            else:
                value = await asyncio.to_thread(getattr(self.store, method), *args, **kwargs)
            return web.json_response(pack(value))
        except ValueError as error:
            return web.json_response(pack({"error": str(error)}), status=409)
        except sqlite3.Error as error:
            from .persistence import sqlite_message
            return web.json_response(pack({"error": sqlite_message(error)}), status=409)
        except (TypeError, KeyError):
            return web.json_response(pack({"error": "Неверные параметры запроса."}), status=409)
        except Exception as error:
            LOG.error("Ошибка операции API (%s)", type(error).__name__)
            raise web.HTTPInternalServerError() from None


async def refresh_directory(service):
    while True:
        await asyncio.sleep(240)
        bot = service.bot
        if bot and bot.is_ready():
            for guild in bot.guilds:
                if service.test_profile and guild.id != service.test_profile.guild_id:
                    continue
                try:
                    if await bot.call("guild_enabled", guild.id):
                        await service.sync_directory(guild)
                except (ValueError, OSError, discord.DiscordException):
                    LOG.warning("Синхронизация состава задержана")


async def serve(args, token, secret, profile):
    path = args.database.resolve()
    if profile:
        profile.check_database(path)
    service = Server(Store(path), secret, profile)
    ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ssl_context.minimum_version = ssl.TLSVersion.TLSv1_2
    ssl_context.load_cert_chain(args.cert, args.key)
    staff = None
    staff_runner = None
    if args.staff_config:
        from .staff_server import StaffServer
        config = json.loads(args.staff_config.read_text(encoding="utf-8"))
        roles = {}
        for guild, bindings in config["guilds"].items():
            deputy, leader = (int(bindings[key]) for key in ("deputy", "leader"))
            if min(int(guild), deputy, leader) <= 0 or len({int(guild), deputy, leader}) != 3:
                raise ValueError("Укажите отдельные Discord ID сервера, Deputy и Leader.")
            roles[int(guild)] = frozenset((deputy, leader))
        credential_dir = Path(os.environ["CREDENTIALS_DIRECTORY"])
        client_secret = (credential_dir / "staff-oauth-secret").read_text().strip()
        staff = StaffServer(service, str(config["client_id"]), client_secret, config["redirect_uri"], roles)
        staff_runner = web.AppRunner(staff.app(), access_log=None)
    runner = web.AppRunner(service.app(staff), access_log=None)
    await runner.setup()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    async with FamilyBot(service.store, lambda state: setattr(service, "state", state),
                         test_guild=profile.guild_id if profile else None) as bot:
        try:
            service.bot = bot
            bot.staff_access_api = staff
            await web.TCPSite(runner, args.host, args.port, ssl_context=ssl_context).start()
            if staff_runner:
                await staff_runner.setup()
                await web.TCPSite(staff_runner, args.staff_host, args.staff_port, ssl_context=ssl_context).start()
            service.state = "Подключение"
            start = profile.connect(bot, token, reconnect=True) if profile else bot.start(token, reconnect=True)
            gateway = asyncio.create_task(start)
            shutdown = asyncio.create_task(stop.wait())
            directory_refresh = asyncio.create_task(refresh_directory(service))
            try:
                done, _ = await asyncio.wait((gateway, shutdown), return_when=asyncio.FIRST_COMPLETED)
                if gateway in done:
                    await gateway
                    raise RuntimeError("Discord-соединение неожиданно завершилось.")
            finally:
                await bot.close()
                gateway.cancel()
                shutdown.cancel()
                directory_refresh.cancel()
                await asyncio.gather(gateway, shutdown, directory_refresh, return_exceptions=True)
        finally:
            if staff_runner:
                await staff_runner.cleanup()
            await runner.cleanup()


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--lock-dir", type=Path, required=True)
    parser.add_argument("--cert", type=Path, required=True)
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8443)
    parser.add_argument("--staff-config", type=Path)
    parser.add_argument("--staff-host", default="127.0.0.1")
    parser.add_argument("--staff-port", type=int, default=8444)
    parser.add_argument("--test-guild", type=int)
    parser.add_argument("--test-bot", type=int)
    args = parser.parse_args()
    if bool(args.test_guild) != bool(args.test_bot):
        parser.error("Для TEST укажите одновременно --test-guild и --test-bot.")
    profile = TestProfile(args.test_guild, args.test_bot) if args.test_guild else None
    credential_dir = Path(os.environ["CREDENTIALS_DIRECTORY"])
    token = (credential_dir / "discord-token").read_text().strip()
    secret = (credential_dir / "owner-key").read_text().strip()
    if not token or len(secret) < 43 or not secret.isascii():
        parser.error("Нужны токен Discord и отдельный ключ владельца не короче 43 символов.")
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("discord").setLevel(logging.CRITICAL+1)
    with token_lock(args.lock_dir, token):
        try:
            asyncio.run(serve(args, token, secret, profile))
        except Exception as error:
            LOG.error("Сервер остановлен (%s)", type(error).__name__)
            raise SystemExit(1) from None


if __name__ == "__main__":
    main()
