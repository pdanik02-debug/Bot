import asyncio
import logging
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .store import parse_date

LOG = logging.getLogger(__name__)
THEMES = {"Красный": 0xD93446}
STATUS = {"yes": "Буду", "no": "Не буду", "late": "Опоздаю", None: "Без ответа"}
STATES = {"active": "Открыт", "cancelled": "Отменён", "completed": "Завершён"}
QUIET = discord.AllowedMentions.none()


class EventView(discord.ui.View):
    def __init__(self, bot, event, kind="public", style=None):
        super().__init__(timeout=None)
        from .render import button_specs, defaults
        self.bot = bot
        self.event = event
        for action, label, color, emoji in button_specs(kind, style or defaults(kind)):
            button = discord.ui.Button(label=label, style=discord.ButtonStyle(color), emoji=emoji,
                                       custom_id=f"garpi:{event}:{action}")

            async def callback(interaction, action=action):
                await interaction.response.defer(ephemeral=True, thinking=True)
                try:
                    message = await bot.player_action(interaction.guild, event, interaction.user, action)
                except ValueError as exc:
                    message = str(exc)
                await feedback(interaction, message)

            button.callback = callback
            self.add_item(button)

    async def on_error(self, interaction, error, item):
        LOG.error("Ошибка кнопки сбора №%s (%s)", self.event, type(error).__name__)
        await feedback(interaction, "Не удалось обработать действие. Повторите попытку.")


async def feedback(interaction, message):
    send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
    await send(message, ephemeral=True, allowed_mentions=QUIET)


class FamilyBot(commands.Bot):
    def __init__(self, store, state=lambda _: None):
        intents = discord.Intents(guilds=True, members=True, voice_states=True)
        super().__init__(command_prefix=commands.when_mentioned, intents=intents, allowed_mentions=QUIET)
        self.store = store
        self.set_state = state
        self.locks = {}
        self.dirty = set()
        self.telegram = None
        self.voice_seen = {}
        self.tree.interaction_check = self.check_app_guild
        register(self)
        from .control import register_control
        register_control(self)

    async def check_app_guild(self, interaction):
        if interaction.guild_id and await self.call("guild_enabled", interaction.guild_id):
            return True
        await feedback(interaction, "Этот сервер отключён в Cramer Helper.")
        return False

    async def require_guild(self, guild_id):
        if not await self.call("guild_enabled", guild_id):
            raise ValueError("Этот сервер отключён в Cramer Helper.")

    def event_lock(self, event):
        return self.locks.setdefault(event, asyncio.Lock())

    async def call(self, method, *args, **kwargs):
        return await asyncio.to_thread(getattr(self.store, method), *args, **kwargs)

    async def setup_hook(self):
        for event in await self.call("events"):
            if event["message"]:
                self.add_view(EventView(self, event["id"]), message_id=event["message"])
                self.dirty.add(event["id"])
        from .control import ControlView
        self.add_view(ControlView(self))
        self.reminders.start()

    async def on_voice_state_update(self, member, before, after):
        if before.channel != after.channel:
            for key in list(self.voice_seen):
                if key[1] == member.id:
                    self.voice_seen.pop(key, None)

    async def on_guild_join(self, guild):
        await self.call("remember_guild", guild.id, guild.name)
        self.set_state("Подключён")

    async def on_guild_remove(self, guild):
        self.set_state("Подключён")

    async def on_member_join(self, member):
        self.set_state("Подключён")

    async def on_member_remove(self, member):
        self.set_state("Подключён")

    async def on_member_update(self, before, after):
        if before.roles != after.roles or before.display_name != after.display_name:
            self.set_state("Подключён")

    async def on_guild_channel_create(self, channel):
        self.set_state("Подключён")

    async def on_guild_channel_update(self, before, after):
        self.set_state("Подключён")

    async def on_guild_channel_delete(self, channel):
        self.set_state("Подключён")

    async def on_guild_role_create(self, role):
        self.set_state("Подключён")

    async def on_guild_role_update(self, before, after):
        self.set_state("Подключён")

    async def on_guild_role_delete(self, role):
        self.set_state("Подключён")

    async def on_ready(self):
        self.set_state("Подключён")
        for guild in self.guilds:
            await self.call("remember_guild", guild.id, guild.name)
            if not await self.call("guild_enabled", guild.id):
                continue
            await self.call("sync_members", guild.id, [(m.id, m.display_name) for m in guild.members if not m.bot])
        try:
            await self.tree.sync()
            LOG.info("Команды Discord синхронизированы")
        except discord.HTTPException:
            LOG.warning("Не удалось синхронизировать команды Discord")

    async def on_resumed(self):
        self.set_state("Подключён")

    async def on_disconnect(self):
        self.voice_seen.clear()
        self.set_state("Переподключение")

    async def close(self):
        self.reminders.cancel()
        await super().close()

    async def checked_event(self, interaction, number, *, manage=False):
        if interaction.guild_id is None:
            raise ValueError("Действие доступно только на сервере.")
        await self.require_guild(interaction.guild_id)
        event = await self.call("event", number, interaction.guild_id)
        if not event:
            raise ValueError("Сбор не найден на этом сервере.")
        if manage:
            if await self.tier(interaction) >= 2:
                return event
            if not (await self.tier(interaction) >= 1 and interaction.user.id == event["organizer"]
                    or await self.call("manager", number, interaction.user.id)):
                raise ValueError("У вас нет полномочий для управления этим сбором.")
        return event

    async def tier(self, interaction):
        await self.require_guild(interaction.guild_id)
        settings = await self.call("settings", interaction.guild_id)
        roles = {role.id for role in interaction.user.roles}
        access = settings["access"]
        if interaction.user.guild_permissions.manage_guild or roles.intersection(access.get("admin", [])):
            return 3
        if roles.intersection(access.get("lead", [])):
            return 2
        if roles.intersection(access.get("caller", []) + [settings["organizer_role"]]):
            return 1
        return 0

    async def can_manage(self, interaction, organizer=None):
        tier = await self.tier(interaction)
        return tier >= 2 or tier == 1 and (organizer is None or organizer == interaction.user.id)

    async def player_action(self, guild, number, member, action):
        if not guild or not await self.call("guild_enabled", guild.id) or not await self.call("event", number, guild.id):
            raise ValueError("Сбор не найден на этом сервере.")
        if member.bot or member.pending:
            raise ValueError("Регистрация доступна участникам сервера.")
        async with self.event_lock(number):
            settings = await self.call("settings", guild.id)
            family = settings.get("family_roles", [])
            if family and action != "leave" and not {role.id for role in member.roles}.intersection(family):
                raise ValueError("Требуется роль участника семьи.")
            if action == "join":
                reserve = await self.call("signup", number, member.id, member.display_name,
                                          {role.id for role in member.roles})
                message = "Вы в резерве." if reserve else "Вы в основном составе."
            elif action == "leave":
                left = await self.call("leave", number, member.id)
                message = "Вы покинули сбор." if left else "Вы не записаны на этот сбор."
            elif action == "check":
                checked = await self.call("checkin", number, member.id)
                message = "Отметка сохранена." if checked else "Вы уже отметились."
            else:
                raise ValueError("Неизвестное действие.")
            try:
                await self.refresh(number)
            except (discord.HTTPException, OSError):
                LOG.warning("Карточка сбора №%s ожидает обновления", number)
        return message

    async def presentation(self, event):
        from .render import event_embed, event_kind, guild_style, status_text
        settings = await self.call("settings", event["guild"])
        config = await self.call("registration", event["id"])
        kind = event_kind(event, config)
        players = await self.call("event_detail" if kind == "completed" else "lineup", event["id"])
        style = guild_style(settings, kind)
        if style.get("assets"):
            await self.resolve_assets(style)
        if style.get("local_images"):
            await self.resolve_local_images(event["guild"], style)
        view = EventView(self, event["id"], kind, style) if event["state"] == "active" else None
        return {"embed": event_embed(event, config, [dict(row) for row in players], style),
                "view": view, "content": status_text(style, kind)}

    async def embed(self, event):
        return (await self.presentation(event))["embed"]

    async def resolve_local_images(self, guild, style):
        from pathlib import Path
        settings = await self.call("settings", guild)
        channel_id = settings["channels"].get("control")
        if not channel_id:
            return
        for name, filename in style["local_images"].items():
            if Path(filename).name != filename:
                continue
            path = Path(self.store.path).parent / "design-images" / filename
            if not path.is_file():
                continue
            async with self.event_lock(("design-images", guild)):
                latest = await self.call("settings", guild)
                uploaded = latest.get("design_uploads", {})
                asset = uploaded.get(filename)
                if not asset:
                    try:
                        channel = await self.channel(channel_id)
                        if not isinstance(channel, discord.TextChannel) or channel.permissions_for(channel.guild.default_role).view_channel:
                            continue
                        image = discord.File(path)
                        try:
                            message = await channel.send("Изображение для оформления Cramer Helper", file=image,
                                                         allowed_mentions=QUIET)
                        finally:
                            image.close()
                        item = message.attachments[0]
                        asset = {"channel": channel_id, "message": message.id, "attachment": item.id, "url": item.url}
                        await self.call("update_settings", guild, design_uploads=uploaded | {filename: asset})
                    except (discord.HTTPException, OSError):
                        LOG.warning("Изображение оформления недоступно для сервера %s", guild)
                        continue
                style.setdefault("assets", {})[name] = asset
                style[name] = asset["url"]
        if style.get("assets"):
            await self.resolve_assets(style)

    async def resolve_assets(self, style):
        from urllib.parse import parse_qs, urlsplit

        for key, asset in style["assets"].items():
            url = asset["url"]
            cached = getattr(self, "asset_urls", None)
            if cached is None:
                cached = self.asset_urls = {}
            identity = asset["attachment"]
            url = cached.get(identity, url)
            try:
                expiry = int(parse_qs(urlsplit(url).query).get("ex", ["0"])[0], 16)
                if expiry - time.time() < 3600:
                    channel = await self.channel(asset["channel"])
                    msg = await channel.fetch_message(asset["message"])
                    url = next(item.url for item in msg.attachments if item.id == identity)
                    cached[identity] = url
            except (discord.HTTPException, StopIteration, ValueError):
                pass
            style[key] = url

    async def refresh_pages(self, event, channel):
        from .render import guild_style, overflow_texts
        known = await self.call("event_pages", event["id"])
        from .render import event_kind
        config = await self.call("registration", event["id"])
        kind = event_kind(event, config)
        players = await self.call("event_detail" if kind == "completed" else "lineup", event["id"])
        settings = await self.call("settings", event["guild"])
        style = guild_style(settings, kind)
        players = [dict(row) for row in players if row["reserved"] or "players" in style["fields"]]
        texts = list(overflow_texts(event["id"], players, "reserve" in style["fields"], style["format"],
                                   event=event, style=style if kind == "completed" else None))
        for page, text in enumerate(texts, 1):
            if page in known:
                message = channel.get_partial_message(known[page])
                try:
                    await message.edit(content=text, allowed_mentions=QUIET)
                    continue
                except discord.NotFound:
                    pass
            message = await channel.send(text, allowed_mentions=QUIET)
            await self.call("event_pages", event["id"], page, message.id)
        for page, message_id in known.items():
            if page > len(texts):
                try:
                    message = channel.get_partial_message(message_id)
                    if event["state"] != "active":
                        await message.edit(content=f"Сбор №{event['id']:03d} · итог в исходной карточке.",
                                           allowed_mentions=QUIET)
                        continue
                    await message.delete()
                except discord.NotFound:
                    pass
                await self.call("event_pages", event["id"], page)

    async def channel(self, channel_id):
        return self.get_channel(channel_id) or await self.fetch_channel(channel_id)

    async def refresh(self, number):
        self.dirty.add(number)
        event = await self.call("event", number)
        if not event or not await self.call("guild_enabled", event["guild"]):
            self.dirty.discard(number)
            return
        if event["message"]:
            channel = await self.channel(event["channel"])
            message = channel.get_partial_message(event["message"])
            await message.edit(**await self.presentation(event), allowed_mentions=QUIET)
            await self.refresh_pages(event, channel)
        self.dirty.discard(number)
        if self.telegram:
            await self.telegram.refresh(event)

    @tasks.loop(seconds=15, reconnect=True)
    async def reminders(self):
        now = int(time.time())
        self.dirty.update(await self.call("auto_close", now))
        from .control import maintenance
        await maintenance(self, now)
        pending = await asyncio.to_thread(lambda: list(self.store.pending(now)))
        for event, slot in pending:
            number = event["id"]
            try:
                async with self.event_lock(number):
                    if not await self.call("guild_enabled", event["guild"]) or not await self.call("claim", number, event["revision"], slot, now):
                        continue
                    channel = await self.channel(event["channel"])
                    settings = await self.call("settings", event["guild"])
                    role = channel.guild.get_role(event["role"])
                    ping = (not settings["test"] and not event["emergency"]
                            and await self.call("emergency_allowed", event["guild"], now))
                    mention = self.role_mention(channel, role, ping)
                    when = f"Начало через {slot} мин." if slot else "Сбор начинается."
                    if self.telegram:
                        await self.call("notify", number, f"start:{slot}", discord_sent=True)
                    from .render import guild_style, notice_embed
                    link = f"https://discord.com/channels/{event['guild']}/{event['channel']}/{event['message']}"
                    style = guild_style(settings, "reminder")
                    if style.get("local_images"):
                        await self.resolve_local_images(event["guild"], style)
                    await channel.send(mention or None, embed=notice_embed(style,
                                       event, f"{when}\n[Открыть сбор]({link})"),
                                       allowed_mentions=discord.AllowedMentions(roles=[role] if mention else False))
            except (discord.HTTPException, OSError, ValueError):
                LOG.warning("Не удалось доставить напоминание для сбора №%s", number)
        for number in list(self.dirty):
            try:
                async with self.event_lock(number):
                    await self.refresh(number)
            except discord.NotFound:
                self.dirty.discard(number)
                LOG.warning("Сообщение сбора №%s недоступно", number)
            except (discord.HTTPException, OSError):
                LOG.warning("Повтор обновления сбора №%s отложен", number)

    @reminders.before_loop
    async def wait_for_discord(self):
        await self.wait_until_ready()

    @staticmethod
    def role_mention(channel, role, enabled):
        return role.mention if enabled and role and not role.is_default() and (
            role.mentionable or channel.permissions_for(channel.guild.me).mention_everyone) else ""


def register(bot):
    tree = bot.tree

    @tree.error
    async def on_error(interaction, error):
        original = getattr(error, "original", error)
        if isinstance(original, ValueError):
            message = str(original)
        elif isinstance(original, discord.Forbidden):
            message = "Discord отклонил действие. Проверьте права бота в канале."
        else:
            LOG.error("Ошибка команды Discord (%s)", type(original).__name__)
            message = "Не удалось выполнить команду. Подробности в журнале работы."
        await feedback(interaction, message)

    @tree.command(name="сбор", description="Создать и опубликовать сбор")
    @app_commands.guild_only()
    async def create(interaction: discord.Interaction, название: str, описание: str,
                     время: str, место: str, тип: str, обязательный: bool,
                     роль: discord.Role, канал: discord.TextChannel | None = None,
                     организатор: discord.Member | None = None, экстренный: bool = False, мест: app_commands.Range[int, 1, 500] = 30):
        await interaction.response.defer(ephemeral=True, thinking=True)
        if not await bot.can_manage(interaction):
            raise ValueError("Создавать сборы могут организаторы и администраторы.")
        organizer = организатор or interaction.user
        if organizer.id != interaction.user.id and not interaction.user.guild_permissions.manage_guild:
            raise ValueError("Назначать другого организатора может администратор.")
        if роль.is_default() or роль.managed:
            raise ValueError("Выберите обычную роль участников.")
        settings = await bot.call("settings", interaction.guild_id)
        public = settings["channels"].get("public")
        if public:
            канал = interaction.guild.get_channel(public)
        if not isinstance(канал, discord.TextChannel):
            raise ValueError("Настройте публичный канал или укажите канал в команде.")
        missing = missing_permissions(канал)
        if missing:
            raise ValueError("В выбранном канале не хватает прав бота · " + ", ".join(missing))
        settings = await bot.call("settings", interaction.guild_id)
        if not settings["test"] and not bot.role_mention(канал, роль, True):
            raise ValueError("Выбранная роль недоступна для упоминаний. Проверьте настройки роли.")
        try:
            starts = parse_date(время, settings["zone"])
        except ValueError as exc:
            raise ValueError("Введите корректные дату и время в формате ДД.ММ.ГГГГ ЧЧ:ММ.") from exc
        if not interaction.guild.chunked:
            await interaction.guild.chunk()
        number = await bot.call("create", guild=interaction.guild_id, channel=канал.id, organizer=organizer.id,
                                role=роль.id, title=название, description=описание, starts=starts,
                                place=место, kind=тип, mandatory=обязательный, emergency=экстренный,
                                members=[(m.id, m.display_name) for m in роль.members if not m.bot])
        await bot.call("set_registration", number, organizer.id, capacity=мест)
        await bot.call("audit", interaction.guild_id, number, interaction.user.id, "Создан сбор")
        try:
            await publish(bot, number, канал, роль, settings)
        except (discord.HTTPException, OSError):
            LOG.warning("Публикация сбора №%s завершилась ошибкой", number)
            await feedback(interaction, f"Сбор №{number} сохранён. Проверьте канал. "
                           "Если сообщения нет, используйте /опубликовать_сбор.")
            return
        await feedback(interaction, f"Сбор №{number} опубликован в {канал.mention}.")

    @tree.command(name="опубликовать_сбор", description="Восстановить публикацию сохранённого сбора")
    @app_commands.guild_only()
    async def republish(interaction: discord.Interaction, номер: int):
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with bot.event_lock(номер):
            event = await bot.checked_event(interaction, номер, manage=True)
            if event["message"] or event["state"] != "active":
                raise ValueError("Сбор уже опубликован или закрыт.")
            channel = await bot.channel(event["channel"])
            # Adopt a recent message if delivery succeeded before the local write.
            markers = {f"garpi:{номер}:join", f"mfc:{номер}:yes"}
            async for message in channel.history(limit=100):
                if message.author.id == bot.user.id and any(
                    getattr(component, "custom_id", None) in markers
                    for row in message.components for component in row.children
                ):
                    await bot.call("message", номер, message.id)
                    await bot.refresh(номер)
                    break
            else:
                settings = await bot.call("settings", interaction.guild_id)
                await publish(bot, номер, channel, channel.guild.get_role(event["role"]), settings, quiet=True)
        await feedback(interaction, f"Публикация сбора №{номер} восстановлена.")

    @tree.command(name="сборы", description="Показать предстоящие сборы")
    @app_commands.guild_only()
    async def upcoming(interaction: discord.Interaction):
        rows = await bot.call("events", interaction.guild_id, True)
        lines = [f"№{row['id']} · {discord.utils.escape_markdown(row['title'])} · <t:{row['starts']}:f>"
                 for row in rows if row["starts"] >= time.time()]
        if not lines:
            await feedback(interaction, "Предстоящих сборов нет.")
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        for first in range(0, min(len(lines), 30), 6):
            await feedback(interaction, "\n".join(lines[first:first + 6]))

    @tree.command(name="изменить_сбор", description="Изменить сведения о сборе или перенести его")
    @app_commands.guild_only()
    async def edit(interaction: discord.Interaction, номер: int, название: str | None = None,
                   описание: str | None = None, время: str | None = None,
                   место: str | None = None, тип: str | None = None, обязательный: bool | None = None):
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with bot.event_lock(номер):
            row = await bot.checked_event(interaction, номер, manage=True)
            settings = await bot.call("settings", interaction.guild_id)
            try:
                starts = parse_date(время, settings["zone"]) if время else row["starts"]
            except ValueError as exc:
                raise ValueError("Введите корректные дату и время в формате ДД.ММ.ГГГГ ЧЧ:ММ.") from exc
            result = await bot.call("edit", номер, название if название is not None else row["title"],
                                    описание if описание is not None else row["description"], starts,
                                    место if место is not None else row["place"],
                                    тип if тип is not None else row["kind"], обязательный)
            if not result:
                raise ValueError("Изменять можно только открытый сбор.")
            await bot.call("audit", interaction.guild_id, номер, interaction.user.id, "Изменён сбор")
            await refresh_after_write(bot, interaction, номер)

    @tree.command(name="закрыть_сбор", description="Отменить или завершить сбор")
    @app_commands.guild_only()
    @app_commands.choices(действие=[app_commands.Choice(name="Отменить", value="cancelled"),
                                     app_commands.Choice(name="Завершить", value="completed")])
    async def close_event(interaction: discord.Interaction, номер: int, действие: discord.app_commands.Choice[str]):
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with bot.event_lock(номер):
            event = await bot.checked_event(interaction, номер, manage=True)
            if not await bot.can_manage(interaction, event["organizer"]):
                raise ValueError("Завершить или отменить сбор может его коллер или руководство.")
            if not await bot.call("transition", номер, действие.value):
                raise ValueError("Сбор уже закрыт.")
            await bot.call("audit", interaction.guild_id, номер, interaction.user.id, STATES[действие.value])
            await refresh_after_write(bot, interaction, номер)

    @tree.command(name="присутствие", description="Скорректировать учёт участия в сборе")
    @app_commands.guild_only()
    async def attendance(interaction: discord.Interaction, номер: int, участник: discord.Member, присутствовал: bool = True):
        event = await bot.checked_event(interaction, номер, manage=True)
        if not await bot.can_manage(interaction, event["organizer"]):
            raise ValueError("Корректировать посещаемость может коллер этого сбора или руководство.")
        await bot.call("confirm", номер, участник.id, interaction.user.id, присутствовал)
        bot.dirty.add(номер)
        await bot.call("audit", interaction.guild_id, номер, interaction.user.id, "Скорректирована явка")
        await feedback(interaction, "Присутствие подтверждено.")

    @tree.command(name="статистика", description="Общие или индивидуальные итоги сборов")
    @app_commands.guild_only()
    async def statistics(interaction: discord.Interaction, участник: discord.Member | None = None,
                         дней: app_commands.Range[int, 1, 365] | None = None):
        if await bot.tier(interaction) == 0:
            участник = interaction.user
        from .workspace import attendance_rate, percentage
        card = discord.Embed(title="Статистика завершённых сборов", color=THEMES["Красный"])
        if участник:
            report = await bot.call("report", interaction.guild_id, дней, участник.id)
            rows = [row for row in report if row["state"] == "completed" and row["eligible"]]
            count = sum(row["present"] for row in rows)
            rate = count / len(rows) if rows else None
        else:
            report = await bot.call("analytics", interaction.guild_id,
                                    int(time.time())-дней*86400 if дней else None, int(time.time()))
            rows = [row for row in report if row["state"] == "completed"]
            count = sum(row["present"] for row in rows)
            rate = attendance_rate(rows)
        for label, value in (("Завершено", len(rows)), ("Посещений", count), ("Посещаемость", percentage(rate))):
            card.add_field(name=label, value=str(value))
        await interaction.response.send_message(embed=card, ephemeral=True)

    @tree.command(name="настройки", description="Настроить сервер и проверить разрешения бота")
    @app_commands.guild_only()
    async def settings(interaction: discord.Interaction, пояс: str | None = None,
                       интервалы: str | None = None, тема: str | None = None, логотип: str | None = None,
                       организаторы: discord.Role | None = None, тест: bool | None = None):
        if await bot.tier(interaction) < 3:
            raise ValueError("Требуются права администратора Cramer.")
        updates = {}
        if пояс is not None:
            try:
                ZoneInfo(пояс)
            except (ValueError, ZoneInfoNotFoundError) as exc:
                raise ValueError("Укажите часовой пояс IANA, например Europe/Moscow.") from exc
            updates["zone"] = пояс
        if интервалы is not None:
            try:
                slots = sorted({int(value) for value in интервалы.split(",")}, reverse=True)
            except ValueError as exc:
                raise ValueError("Укажите интервалы целыми числами через запятую.") from exc
            if not slots or min(slots) < 0 or max(slots) > 10080 or len(slots) > 20:
                raise ValueError("Допустимо до 20 интервалов от 0 до 10080 минут.")
            updates["intervals"] = slots
            updates["reminders_enabled"] = True
        if тема is not None:
            if тема not in THEMES:
                raise ValueError("Выберите тему · " + ", ".join(THEMES))
            updates["theme"] = тема
        if логотип is not None:
            if логотип != "-" and (not логотип.startswith("https://") or len(логотип) > 500):
                raise ValueError("Укажите HTTPS-ссылку или «-», чтобы удалить логотип.")
            updates["logo"] = "" if логотип == "-" else логотип
            design = (await bot.call("settings", interaction.guild_id)).get("design", {})
            assets = {key: value for key,value in design.get("assets", {}).items() if key != "logo"}
            updates["design"] = design | {"logo": updates["logo"], "assets": assets}
            current = (await bot.call("settings", interaction.guild_id)).get("designs", {})
            if "public" in current:
                own_assets = {key: value for key, value in current["public"].get("assets", {}).items() if key != "logo"}
                updates["designs"] = current | {"public": current["public"] | {"logo": updates["logo"], "assets": own_assets}}
        if организаторы:
            if организаторы.is_default() or организаторы.managed:
                raise ValueError("Выберите обычную роль организаторов.")
            updates["organizer_role"] = организаторы.id
        if тест is not None:
            updates["test"] = тест
        if updates:
            await bot.call("update_settings", interaction.guild_id, **updates)
            bot.dirty.update(row["id"] for row in await bot.call("events", interaction.guild_id, True))
        current = await bot.call("settings", interaction.guild_id)
        missing = missing_permissions(interaction.channel)
        await feedback(interaction, f"Пояс · {current['zone']}\nИнтервалы · {current['intervals']}\n"
                       f"Тема · {current['theme']}\nТестовый режим · {'да' if current['test'] else 'нет'}\n"
                       f"Права бота в канале · {', '.join(missing) if missing else 'достаточно'}")

    @tree.command(name="помощь", description="Справка по командам Cramer Helper")
    @app_commands.guild_only()
    async def help_command(interaction: discord.Interaction):
        settings = await bot.call("settings", interaction.guild_id)
        card = discord.Embed(title="Cramer Helper", color=THEMES[settings["theme"]])
        card.description = "\n".join(f"**/{command.name}** · {command.description}" for command in tree.get_commands())
        await interaction.response.send_message(embed=card, ephemeral=True)

    @tree.command(name="код_привязки", description="Создать одноразовый код привязки аккаунта")
    @app_commands.guild_only()
    async def link_code(interaction: discord.Interaction):
        code = await bot.call("issue_code", interaction.user.id)
        await feedback(interaction, f"Код на 10 минут · `{code}`\n"
                       "Отправьте код Telegram-боту командой /link КОД.")


async def refresh_after_write(bot, interaction, number):
    try:
        await bot.refresh(number)
    except (discord.HTTPException, OSError):
        await feedback(interaction, f"Сбор №{number} сохранён. Обновление сообщения ожидает повтора.")
    else:
        await feedback(interaction, f"Сбор №{number} обновлён.")


def missing_permissions(channel):
    permissions = channel.permissions_for(channel.guild.me)
    required = {"view_channel": "просмотр канала", "send_messages": "отправка сообщений",
                "embed_links": "встраивание ссылок", "read_message_history": "чтение истории"}
    if isinstance(channel, discord.Thread):
        required["send_messages_in_threads"] = "отправка сообщений в ветках"
    return [label for name, label in required.items() if not getattr(permissions, name)]


async def publish(bot, number, channel, role, settings, quiet=False):
    async with bot.event_lock(("publish", number)):
        event = await bot.call("event", number)
        if event["message"]:
            return
        mention = bot.role_mention(channel, role, not quiet and not settings["test"])
        if mention and not await bot.call("emergency_allowed", event["guild"], int(time.time())):
            mention = ""
        payload = await bot.presentation(event)
        content = " ".join(filter(None, (mention, payload.pop("content"))))
        message = await channel.send(content or None, **payload,
                                     allowed_mentions=discord.AllowedMentions(roles=[role] if mention else False))
        await bot.call("message", number, message.id)
        if bot.telegram:
            await bot.telegram.announce(await bot.call("event", number))
