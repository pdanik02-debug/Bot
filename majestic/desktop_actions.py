"""Discord-side operations requested from the local operator console."""
import time
from types import SimpleNamespace

import discord

from .bot import QUIET, missing_permissions, publish
from .control import tag_lineup, update_panel
from .render import event_embed, example


async def sync_directory(bot, guild):
    settings = await bot.call("settings", guild.id)
    family = set(settings.get("family_roles", []))
    callers = set(settings["access"].get("caller", [])) | {settings["organizer_role"]}
    records = []
    for member in guild.members:
        roles = {role.id for role in member.roles}
        if member.bot or member.pending or family and not family.intersection(roles):
            continue
        records.append((member.id, member.display_name, member.top_role.name, member.display_avatar.url,
                        bool(roles.intersection(callers))))
    await bot.call("update_directory", guild.id, records)


class DesktopActions:
    def resolve_guild(self, guild_id):
        guild = self.bot.get_guild(guild_id)
        if not guild or not self.bot.is_ready():
            raise ValueError("Сервер Discord сейчас недоступен.")
        return guild

    async def operator(self, guild, *, administrator=False):
        application = await self.bot.application_info()
        user = application.owner
        if not user:
            raise ValueError("Не удалось установить владельца приложения Discord.")
        try:
            member = await guild.fetch_member(user.id)
        except discord.HTTPException:
            raise ValueError("Владелец приложения не найден на сервере Discord.") from None
        tier = await self.bot.tier(SimpleNamespace(guild_id=guild.id, user=member))
        if tier < (3 if administrator else 1):
            raise ValueError("Владельцу приложения нужны соответствующие права в Garpi.")
        return member, tier

    async def sync_directory(self, guild):
        if not guild.chunked:
            await guild.chunk()
        await sync_directory(self.bot, guild)

    async def check_routes(self, guild_id, routes):
        guild = self.resolve_guild(guild_id)
        warnings = []
        settings = await self.bot.call("settings", guild_id)
        leaders = set(settings["access"].get("caller", []) + settings["access"].get("lead", [])
                      + settings["access"].get("admin", [])) | {settings["organizer_role"]}
        players = set(settings.get("family_roles", []))
        for key, value in routes.items():
            if not value:
                continue
            channel = guild.get_channel(value)
            if key == "voice":
                if not isinstance(channel, (discord.VoiceChannel, discord.StageChannel)) or not channel.permissions_for(guild.me).view_channel:
                    warnings.append("Голосовой канал недоступен боту.")
                continue
            if not isinstance(channel, discord.TextChannel):
                warnings.append("Выбранный текстовый канал недоступен.")
                continue
            missing = missing_permissions(channel)
            if missing:
                warnings.append(f"#{channel.name}: {', '.join(missing)}.")
            if key != "public":
                visible = channel.permissions_for(guild.default_role).view_channel
                visible |= any(not member.bot and not member.guild_permissions.manage_guild
                               and (not players or players.intersection(r.id for r in member.roles))
                               and not leaders.intersection(r.id for r in member.roles)
                               and channel.permissions_for(member).view_channel
                               for member in guild.members)
                if visible:
                    warnings.append(f"#{channel.name}: закрытый канал виден обычным игрокам.")
        return warnings

    async def publish_control(self, guild_id):
        guild = self.resolve_guild(guild_id)
        await self.operator(guild, administrator=True)
        async with self.bot.event_lock(("panel", guild_id)):
            await update_panel(self.bot, guild, install=True)

    async def test_embed(self, guild_id, channel_id, style):
        guild = self.resolve_guild(guild_id)
        await self.operator(guild, administrator=True)
        channel = guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel) or missing_permissions(channel):
            raise ValueError("Проверьте права бота в выбранном канале.")
        await channel.send("Предпросмотр оформления Garpi", embed=event_embed(*example(), style),
                           allowed_mentions=QUIET)

    async def desktop_event(self, guild_id, fields, number=None):
        bot = self.bot
        guild = self.resolve_guild(guild_id)
        member, tier = await self.operator(guild)
        settings = await bot.call("settings", guild_id)
        channel = guild.get_channel(settings["channels"].get("public", 0))
        if not number and (not isinstance(channel, discord.TextChannel) or missing_permissions(channel)):
            raise ValueError("Сначала настройте доступный публичный канал.")
        if fields["voice"] and not isinstance(guild.get_channel(fields["voice"]),
                                               (discord.VoiceChannel, discord.StageChannel)):
            raise ValueError("Выбранный голосовой канал недоступен.")
        data = {key: fields[key] for key in ("title", "description", "starts", "place", "kind", "mandatory")}
        config = {key: fields[key] for key in ("capacity", "roles", "priority_slots", "priority_roles",
                  "voice", "check_before", "check_after", "voice_minutes")}
        config["extras"] = {key: fields[key] for key in ("reserve_limit", "intervals", "embed_color", "image")}
        config["closes"] = fields["starts"] - 60*fields["close_before"]
        if not number:
            if config["closes"] <= time.time():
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
                await bot.call("confirm", number, int(player), member.id, present == "1")
                await bot.call("audit", guild.id, number, member.id, "Исправлена фактическая явка")
            elif await bot.call("transition", number, key):
                await bot.call("audit", guild.id, number, member.id,
                               "Сбор завершён" if key == "completed" else "Сбор отменён")
            bot.dirty.add(number)
