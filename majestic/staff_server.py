"""Dedicated HTTPS application for the Discord-authenticated Staff client."""
import asyncio
import json
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

import discord
from aiohttp import ClientError, ClientSession, ClientTimeout, web


DISCORD = "https://discord.com/api/v10"
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
           "X-Content-Type-Options": "nosniff"}
LOGIN_TTL = 300
SESSION_TTL = 900
MAX_PENDING = 512
MAX_SESSIONS = 512


@dataclass
class Login:
    client_key: str
    expires: float
    used: bool = False
    member: int | None = None
    failed: bool = False


class StaffServer:
    def __init__(self, server, client_id, client_secret, redirect, roles):
        target = urlsplit(redirect)
        if (target.scheme != "https" or not target.hostname or target.username is not None
                or target.path != "/staff/callback" or target.query or target.fragment):
            raise ValueError("Нужен зарегистрированный HTTPS URL /staff/callback.")
        if not client_id.isdecimal() or not client_secret:
            raise ValueError("Не настроено Discord OAuth2 приложение.")
        self.server = server
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect = redirect
        self.roles = roles
        self.pending = {}
        self.sessions = {}

    def app(self):
        app = web.Application(client_max_size=4096)
        app.router.add_post("/staff/login", self.login)
        app.router.add_get("/staff/callback", self.callback, allow_head=False)
        app.router.add_post("/staff/session", self.session)
        app.router.add_post("/staff/logout", self.logout)
        app.router.add_get("/staff/guilds", self.guilds, allow_head=False)
        app.router.add_get("/staff/guilds/{guild}/directory", self.directory, allow_head=False)
        app.router.add_get("/staff/guilds/{guild}/overview", self.overview, allow_head=False)
        app.router.add_get("/staff/guilds/{guild}/claims", self.claims, allow_head=False)
        app.router.add_get("/staff/guilds/{guild}/claims/{claim}/evidence", self.evidence, allow_head=False)
        app.router.add_post("/staff/guilds/{guild}/claims/{claim}/decision", self.decide)
        app.router.add_get("/staff/guilds/{guild}/leave", self.leave_list, allow_head=False)
        app.router.add_post("/staff/guilds/{guild}/leave/{leave}/decision", self.leave_decide)
        app.router.add_get("/staff/guilds/{guild}/events/{kind}", self.events, allow_head=False)
        app.router.add_get("/staff/guilds/{guild}/voice", self.voice, allow_head=False)
        app.router.add_get("/staff/guilds/{guild}/promotions/{record}/evidence", self.promotion_evidence,
                           allow_head=False)
        app.router.add_get("/staff/guilds/{guild}/promotions/{record}/evidence/{index}",
                           self.promotion_evidence, allow_head=False)
        app.router.add_get("/staff/guilds/{guild}/work/{section}", self.work, allow_head=False)
        app.router.add_post("/staff/guilds/{guild}/work/{section}/{record}", self.work_action)
        return app

    def prune(self):
        now = time.monotonic()
        for table in (self.pending, self.sessions):
            for key, item in list(table.items()):
                expires = item.expires if isinstance(item, Login) else item[1]
                if expires <= now:
                    del table[key]

    @staticmethod
    def bearer(request):
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        if scheme != "Bearer" or not token:
            raise web.HTTPUnauthorized(headers=HEADERS)
        return token

    async def login(self, request):
        self.prune()
        if len(self.pending) >= MAX_PENDING:
            raise web.HTTPTooManyRequests(headers=HEADERS)
        state = secrets.token_urlsafe(32)
        client_key = secrets.token_urlsafe(32)
        self.pending[state] = Login(client_key, time.monotonic() + LOGIN_TTL)
        query = urlencode({"client_id": self.client_id, "response_type": "code",
                           "scope": "identify", "state": state, "redirect_uri": self.redirect})
        return web.json_response({"state": state, "client_key": client_key,
                                  "authorize": f"https://discord.com/oauth2/authorize?{query}"}, headers=HEADERS)

    async def identify(self, code):
        async with ClientSession(timeout=ClientTimeout(total=10)) as client:
            async with client.post(f"{DISCORD}/oauth2/token", allow_redirects=False, data={
                "client_id": self.client_id, "client_secret": self.client_secret,
                "grant_type": "authorization_code", "code": code, "redirect_uri": self.redirect,
            }) as response:
                response.raise_for_status()
                token = (await response.json())["access_token"]
            async with client.get(f"{DISCORD}/users/@me", allow_redirects=False,
                                  headers={"Authorization": f"Bearer {token}"}) as response:
                response.raise_for_status()
                user = await response.json()
        if user.get("bot"):
            raise ValueError("Вход бота запрещён.")
        return int(user["id"])

    async def callback(self, request):
        self.prune()
        attempt = self.pending.get(request.query.get("state"))
        if not attempt or attempt.used:
            raise web.HTTPBadRequest(headers=HEADERS)
        attempt.used = True
        code = request.query.get("code")
        if not code or request.query.get("error"):
            attempt.failed = True
        else:
            try:
                attempt.member = await self.identify(code)
            except (ClientError, asyncio.TimeoutError, ValueError, TypeError, KeyError):
                attempt.failed = True
        if attempt.failed:
            return web.Response(status=400, text="Вход через Discord не завершён.", headers=HEADERS)
        return web.Response(text="Вход подтверждён. Вернитесь в Cramer Staff.", headers=HEADERS)

    async def session(self, request):
        self.prune()
        attempt = self.pending.get(request.query.get("state"))
        if not attempt or not secrets.compare_digest(attempt.client_key.encode(), self.bearer(request).encode()):
            raise web.HTTPUnauthorized(headers=HEADERS)
        if attempt.failed:
            del self.pending[request.query["state"]]
            raise web.HTTPForbidden(headers=HEADERS)
        if attempt.member is None:
            return web.json_response({"pending": True}, headers=HEADERS, status=202)
        if not await self.allowed_guilds(attempt.member):
            self.pending.pop(request.query["state"], None)
            raise web.HTTPForbidden(headers=HEADERS)
        if self.pending.pop(request.query["state"], None) is None:
            raise web.HTTPUnauthorized(headers=HEADERS)
        if len(self.sessions) >= MAX_SESSIONS:
            raise web.HTTPTooManyRequests(headers=HEADERS)
        token = secrets.token_urlsafe(32)
        self.sessions[token] = (attempt.member, time.monotonic() + SESSION_TTL)
        return web.json_response({"token": token, "expires_in": SESSION_TTL}, headers=HEADERS)

    def member_id(self, request):
        self.prune()
        session = self.sessions.get(self.bearer(request))
        if not session:
            raise web.HTTPUnauthorized(headers=HEADERS)
        return session[0]

    async def revoke_all(self, request):
        self.pending.clear()
        self.sessions.clear()
        return web.Response(status=204, headers=HEADERS)

    async def logout(self, request):
        self.sessions.pop(self.bearer(request), None)
        return web.Response(status=204, headers=HEADERS)

    async def authorize(self, server_id, user_id):
        roles = self.roles.get(server_id)
        bot = self.server.bot
        if not roles or not bot or not bot.is_ready():
            return None
        try:
            guild = self.server.resolve_guild(server_id)
            await bot.require_guild(server_id)
            member = await guild.fetch_member(user_id)
            if member.bot or member.pending or member.is_timed_out():
                return None
            owner = user_id == await bot.system_owner_id()
            if owner or roles.intersection(role.id for role in member.roles if role.id != server_id):
                return guild
        except (discord.DiscordException, OSError, ValueError):
            return None
        return None

    async def allowed_guilds(self, user_id):
        guilds = []
        for guild_id in self.roles:
            guild = await self.authorize(guild_id, user_id)
            if guild:
                guilds.append({"id": str(guild.id), "name": guild.name})
        return guilds

    async def guilds(self, request):
        return web.json_response(await self.allowed_guilds(self.member_id(request)), headers=HEADERS)

    @staticmethod
    def number(value):
        if not value.isascii() or not value.isdecimal() or len(value) > 19:
            raise web.HTTPBadRequest(headers=HEADERS)
        number = int(value)
        if not 0 < number < 2**63:
            raise web.HTTPBadRequest(headers=HEADERS)
        return number

    async def guild_request(self, request):
        actor = self.member_id(request)
        guild = await self.authorize(self.number(request.match_info["guild"]), actor)
        if guild is None:
            raise web.HTTPForbidden(headers=HEADERS)
        return guild, actor

    async def directory(self, request):
        guild, _ = await self.guild_request(request)
        rows = await asyncio.to_thread(self.server.store.directory, guild.id)
        return web.json_response([{"id": str(row["member"]), "nickname": row["nickname"],
                                   "static_id": row["static_id"]} for row in rows if row["family"]], headers=HEADERS)

    async def overview(self, request):
        guild, _ = await self.guild_request(request)
        store = self.server.store

        def snapshot():
            events = [row for row in store.event_cards(guild.id) if row["state"] == "active"]
            roles = self.roles[guild.id]
            promotion = store.people_config(guild.id, "promotion")
            discipline = store.people_config(guild.id, "discipline")
            now = int(time.time())
            with store.db() as db:
                pending = (db.execute("SELECT count(*) FROM rc11_promotions WHERE guild=? AND state='pending'",
                                      (guild.id,)).fetchone()[0] if promotion["enabled"]
                           and roles.issubset(promotion["reviewers"]) else None)
                sanctions = (db.execute("""SELECT count(*) FROM rc11_sanctions WHERE guild=? AND state='active'
                    AND (ends IS NULL OR ends>?)""", (guild.id, now)).fetchone()[0] if discipline["enabled"]
                             and roles.issubset(discipline["verify"]) else None)
                leave = db.execute("""SELECT count(*) FROM rc13_leave WHERE guild=? AND state='approved'
                    AND starts<=? AND ends>?""", (guild.id, now, now)).fetchone()[0]
            return {
                "members": sum(bool(row["family"]) for row in store.directory(guild.id)),
                "promotions": pending, "sanctions": sanctions, "leave": leave,

                "events": [{key: row[key] for key in ("id", "title", "starts", "registered")}
                           for row in events[:50]],
                "event_count": len(events),
                "open_applications": sum(row["status"] in ("pending", "interview") and not row["archived"]
                                         for row in store.recruitment_rows(guild.id)),
                "finance": (store.finance_overview(guild.id)
                            if self.roles[guild.id].issubset(store.settings(guild.id).get("finance", {}).get("roles", []))
                            else None),
            }

        return web.json_response(await asyncio.to_thread(snapshot), headers=HEADERS)

    async def discipline_request(self, request, right="verify"):
        guild, actor = await self.guild_request(request)
        config = await asyncio.to_thread(self.server.store.people_config, guild.id, "discipline")
        if not config["enabled"] or not self.roles[guild.id].issubset(config[right]):
            raise web.HTTPForbidden(headers=HEADERS)
        return guild, actor

    async def claims(self, request):
        guild, _ = await self.discipline_request(request)
        offset = self.number(request.query["offset"]) if "offset" in request.query else 0
        rows = await asyncio.to_thread(self.server.store.sanction_claims, guild.id,
                                       pending=True, offset=offset, kinds=["transfer"])
        return web.json_response([{key: row[key] for key in ("id", "sanction", "amount", "note", "stamp")}
                                  for row in rows], headers=HEADERS)

    async def promotion_evidence(self, request):
        guild, _ = await self.guild_request(request)
        store = self.server.store
        config = await asyncio.to_thread(store.people_config, guild.id, "promotion")
        if not config["enabled"] or not self.roles[guild.id].issubset(config["reviewers"]):
            raise web.HTTPForbidden(headers=HEADERS)
        promotion = self.number(request.match_info["record"])
        index = request.match_info.get("index")
        if index is None:
            indexes = await asyncio.to_thread(store.promotion_proof, guild.id, promotion)
            return web.json_response(indexes, headers=HEADERS)
        if not index.isascii() or not index.isdecimal() or len(index) > 4:
            raise web.HTTPNotFound(headers=HEADERS)
        image = await asyncio.to_thread(store.promotion_proof, guild.id, promotion, int(index))
        if not image:
            raise web.HTTPNotFound(headers=HEADERS)
        return web.Response(body=image, content_type="image/png", headers=HEADERS)

    async def evidence(self, request):
        guild, _ = await self.discipline_request(request)
        claim = self.number(request.match_info["claim"])
        image = await asyncio.to_thread(self.server.store.sanction_evidence, guild.id, claim)
        if not image:
            raise web.HTTPNotFound(headers=HEADERS)
        return web.Response(body=image, content_type="image/png", headers=HEADERS)

    async def decide(self, request):
        guild, actor = await self.discipline_request(request)
        claim = self.number(request.match_info["claim"])
        try:
            payload = await request.json()
            if (not isinstance(payload, dict) or set(payload) - {"approve", "reason", "amount"}
                    or type(payload.get("approve")) is not bool or not isinstance(payload.get("reason"), str)
                    or ("amount" in payload and type(payload["amount"]) is not int)):
                raise ValueError("Неверный формат решения.")
        except (ValueError, TypeError):
            raise web.HTTPBadRequest(headers=HEADERS) from None
        try:
            await asyncio.to_thread(self.server.store.sanction_review, guild.id, claim, actor,
                                    payload["approve"], payload["reason"],
                                    amount=payload.get("amount"), kind="transfer")
        except ValueError as error:
            return web.json_response({"error": str(error)}, status=409, headers=HEADERS)
        return web.Response(status=204, headers=HEADERS)


    async def leave_list(self, request):
        guild, _ = await self.guild_request(request)
        return web.json_response(await asyncio.to_thread(self.server.store.leave_rows, guild.id), headers=HEADERS)

    async def leave_decide(self, request):
        guild, actor = await self.guild_request(request)
        number = self.number(request.match_info["leave"])
        try:
            data = await request.json()
            if (not isinstance(data, dict) or set(data) - {"action", "revision", "reason", "end_date"}
                    or data.get("action") not in ("approve", "reject", "extend", "finish")
                    or type(data.get("revision")) is not int or not isinstance(data.get("reason"), str)
                    or (data["action"] == "extend" and not isinstance(data.get("end_date"), str))):
                raise ValueError("Неверный формат решения.")
        except (ValueError, TypeError):
            raise web.HTTPBadRequest(headers=HEADERS) from None
        try:
            await asyncio.to_thread(self.server.store.leave_action, guild.id, number, actor,
                                    data["action"], data["revision"], data["reason"],
                                    staff=True, end_date=data.get("end_date"))
        except ValueError as error:
            return web.json_response({"error": str(error)}, status=409, headers=HEADERS)
        return web.Response(status=204, headers=HEADERS)


    async def events(self, request):
        guild, _ = await self.guild_request(request)
        kind = request.match_info["kind"]
        if kind not in ("regular", "capt"):
            raise web.HTTPNotFound(headers=HEADERS)
        rows = await asyncio.to_thread(self.server.store.event_cards, guild.id)
        return web.json_response([{key: row[key] for key in ("id", "title", "starts", "registered")}
                                  for row in rows if row["state"] == "active" and row["event_type"] == kind][:50],
                                 headers=HEADERS)

    async def voice(self, request):
        guild, _ = await self.guild_request(request)
        rows = await asyncio.to_thread(self.server.store.voice_logs, guild.id)
        return web.json_response([{key: row[key] for key in ("member", "previous", "channel", "stamp", "duration")}
                                  for row in rows], headers=HEADERS)


    async def recruitment_request(self, request):
        guild, actor = await self.guild_request(request)
        settings = await self.server.bot.call("settings", guild.id)
        config = settings.get("recruitment", {})
        assigned = set(config.get("recruiter_roles", ())) | set(config.get("lead_roles", ()))
        if not self.roles[guild.id].issubset(assigned):
            raise web.HTTPForbidden(headers=HEADERS)
        return guild, actor, config, settings

    async def work(self, request):
        section = request.match_info["section"]
        guild, actor = await self.guild_request(request)
        store, bot = self.server.store, self.server.bot
        rows = []
        if section == "recruitment":
            await self.recruitment_request(request)
            rows = await asyncio.to_thread(store.recruitment_rows, guild.id)
            fields = ("id", "member", "nick", "status", "created")
        elif section in ("sanctions", "appeals", "promotions"):
            mode, area, right, fields = {
                "sanctions": ("sanctions", "discipline", "remove", ("id", "member", "stamp", "state", "confirmed")),
                "appeals": ("appeal", "discipline", "appeal", ("id", "member", "stamp", "state", "note")),
                "promotions": ("promotions", "promotion", "reviewers", ("id", "member", "rank", "state", "stamp")),
            }[section]
            config = await bot.call("people_config", guild.id, area)
            if not config["enabled"] or not self.roles[guild.id].issubset(config[right]):
                raise web.HTTPForbidden(headers=HEADERS)
            rows = await asyncio.to_thread(store.desktop_personnel_rows, guild.id, mode)
        elif section == "duties":
            config = await bot.call("people_config", guild.id, "promotion")
            duties = {str(config[key]): label for key, label in (("caller", "Коллер"), ("recruiter", "Рекрутер"))
                      if config[key]}
            directory = await asyncio.to_thread(store.directory, guild.id)
            rows = [{"member": row["member"], "nickname": row["nickname"],
                     "duties": " / ".join(duties[key] for key in json.loads(row["roles"]) if key in duties)}
                    for row in directory if row["family"]]
            rows = [row for row in rows if row["duties"]]
            fields = ("member", "nickname", "duties")
        elif section == "statistics":
            now = int(time.time())
            totals = await asyncio.to_thread(store.attendance_summary, guild.id, now-30*86400, now)
            rows = [{"kind": "Капты" if kind == "capt" else "Обычные сборы",
                     **values, "rate": f"{values['rate']:.1%}" if values["rate"] is not None else "—"}
                    for kind, values in totals.items()]
            fields = ("kind", "visits", "eligible", "rate")
        elif section == "finance":
            settings = await bot.call("settings", guild.id)
            if not self.roles[guild.id].issubset(settings.get("finance", {}).get("roles", ())):
                raise web.HTTPForbidden(headers=HEADERS)
            rows = [await asyncio.to_thread(store.finance_overview, guild.id)]
            fields = ("accrued", "paid", "reserved", "unpriced")
        elif section == "publications":
            from .rc12_discord import publication_filter
            config = await bot.call("people_config", guild.id, "publication")
            if not config["enabled"] or not self.roles[guild.id].issubset(config["publish"]):
                raise web.HTTPForbidden(headers=HEADERS)
            member = await guild.fetch_member(actor)
            channels = [channel.id for channel in guild.text_channels if publication_filter(guild, channel, member, config)]
            posts = await asyncio.to_thread(store.publication_history, guild.id, actor, channels=channels)
            rows = [{"title": row["content"]["title"], **row} for row in posts]
            fields = ("id", "title", "channel", "stamp", "state")
        elif section == "journal":
            from .work_journal import work_journal
            settings = await bot.call("settings", guild.id)
            allowed = {"events", "leave", "voice"}
            for area, right in (("discipline", "verify"), ("promotion", "reviewers"), ("publication", "publish")):
                config = await bot.call("people_config", guild.id, area)
                if config["enabled"] and self.roles[guild.id].issubset(config[right]):
                    allowed.add(area)
            if self.roles[guild.id].issubset(settings.get("finance", {}).get("roles", ())):
                allowed.add("finance")
            recruitment = settings.get("recruitment", {})
            if self.roles[guild.id].issubset(set(recruitment.get("recruiter_roles", ())) | set(recruitment.get("lead_roles", ()))):
                allowed.add("recruitment")
            rows = await asyncio.to_thread(work_journal, store, guild.id, allowed, request.query.get("q", "")[:100])
            fields = ("area", "stamp", "actor", "member", "action", "detail")
        else:
            raise web.HTTPNotFound(headers=HEADERS)
        return web.json_response([{key: row[key] for key in fields} for row in rows[:100]], headers=HEADERS)

    async def work_action(self, request):
        guild, actor = await self.guild_request(request)
        bot = self.server.bot
        section = request.match_info["section"]
        record = self.number(request.match_info["record"])
        try:
            body = await request.json()
            if (not isinstance(body, dict) or set(body) != {"action", "reason"}
                    or not isinstance(body["action"], str) or not isinstance(body["reason"], str)
                    or len(body["reason"]) > 550):
                raise ValueError
        except (ValueError, TypeError):
            raise web.HTTPBadRequest(headers=HEADERS) from None
        action, reason = body["action"], body["reason"].strip()
        try:
            if section == "events" and action in ("quiet", "open", "completed", "cancelled"):
                async with bot.event_lock(record):
                    if not await self.authorize(guild.id, actor):
                        raise web.HTTPForbidden(headers=HEADERS)
                    event = await bot.call("event", record, guild.id)
                    if not event or event["state"] != "active":
                        raise ValueError("Мероприятие закрыто или недоступно.")
                    if action == "completed" and event["event_type"] == "capt":
                        raise ValueError("Завершите капт через штатную форму фиксации результата.")
                    if action in ("quiet", "open"):
                        await bot.call("registration_state", record, actor, action)
                    else:
                        if not await bot.call("transition", record, action):
                            raise ValueError("Мероприятие уже закрыто.")
                        await bot.call("audit", guild.id, record, actor,
                                       "Сбор завершён" if action == "completed" else "Мероприятие отменено")
                    bot.queue_card(record)
            elif section == "recruitment" and action in ("accepted", "rejected", "interview", "finish_interview"):
                from .service_discord import process_application

                async def authorize():
                    _, _, config, _ = await self.recruitment_request(request)
                    return config

                async def check_grants(candidate, roles):
                    _, _, _, settings = await self.recruitment_request(request)
                    protected = self.roles[guild.id] | set(settings["access"].get("admin", ())) | set(
                        settings["access"].get("lead", ()))
                    if (candidate.id in (actor, guild.owner_id, await bot.system_owner_id())
                            or any(role.id in protected for role in candidate.roles)
                            or any(role.id in protected or role.permissions.administrator
                                   or role.permissions.manage_roles or role.permissions.manage_guild
                                   or role.permissions.ban_members or role.permissions.kick_members
                                   or role.permissions.manage_channels or role.permissions.manage_webhooks
                                   for role in roles)):
                        raise ValueError("Заявка затрагивает защищённые роли или пользователя.")

                result = await process_application(bot, guild, record, actor, action, reason,
                                                   authorize=authorize, validate_grants=check_grants)
                return web.json_response({"message": result}, headers=HEADERS)
            elif section == "sanctions" and action == "remove":
                await self.discipline_request(request, "remove")
                await bot.call("sanction_remove", guild.id, record, actor, reason)
            elif section == "appeals" and action in ("approve", "reject"):
                await self.discipline_request(request, "appeal")
                await bot.call("sanction_review", guild.id, record, actor, action == "approve", reason, kind="appeal")
            elif section == "promotions" and action == "reject":
                config = await bot.call("people_config", guild.id, "promotion")
                if not config["enabled"] or not self.roles[guild.id].issubset(config["approve"]):
                    raise web.HTTPForbidden(headers=HEADERS)
                await bot.call("promotion_decide", guild.id, record, actor, action, reason)
            else:
                raise web.HTTPBadRequest(headers=HEADERS)
        except ValueError as error:
            return web.json_response({"error": str(error)}, status=409, headers=HEADERS)
        return web.Response(status=204, headers=HEADERS)
