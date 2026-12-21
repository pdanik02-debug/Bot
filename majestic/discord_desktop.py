"""Discord operations shared by Qt and the headless process."""
import asyncio
import logging

import discord

from .bot import missing_permissions
from .desktop_actions import DesktopActions
from .rc12_discord import RC12Actions

LOG = logging.getLogger(__name__)


class DiscordDesktopActions(DesktopActions, RC12Actions):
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
        await self.operator(guild, administrator=True)
        message = await channel.send("Изображение семьи Cramer", file=discord.File(path))
        asset = message.attachments[0]
        return {"url": asset.url, "channel": channel.id, "message": message.id, "attachment": asset.id}

    async def inventory(self):
        bot = self.bot
        if not bot or not bot.is_ready():
            raise ValueError("Discord ещё подключается. Сохранённые настройки доступны локально.")
        guilds = tuple(guild for guild in bot.guilds if not self.test_profile or guild.id == self.test_profile.guild_id)
        limit = asyncio.Semaphore(4)

        async def read_guild(guild):
            await bot.call("remember_guild", guild.id, guild.name)
            available = not guild.unavailable and guild.me is not None
            item = {"id": guild.id, "name": guild.name, "available": available,
                    "channels": [], "voice": [], "roles": []}
            item["log_routes"] = await bot.call("discord_routes",guild.id)
            if not available:
                item["warning"] = f"{guild.name}: данные сервера временно недоступны."
                return item
            cached = [*guild.text_channels, *guild.voice_channels, *guild.stage_channels]
            if any(channel.name == "__hidden__" and channel.permissions_for(guild.me).view_channel for channel in cached):
                try:
                    # Prefer the REST representations when a visible Gateway channel is redacted.
                    cached = await guild.fetch_channels()
                except (discord.HTTPException, OSError):
                    LOG.warning("Не удалось обновить названия каналов сервера %s", guild.id)
            categories = {channel.id: channel.name for channel in (*guild.categories, *cached)
                          if isinstance(channel, discord.CategoryChannel) and channel.name != "__hidden__"}
            text, voice, groups = [], [], {}
            for channel in sorted(cached, key=lambda item: (categories.get(getattr(item, "category_id", None), "").casefold(),
                                                           item.position, item.id)):
                if channel.name == "__hidden__" or not channel.permissions_for(guild.me).view_channel:
                    continue
                if isinstance(channel, discord.TextChannel):
                    problems = missing_permissions(channel)
                    if problems:
                        continue
                    text.append((channel.id, channel.name, not channel.permissions_for(guild.default_role).view_channel, problems))
                elif isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
                    voice.append((channel.id, channel.name))
                groups[channel.id] = categories.get(getattr(channel, "category_id", None), "")
            application = getattr(bot, "application", None)
            owner = guild.get_member(application.owner.id) if application and application.owner else None
            configured_owner = await bot.call("owner_id")
            local_owner = bool(application and application.owner
                               and application.owner.id == (configured_owner or application.owner.id))
            account=getattr(bot,"user",None)
            item.update(owner_access=local_owner,channels=text, voice=voice, channel_groups=groups,
                        organizer_name=owner.display_name if owner else "",
                        organizer_id=owner.id if owner else 0,
                        bot_name=getattr(account,"name",""),
                        bot_avatar=getattr(getattr(account,"display_avatar",None),"url",""),
                        member_joined={member.id: int(member.joined_at.timestamp())
                                       for member in guild.members if member.joined_at},
                        assignable_roles=[role.id for role in guild.roles if role.is_assignable()],
                        roles=[(role.id, role.name) for role in guild.roles if not role.is_default() and not role.is_bot_managed()],
                        role_colors={role.id: str(role.color) for role in guild.roles if role.color.value})
            if await bot.call("guild_enabled", guild.id):
                try:
                    async with limit:
                        await asyncio.wait_for(self.sync_directory(guild), timeout=15)
                except (discord.DiscordException, OSError, ValueError) as error:
                    self.inventory_error(error)
                    item["warning"] = f"{guild.name}: состав не обновлён. Проверьте Server Members Intent и повторите."
            return item

        result = await asyncio.gather(*(read_guild(guild) for guild in guilds))
        if not bot.is_ready():
            raise ValueError("Соединение Discord прервалось во время загрузки.")
        return result

    @staticmethod
    def inventory_error(error):
        LOG.warning("Не удалось обновить состав Discord (%s)", type(error).__name__)
