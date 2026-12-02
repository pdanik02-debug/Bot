import asyncio
import logging
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .store import parse_date, summarize

LOG = logging.getLogger(__name__)
THEMES = {"Золото": 0xDAB35D, "Сапфир": 0x568CEC, "Изумруд": 0x43BF98}
STATUS = {"yes": "Буду", "no": "Не буду", "late": "Опоздаю", None: "Без ответа"}
STATES = {"active": "Открыт", "cancelled": "Отменён", "completed": "Завершён"}
QUIET = discord.AllowedMentions.none()


class ResponseModal(discord.ui.Modal, title="Причина ответа"):
    reason = discord.ui.TextInput(label="Причина", required=False, max_length=250)

    def __init__(self, view, status):
        super().__init__()
        self.view, self.status = view, status

    async def on_submit(self, interaction):
        await self.view.respond(interaction, self.status, self.reason.value)


class EventView(discord.ui.View):
    def __init__(self, bot, event):
        super().__init__(timeout=None)
        self.bot, self.event = bot, event
        actions = [
            ("yes", "Буду", discord.ButtonStyle.success),
            ("no", "Не буду", discord.ButtonStyle.danger),
            ("late", "Опоздаю", discord.ButtonStyle.primary),
            ("list", "Список участников", discord.ButtonStyle.secondary),
        ]
        for status, label, style in actions:
            button = discord.ui.Button(label=label, style=style, custom_id=f"mfc:{event}:{status}")

            async def callback(interaction, status=status):
                if status in ("no", "late"):
                    await interaction.response.send_modal(ResponseModal(self, status))
                elif status == "list":
                    await self.participants(interaction)
                else:
                    await self.respond(interaction, status)

            button.callback = callback
            self.add_item(button)

    async def participants(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            await self.bot.checked_event(interaction, self.event)
            rows = await self.bot.call("report", interaction.guild_id, None, None, self.event)
            lines = [f"{discord.utils.escape_markdown(row['name'])} · {STATUS[row['status']]}"
                     for row in rows if row["member"] is not None]
            if not lines:
                await interaction.followup.send("Участников пока нет.", ephemeral=True)
                return
            page = ""
            for line in lines:
                if len(page) + len(line) > 1800:
                    await interaction.followup.send(page, ephemeral=True)
                    page = ""
                page += line + "\n"
            await interaction.followup.send(page, ephemeral=True)
        except ValueError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)

    async def respond(self, interaction, status, reason=""):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            async with self.bot.event_lock(self.event):
                await self.bot.checked_event(interaction, self.event)
                await self.bot.call("reply", self.event, interaction.user.id,
                                    interaction.user.display_name, status, reason)
                try:
                    await self.bot.refresh(self.event)
                except (discord.HTTPException, OSError, ValueError):
                    LOG.warning("Не удалось обновить сообщение сбора №%s", self.event)
                    await interaction.followup.send(
                        "Ответ сохранён. Сообщение сбора обновится при следующей проверке.",
                        ephemeral=True)
                    return
        except ValueError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
            return
        await feedback(interaction, f"Ответ сохранён · {STATUS[status]}")

    async def on_error(self, interaction, error, item):
        LOG.error("Ошибка кнопки сбора №%s (%s)", self.event, type(error).__name__)
        await feedback(interaction, "Не удалось обработать действие. Повторите попытку.")


async def feedback(interaction, message):
    send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
    await send(message, ephemeral=True, allowed_mentions=QUIET)


class FamilyBot(commands.Bot):
    def __init__(self, store, state=lambda _: None):
        intents = discord.Intents(guilds=True, members=True)
        super().__init__(command_prefix=commands.when_mentioned, intents=intents, allowed_mentions=QUIET)
        self.store = store
        self.set_state = state
        self.locks = {}
        self.dirty = set()
        register(self)

    def event_lock(self, event):
        return self.locks.setdefault(event, asyncio.Lock())

    async def call(self, method, *args, **kwargs):
        return await asyncio.to_thread(getattr(self.store, method), *args, **kwargs)

    async def setup_hook(self):
        for event in await self.call("events"):
            if event["message"]:
                self.add_view(EventView(self, event["id"]), message_id=event["message"])
                self.dirty.add(event["id"])
        self.reminders.start()

    async def on_ready(self):
        self.set_state("Подключён")
        try:
            await self.tree.sync()
            LOG.info("Команды Discord синхронизированы")
        except discord.HTTPException:
            LOG.warning("Не удалось синхронизировать команды Discord")

    async def on_disconnect(self):
        self.set_state("Переподключение")

    async def close(self):
        self.reminders.cancel()
        await super().close()

    async def checked_event(self, interaction, number, *, manage=False):
        event = await self.call("event", number, interaction.guild_id)
        if not event:
            raise ValueError("Сбор не найден на этом сервере.")
        if manage and not await self.can_manage(interaction, event["organizer"]):
            raise ValueError("Требуются права организатора этого сбора или управления сервером.")
        return event

    async def can_manage(self, interaction, organizer=None):
        if interaction.user.guild_permissions.manage_guild:
            return True
        settings = await self.call("settings", interaction.guild_id)
        has_role = any(role.id == settings["organizer_role"] for role in interaction.user.roles)
        return has_role and (organizer is None or interaction.user.id == organizer)

    async def embed(self, event):
        settings = await self.call("settings", event["guild"])
        state = event["state"]
        color = {"cancelled": 0xD85D6A, "completed": 0x52BA8A}.get(state, THEMES[settings["theme"]])
        card = discord.Embed(
            title=f"№{event['id']} · {event['title']}",
            description=event["description"] or None, color=color,
        )
        if settings["logo"]:
            card.set_thumbnail(url=settings["logo"])
        card.set_author(name="Majestic Family Control")
        card.add_field(name="Начало", value=f"<t:{event['starts']}:F> · <t:{event['starts']}:R>", inline=False)
        card.add_field(name="Место встречи", value=event["place"])
        card.add_field(name="Организатор", value=f"<@{event['organizer']}>")
        card.add_field(name="Тип", value=event["kind"])
        card.add_field(name="Участие", value="Обязательно" if event["mandatory"] else "Добровольно")
        card.add_field(name="Статус", value=STATES[state])
        rows = await self.call("report", event["guild"], None, None, event["id"])
        totals = summarize(rows)
        answered = totals["Будут"] + totals["Отказы"] + totals["Опоздают"]
        card.add_field(name=f"Ответили {answered} из {answered + totals['Без ответа']}",
                       value=" · ".join(f"{label} **{totals[label]}**"
                                        for label in ("Будут", "Отказы", "Опоздают")), inline=False)
        card.set_footer(text="Экстренный сбор" if event["emergency"] else f"Сбор №{event['id']}")
        return card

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
        self.dirty.discard(number)

    @tasks.loop(seconds=15, reconnect=True)
    async def reminders(self):
        now = int(time.time())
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
                    ping = not settings["test"] and not event["emergency"]
                    mention = self.role_mention(channel, role, ping)
                    when = f"Начало через {slot} мин." if slot else "Сбор начинается."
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
                     роль: discord.Role, канал: discord.TextChannel,
                     организатор: discord.Member | None = None, экстренный: bool = False):
        await interaction.response.defer(ephemeral=True, thinking=True)
        if not await bot.can_manage(interaction):
            raise ValueError("Создавать сборы могут организаторы и администраторы.")
        organizer = организатор or interaction.user
        if organizer.id != interaction.user.id and not interaction.user.guild_permissions.manage_guild:
            raise ValueError("Назначать другого организатора может администратор.")
        if роль.is_default() or роль.managed:
            raise ValueError("Выберите обычную роль участников.")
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
            marker = f"mfc:{номер}:yes"
            async for message in channel.history(limit=100):
                if message.author.id == bot.user.id and any(
                    getattr(component, "custom_id", None) == marker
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
        for first in range(0, len(lines), 6):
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
            await refresh_after_write(bot, interaction, номер)

    @tree.command(name="закрыть_сбор", description="Отменить или завершить сбор")
    @app_commands.guild_only()
    @app_commands.choices(действие=[app_commands.Choice(name="Отменить", value="cancelled"),
                                     app_commands.Choice(name="Завершить", value="completed")])
    async def close_event(interaction: discord.Interaction, номер: int, действие: discord.app_commands.Choice[str]):
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with bot.event_lock(номер):
            await bot.checked_event(interaction, номер, manage=True)
            if not await bot.call("transition", номер, действие.value):
                raise ValueError("Сбор уже закрыт.")
            await refresh_after_write(bot, interaction, номер)

    @tree.command(name="присутствие", description="Подтвердить фактическое присутствие участника")
    @app_commands.guild_only()
    async def attendance(interaction: discord.Interaction, номер: int, участник: discord.Member):
        await bot.checked_event(interaction, номер, manage=True)
        await bot.call("confirm", номер, участник.id, interaction.user.id)
        await feedback(interaction, "Присутствие подтверждено.")

    @tree.command(name="статистика", description="Общие или индивидуальные итоги сборов")
    @app_commands.guild_only()
    async def statistics(interaction: discord.Interaction, участник: discord.Member | None = None,
                         дней: app_commands.Range[int, 1, 365] | None = None):
        rows = await bot.call("report", interaction.guild_id, дней, участник.id if участник else None)
        settings = await bot.call("settings", interaction.guild_id)
        card = discord.Embed(title="Статистика сборов", color=THEMES[settings["theme"]])
        for label, value in summarize(rows).items():
            card.add_field(name=label, value=str(value))
        await interaction.response.send_message(embed=card, ephemeral=True)

    @tree.command(name="настройки", description="Настроить сервер и проверить разрешения бота")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def settings(interaction: discord.Interaction, пояс: str | None = None,
                       интервалы: str | None = None, тема: str | None = None, логотип: str | None = None,
                       организаторы: discord.Role | None = None, тест: bool | None = None):
        if not interaction.user.guild_permissions.manage_guild:
            raise ValueError("Требуется право «Управлять сервером».")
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

    @tree.command(name="помощь", description="Справка по командам Majestic Family Control")
    @app_commands.guild_only()
    async def help_command(interaction: discord.Interaction):
        settings = await bot.call("settings", interaction.guild_id)
        card = discord.Embed(title="Majestic Family Control", color=THEMES[settings["theme"]])
        card.description = "\n".join(f"**/{command.name}** · {command.description}" for command in tree.get_commands())
        await interaction.response.send_message(embed=card, ephemeral=True)

    @tree.command(name="код_привязки", description="Создать одноразовый код привязки аккаунта")
    @app_commands.guild_only()
    async def link_code(interaction: discord.Interaction):
        code = await bot.call("issue_code", interaction.user.id)
        await feedback(interaction, f"Код на 10 минут · `{code}`\n"
                       "Приём кода в Telegram недоступен до подключения интеграции.")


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
    if mention and event["emergency"] and not await bot.call("emergency_allowed", event["guild"], int(time.time())):
        mention = ""
    message = await channel.send(mention or None, embed=await bot.embed(event), view=EventView(bot, number),
                                 allowed_mentions=discord.AllowedMentions(roles=[role] if mention else False))
    await bot.call("message", number, message.id)
