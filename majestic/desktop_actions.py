"""Discord-side operations requested from the local operator console."""
import time
from types import SimpleNamespace

import discord

from .bot import QUIET, missing_permissions, publish
from .channels import ChannelProblem, configured_text_channel
from .control import tag_lineup, update_panel
from .render import preview_embed, status_text


async def sync_directory(bot, guild):
    settings = await bot.call("settings", guild.id)
    family = set(settings.get("family_roles", []))
    callers = set(settings["access"].get("caller", [])) | {settings["organizer_role"]}
    records = []
    for member in guild.members:
        roles = {role.id for role in member.roles}
        if member.bot or member.pending:
            continue
        in_family = not family or bool(family.intersection(roles))
        is_caller = bool(roles.intersection(callers))
        if in_family or is_caller:
            records.append((member.id, member.display_name, member.top_role.name, member.display_avatar.url,
                            is_caller, in_family))
    await bot.call("update_directory", guild.id, records)
    return sum(record[5] for record in records), sum(record[4] for record in records)


class DesktopActions:
    def resolve_guild(self, guild_id):
        if not self.bot.is_ready():
            raise ValueError("Discord-бот не подключён. Запустите его во вкладке «Подключения».")
        guild = self.bot.get_guild(guild_id)
        if not guild:
            raise ValueError("Выбранный сервер недоступен этому боту. Переключите сервер или пригласите бота.")
        if guild.unavailable:
            raise ValueError("Discord временно не даёт доступ к выбранному серверу. Повторите позже.")
        return guild

    async def operator(self, guild, *, administrator=False, allow_disabled=False):
        application = await self.bot.application_info()
        user = application.owner
        if not user:
            raise ValueError("Не удалось установить владельца приложения Discord.")
        try:
            member = await guild.fetch_member(user.id)
        except discord.HTTPException:
            raise ValueError("Владелец приложения не найден на сервере Discord.") from None
        if allow_disabled and not await self.bot.call("guild_enabled", guild.id):
            settings = await self.bot.call("settings", guild.id)
            admin = set(settings["access"].get("admin", []))
            tier = 3 if member.guild_permissions.manage_guild or admin.intersection(role.id for role in member.roles) else 0
        else:
            tier = await self.bot.tier(SimpleNamespace(guild_id=guild.id, user=member))
        if tier < (3 if administrator else 1):
            raise ValueError("Владельцу приложения нужны соответствующие права в Cramer.")
        return member, tier

    async def toggle_guild(self, guild_id, enabled):
        guild = self.resolve_guild(guild_id)
        operator, _ = await self.operator(guild, administrator=True, allow_disabled=True)
        await self.bot.call("set_guild_enabled", guild_id, enabled, operator.id)
        if enabled:
            await self.sync_directory(guild)
            events = await self.bot.call("events", guild_id)
            self.bot.dirty.update(row["id"] for row in events if row["message"])

    async def manage_trash(self, guild_id, ids, action):
        guild = self.resolve_guild(guild_id)
        operator, _ = await self.operator(guild, administrator=True)
        await self.bot.call("trash_operation", guild_id, ids, operator.id, action)

    async def invitation(self):
        if not self.bot.user:
            raise ValueError("Сначала запустите Discord-бота.")
        permissions = discord.Permissions(view_channel=True, send_messages=True, embed_links=True,
                                          read_message_history=True)
        return discord.utils.oauth_url(self.bot.user.id, permissions=permissions, scopes=("bot", "applications.commands"))

    async def change_caller(self, guild_id, member_id, role_id, add):
        guild = self.resolve_guild(guild_id)
        operator, _ = await self.operator(guild, administrator=True)
        settings = await self.bot.call("settings", guild_id)
        callers = set(settings["access"].get("caller", [])) | {settings["organizer_role"]}
        member = await guild.fetch_member(member_id)
        role = guild.get_role(role_id)
        family = set(settings.get("family_roles", []))
        if member.bot or not role or role.id not in callers or role.managed or role.is_default() or (
                family and not family.intersection(item.id for item in member.roles)):

            raise ValueError("Выберите назначенную роль коллера и участника семьи.")
        if not guild.me.guild_permissions.manage_roles or role >= guild.me.top_role:
            raise ValueError("Боту нужно право «Управлять ролями» и его роль должна быть выше роли коллера.")
        if add:
            await member.add_roles(role, reason="Cramer Helper")
        else:
            await member.remove_roles(role, reason="Cramer Helper")
        await self.bot.call("audit", guild_id, None, operator.id,
                            f"{'Назначен' if add else 'Снят'} коллер · {member.display_name} · {role.name}")
        await self.sync_directory(guild)
        current_ids = {item.id for item in member.roles}
        current_ids = current_ids | {role_id} if add else current_ids - {role_id}
        await self.bot.call("set_directory_caller", guild_id, member.id, bool(current_ids.intersection(callers)))

    async def sync_directory(self, guild):
        if not self.bot.intents.members:
            raise ValueError("В Discord Developer Portal откройте приложение бота → Bot → Privileged Gateway Intents → Server Members Intent, включите и перезапустите бота.")
        if not guild.chunked:
            await guild.chunk()
        if guild.unavailable or not guild.chunked or not self.bot.is_ready():
            raise OSError("Discord отключился во время загрузки состава.")
        return await sync_directory(self.bot, guild)

    async def save_routes(self, guild_id, routes, roles):
        guild = self.resolve_guild(guild_id)
        operator, _ = await self.operator(guild, administrator=True)
        tracked = set().union(*roles.values())
        missing = [str(role) for role in sorted(tracked)
                   if not (item := guild.get_role(role)) or item.is_default()]
        if missing:
            raise ValueError("Выбранные роли больше недоступны в Discord: " + ", ".join(missing) +
                             ". Снимите недействительные привязки.")
        if not routes.get("public") or not routes.get("control"):
            raise ValueError("Выберите канал публикации и закрытый канал коллеров.")
        for key, identifier in routes.items():
            if not identifier:
                continue
            channel = guild.get_channel(identifier)
            types = (discord.VoiceChannel, discord.StageChannel) if key == "voice" else (discord.TextChannel,)
            if not isinstance(channel, types):
                raise ValueError(f"Канал {identifier} отсутствует на выбранном сервере или имеет неподходящий тип.")
        prior = await self.bot.call("settings", guild_id)
        access = {key: values for key,values in roles.items() if key != "family"}
        import sqlite3
        try:
            await self.bot.call("update_settings", guild_id, channels=routes, access=access,
                                family_roles=roles["family"], organizer_role=0)
            saved = await self.bot.call("settings", guild_id)
        except sqlite3.Error as error:
            raise ValueError(f"SQLite не удалось сохранить настройки: {error}") from None
        if saved["channels"] != routes or saved["access"] != access or saved["family_roles"] != roles["family"]:
            raise ValueError("Записанные привязки не совпали с выбранными. Повторите сохранение.")
        warnings = []
        try:
            await self.bot.call("audit", guild_id, None, operator.id,
                                f"Настроены каналы и права · {prior['channels']} → {routes}; {prior['access']} → {access}")
        except sqlite3.Error:
            warnings.append("Запись в журнал действий недоступна.")
        try:
            import asyncio
            counts = await asyncio.wait_for(self.sync_directory(guild), timeout=20)
        except (discord.DiscordException, OSError, ValueError, sqlite3.Error) as error:
            counts = None
            reason = ("Discord не прислал список участников вовремя." if isinstance(error, TimeoutError)
                      else str(error) if isinstance(error, (OSError, ValueError, sqlite3.Error))
                      else type(error).__name__)
            warnings.append(f"Состав не обновлён: {reason}")
        return {"channels": saved["channels"], "counts": counts, "warnings": warnings}

    async def check_routes(self, guild_id, routes, choices=None):
        guild = self.resolve_guild(guild_id)
        warnings = []
        settings = await self.bot.call("settings", guild_id)
        access = choices if choices is not None else settings["access"]
        leaders = set().union(*(access.get(key, []) for key in ("caller", "lead", "admin")))
        if choices is None:
            leaders.discard(0)
            if settings["organizer_role"]:
                leaders.add(settings["organizer_role"])
        players = set(choices["family"] if choices is not None else settings.get("family_roles", []))
        purposes = {"public": "Публикация сборов", "control": "Управление сборами", "voice": "Голосовой канал",
                    "history": "История", "stats": "Статистика", "audit": "Журнал"}
        for key, value in routes.items():
            if not value:
                continue
            channel = guild.get_channel(value)
            prefix = f"{purposes[key]} · #{channel.name if channel else value}"
            if key == "voice":
                if not isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
                    warnings.append(f"{prefix}: голосовой канал не найден.")
                elif not channel.permissions_for(guild.me).view_channel:
                    warnings.append(f"{prefix}: боту нужно право «Просмотр канала».")
                continue
            try:
                channel = await configured_text_channel(self.bot, guild, value, key)
            except ChannelProblem as error:
                warnings.append(f"{prefix}: {error}")
                continue
            if key == "control":
                for role_id in sorted(leaders):
                    role = guild.get_role(role_id)
                    if role and not channel.permissions_for(role).view_channel:
                        warnings.append(f"{prefix}: роль «{role.name}» не видит канал.")
                visible = channel.permissions_for(guild.default_role).view_channel or any(
                    not member.bot and not member.guild_permissions.manage_guild
                    and (not players or players.intersection(r.id for r in member.roles))
                    and not leaders.intersection(r.id for r in member.roles)
                    and channel.permissions_for(member).view_channel for member in guild.members)
                if visible:
                    warnings.append(f"{prefix}: канал виден обычным игрокам.")
        return warnings

    async def publish_control(self, guild_id):
        guild = self.resolve_guild(guild_id)
        await self.operator(guild, administrator=True)
        settings = await self.bot.call("settings", guild_id)
        issues = await self.check_routes(guild_id, {"control": settings["channels"].get("control")})
        if issues:
            raise ChannelProblem("\n".join(issues))
        async with self.bot.event_lock(("panel", guild_id)):
            await update_panel(self.bot, guild, install=True)

    async def test_embed(self, guild_id, channel_id, kind, style):
        guild = self.resolve_guild(guild_id)
        await self.operator(guild, administrator=True)
        channel = guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel) or missing_permissions(channel):
            raise ValueError("Проверьте права бота в выбранном канале.")
        if style.get("local_images"):
            await self.bot.resolve_local_images(guild_id, style)
        status = status_text(style, kind)
        await channel.send("Предпросмотр оформления Cramer" + (f"\n{status}" if status else ""),
                           embed=preview_embed(kind, style), allowed_mentions=QUIET)

    async def desktop_event(self, guild_id, fields, number=None):
        bot = self.bot
        guild = self.resolve_guild(guild_id)
        member, tier = await self.operator(guild)
        settings = await bot.call("settings", guild_id)
        channel = None
        if not number:
            channel = await configured_text_channel(bot, guild, settings["channels"].get("public"), "public")
        if fields["voice"] and not isinstance(guild.get_channel(fields["voice"]),
                                               (discord.VoiceChannel, discord.StageChannel)):
            raise ValueError("Выбранный голосовой канал недоступен.")
        data = {key: fields[key] for key in ("title", "description", "starts", "place", "kind", "mandatory")}
        config = {key: fields[key] for key in ("capacity", "roles", "priority_slots", "priority_roles",
                  "voice", "check_before", "check_after", "voice_minutes")}
        config["extras"] = {key: fields[key] for key in ("reserve_limit", "intervals", "embed_color", "image")}
        config["closes"] = None if fields["close_before"] < 0 else fields["starts"] - 60*fields["close_before"]
        if not number:
            if config["closes"] is not None and config["closes"] <= time.time():
                raise ValueError("Закрытие записи должно быть в будущем.")
            if not guild.chunked:
                await guild.chunk()
            restrictions = [set(value) for value in (fields["roles"], settings.get("family_roles", [])) if value]
            members = [(item.id, item.display_name) for item in guild.members
                       if not item.bot and not item.pending
                       and all(roles.intersection(role.id for role in item.roles) for roles in restrictions)]
            number = await bot.call("create", guild=guild_id, channel=channel.id, organizer=member.id,
                                    role=fields["role"], emergency=fields["emergency"], members=members, **data)
            await bot.call("set_registration", number, member.id, **config)
            await bot.call("audit", guild_id, number, member.id, "Создан сбор из Windows")
            try:
                await publish(bot, number, channel, guild.get_role(fields["role"]), settings)
            except discord.HTTPException:
                raise ValueError(f"Сбор №{number} сохранён. Восстановите публикацию командой /опубликовать_сбор.") from None
        else:
            async with bot.event_lock(number):
                event = await bot.call("event", number, guild_id)
                if not event or tier < 2 and event["organizer"] != member.id:
                    raise ValueError("Доступны только свои сборы.")
                if not await bot.call("edit", number, **data):
                    raise ValueError("Сбор уже закрыт.")
                await bot.call("set_registration", number, member.id, **config, confirm=True)
                await bot.call("event_options", number, fields["role"], fields["emergency"])
                await bot.call("audit", guild_id, number, member.id, "Изменён сбор из Windows")
                bot.dirty.add(number)
        return number

    async def desktop_action(self, number, key):
        bot = self.bot
        event = await bot.call("event", number)
        guild = self.resolve_guild(event["guild"])
        member, tier = await self.operator(guild, administrator=key == "hide")
        if tier < 2 and event["organizer"] != member.id:
            raise ValueError("Доступны только свои сборы.")
        async with bot.event_lock(number):
            if key == "hide":
                await bot.call("hide_event", number, member.id)
                return
            if key in ("tag", "quiet", "open"):
                if await bot.call("registration_state", number, member.id, key) and key == "tag":
                    await tag_lineup(bot, event)
            elif key.startswith("kick:"):
                await bot.call("leave", number, int(key.split(":")[1]), member.id)
            elif key.startswith("attendance:"):
                _, player, present = key.split(":")
                await bot.call("confirm", number, int(player), member.id, None if present == "?" else present == "1")
                await bot.call("audit", guild.id, number, member.id, "Скорректирован учёт участия в сборе")
            elif await bot.call("transition", number, key):
                await bot.call("audit", guild.id, number, member.id,
                               "Сбор завершён" if key == "completed" else "Сбор отменён")
            bot.dirty.add(number)
