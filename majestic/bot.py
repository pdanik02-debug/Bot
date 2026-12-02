import asyncio
import logging
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .store import parse_date, summarize

LOG = logging.getLogger(__name__)
THEMES = {"Красный": 0xD93446}
STATUS = {"yes": "Буду", "no": "Не буду", "late": "Опоздаю", None: "Без ответа"}
STATES = {"active": "Открыт", "cancelled": "Отменён", "completed": "Завершён"}
QUIET = discord.AllowedMentions.none()


class EventView(discord.ui.View):
    def __init__(self, bot, event):
        super().__init__(timeout=None)
        self.bot = bot
        self.event = event
        for action, label, style in (
            ("join", "Присоединиться", discord.ButtonStyle.primary),
            ("leave", "Покинуть", discord.ButtonStyle.danger),
            ("check", "Отметиться", discord.ButtonStyle.success),
        ):
            button = discord.ui.Button(label=label, style=style, custom_id=f"garpi:{event}:{action}")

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
        register(self)
        from .control import register_control
        register_control(self)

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

    async def on_ready(self):
        self.set_state("Подключён")
        for guild in self.guilds:
            await self.call("sync_members", guild.id, [(m.id, m.display_name) for m in guild.members if not m.bot])
        try:
            await self.tree.sync()
            LOG.info("Команды Discord синхронизированы")
        except discord.HTTPException:
            LOG.warning("Не удалось синхронизировать команды Discord")

    async def on_disconnect(self):
        self.voice_seen.clear()
        self.set_state("Переподключение")

    async def close(self):
        self.reminders.cancel()
        await super().close()

    async def checked_event(self, interaction, number, *, manage=False):
        if interaction.guild_id is None:
            raise ValueError("Действие доступно только на сервере.")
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
        if not guild or not await self.call("event", number, guild.id):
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

    async def embed(self, event):
        from .render import event_embed
        settings = await self.call("settings", event["guild"])
        config = await self.call("registration", event["id"])
        players = await self.call("lineup", event["id"])
        style = {"logo": settings["logo"]} | settings.get("design", {})
        if style.get("assets"):
            await self.resolve_assets(style)
        return event_embed(event, config, players, style)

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
        from .render import overflow_texts
        known = await self.call("event_pages", event["id"])
        players = await self.call("lineup", event["id"])
        settings = await self.call("settings", event["guild"])
        texts = list(overflow_texts(event["id"], players, settings.get("design", {}).get("reserve", True)))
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
                    await channel.get_partial_message(message_id).delete()
                except discord.NotFound:
                    pass
                await self.call("event_pages", event["id"], page)

    async def channel(self, channel_id):
        return self.get_channel(channel_id) or await self.fetch_channel(channel_id)

    async def refresh(self, number):
        self.dirty.add(number)
        event = await self.call("event", number)
        if event["message"]:
            channel = await self.channel(event["channel"])
            message = channel.get_partial_message(event["message"])
            view = EventView(self, number) if event["state"] == "active" else None
            await message.edit(embed=await self.embed(event), view=view, allowed_mentions=QUIET)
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
                    if not await self.call("claim", number, event["revision"], slot, now):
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
                    await channel.send(f"{mention} **Сбор №{number}** · {when}\n"
                                       f"https://discord.com/channels/{event['guild']}/{event['channel']}/{event['message']}",
                                       allowed_mentions=discord.AllowedMentions(roles=[role] if mention else False))
            except (discord.HTTPException, OSError, ValueError):
                LOG.warning("Не удалось доставить напоминание для сбора №%s", number)
        for number in list(self.dirty):
            try:
                async with self.event_lock(number):
                    await self.refresh(number)
            except (discord.NotFound, discord.Forbidden):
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

    @tree.command(name="присутствие", description="Подтвердить фактическое присутствие участника")
    @app_commands.guild_only()
    async def attendance(interaction: discord.Interaction, номер: int, участник: discord.Member, присутствовал: bool = True):
        event = await bot.checked_event(interaction, номер, manage=True)
        if not await bot.can_manage(interaction, event["organizer"]):
            raise ValueError("Корректировать посещаемость может коллер этого сбора или руководство.")
        await bot.call("confirm", номер, участник.id, interaction.user.id, присутствовал)
        await bot.call("audit", interaction.guild_id, номер, interaction.user.id, "Скорректирована явка")
        await feedback(interaction, "Присутствие подтверждено.")

    @tree.command(name="статистика", description="Общие или индивидуальные итоги сборов")
    @app_commands.guild_only()
    async def statistics(interaction: discord.Interaction, участник: discord.Member | None = None,
                         дней: app_commands.Range[int, 1, 365] | None = None):
        if await bot.tier(interaction) == 0:
            участник = interaction.user
        rows = await bot.call("report", interaction.guild_id, дней, участник.id if участник else None)
        settings = await bot.call("settings", interaction.guild_id)
        card = discord.Embed(title="Статистика сборов", color=THEMES[settings["theme"]])
        for label, value in summarize(rows).items():
            card.add_field(name=label, value=str(value))
        await interaction.response.send_message(embed=card, ephemeral=True)

    @tree.command(name="настройки", description="Настроить сервер и проверить разрешения бота")
    @app_commands.guild_only()
    async def settings(interaction: discord.Interaction, пояс: str | None = None,
                       интервалы: str | None = None, тема: str | None = None, логотип: str | None = None,
                       организаторы: discord.Role | None = None, тест: bool | None = None):
        if await bot.tier(interaction) < 3:
            raise ValueError("Требуются права администратора Garpi.")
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

    @tree.command(name="помощь", description="Справка по командам Garpi Helper")
    @app_commands.guild_only()
    async def help_command(interaction: discord.Interaction):
        settings = await bot.call("settings", interaction.guild_id)
        card = discord.Embed(title="Garpi Helper", color=THEMES[settings["theme"]])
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
    event = await bot.call("event", number)
    mention = bot.role_mention(channel, role, not quiet and not settings["test"])
    if mention and not await bot.call("emergency_allowed", event["guild"], int(time.time())):
        mention = ""
    message = await channel.send(mention or None, embed=await bot.embed(event), view=EventView(bot, number),
                                 allowed_mentions=discord.AllowedMentions(roles=[role] if mention else False))
    await bot.call("message", number, message.id)
    if bot.telegram:
        await bot.telegram.announce(await bot.call("event", number))
