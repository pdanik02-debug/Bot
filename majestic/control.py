import logging
import time
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

import discord
from discord import app_commands

from .bot import QUIET, feedback, missing_permissions, publish
from .store import parse_date

LOG = logging.getLogger(__name__)
RED = 0xD93446
NOTICES = {"promoted": "Вы переведены из резерва в основной состав.",
           "reserve": "Вы переведены в резерв после изменения лимита.",
           "closed": "Регистрация закрыта.", "cancelled": "Сбор отменён.",
           "rescheduled": "Время сбора изменилось.", "remind": "Напоминание о сборе."}


def card(title, text):
    return discord.Embed(title=f"CRAMER | {title}", description=text, color=RED)


async def reply(interaction, text, view=None):
    sender = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
    await sender(text, view=view, ephemeral=True, allowed_mentions=QUIET)


def add_button(view, label, callback, style=discord.ButtonStyle.secondary, custom_id=None, row=None):
    item = discord.ui.Button(label=label, style=style, custom_id=custom_id, row=row)
    item.callback = callback
    view.add_item(item)


async def guard(bot, interaction, tier=1):
    if not interaction.guild_id or await bot.tier(interaction) < tier:
        raise ValueError("Недостаточно полномочий Cramer.")


class SafeView(discord.ui.View):
    async def on_error(self, interaction, error, item):
        LOG.warning("Ошибка панели Cramer (%s)", type(error).__name__)
        await feedback(interaction, str(error) if isinstance(error, ValueError) else "Операция не выполнена.")


class SafeModal(discord.ui.Modal):
    async def on_error(self, interaction, error):
        LOG.warning("Ошибка формы Cramer (%s)", type(error).__name__)
        await feedback(interaction, str(error) if isinstance(error, ValueError) else "Не удалось сохранить форму.")


class ControlView(SafeView):
    def __init__(self, bot, button_config=()):
        super().__init__(timeout=None)
        self.bot = bot
        for key, label in (
            ("new", "Создать сбор"), ("emergency", "Экстренный сбор"),
            ("active", "Активные сборы"), ("edit", "Редактировать сбор"),
            ("stats", "Статистика состава"), ("history", "История сборов"),
            ("templates", "Шаблоны сборов"), ("settings", "Настройки"),
        ):
            async def action(interaction, key=key):
                await self.handle(interaction, key)
            styles = {"new": discord.ButtonStyle.success, "emergency": discord.ButtonStyle.danger,
                      "active": discord.ButtonStyle.primary}
            index = len(self.children)
            options = button_config[index] if index < len(button_config) else {}
            style = discord.ButtonStyle(options["style"]) if options.get("style") else styles.get(key, discord.ButtonStyle.secondary)
            add_button(self, options.get("label") or label, action, style,
                       custom_id=f"garpi:control:{key}", row=index//2)
            if options.get("emoji"):
                self.children[-1].emoji = options["emoji"]

    async def handle(self, interaction, action):
        await self.bot.require_guild(interaction.guild_id)
        panel = await self.bot.call("panel", interaction.guild_id)
        if not panel or panel["message"] != interaction.message.id:
            raise ValueError("Откройте действующую панель управления.")
        if action not in ("active", "edit"):
            await guard(self.bot, interaction)
        if action in ("new", "emergency"):
            await interaction.response.send_modal(EventForm(self.bot, emergency=action == "emergency"))
        elif action in ("active", "edit"):
            await choose_event(self.bot, interaction)
        elif action == "history":
            rows = await self.bot.call("events", interaction.guild_id, False)
            await reply(interaction, "\n".join(event_label(row) for row in rows[-10:][::-1]) or "История пуста.")
        elif action == "stats":
            await reply(interaction, await statistics(self.bot, interaction.guild_id, 7))
        elif action == "templates":
            await templates(self.bot, interaction)
        else:
            await guard(self.bot, interaction, 3)
            settings = await self.bot.call("settings", interaction.guild_id)
            await reply(interaction, f"Часовой пояс · {settings['zone']}\n"
                        "Каналы и уровни доступа меняются в Windows. Интервалы и тестовый режим доступны в /настройки.")


def event_label(row):
    return f"№{row['id']} · {row['title']} · <t:{row['starts']}:f>"


async def choose_event(bot, interaction):
    rows = await bot.call("events", interaction.guild_id, True)
    visible = []
    for row in rows:
        try:
            await bot.checked_event(interaction, row["id"], manage=True)
        except ValueError:
            continue
        visible.append(row)
    hint = "Выберите сбор. Остальные доступны по номеру через /управление."
    if not visible:
        await reply(interaction, "У вас нет доступных активных сборов.")
        return
    view = SafeView(timeout=180)
    selector = discord.ui.Select(placeholder="Активные сборы", options=[
        discord.SelectOption(label=f"№{row['id']} · {row['title']}"[:100], value=str(row["id"]))
        for row in visible[:25]])
    async def selected(interaction):
        await show_event(bot, interaction, int(selector.values[0]))
    selector.callback = selected
    view.add_item(selector)
    await reply(interaction, hint, view)


class EventForm(SafeModal, title="Сведения о сборе"):
    name = discord.ui.TextInput(label="Название", max_length=150)
    description = discord.ui.TextInput(label="Описание", required=False, style=discord.TextStyle.paragraph,
                                       max_length=1500)
    starts = discord.ui.TextInput(label="Дата и время · ДД.ММ.ГГГГ ЧЧ:ММ", max_length=16)
    place = discord.ui.TextInput(label="Место встречи", max_length=250)
    kind = discord.ui.TextInput(label="Тип", max_length=80)

    def __init__(self, bot, *, emergency=False, event=None, defaults=None):
        super().__init__()
        self.bot, self.emergency, self.event = bot, emergency, event
        self.defaults = defaults or {}
        for name, item in (("title", self.name), ("description", self.description),
                           ("place", self.place), ("kind", self.kind)):
            item.default = self.defaults.get(name) or None

    async def on_submit(self, interaction):
        if self.event is None:
            await guard(self.bot, interaction)
        else:
            await self.bot.checked_event(interaction, self.event, manage=True)
        settings = await self.bot.call("settings", interaction.guild_id)
        try:
            starts = parse_date(self.starts.value, settings["zone"])
        except ValueError as exc:
            raise ValueError("Введите дату и время в указанном формате.") from exc
        data = dict(title=self.name.value, description=self.description.value, starts=starts,
                    place=self.place.value, kind=self.kind.value)
        self.bot.store.validate(**data)
        if self.event is not None:
            async with self.bot.event_lock(self.event):
                current = await self.bot.checked_event(interaction, self.event, manage=True)
                if not await self.bot.can_manage(interaction, current["organizer"]):
                    raise ValueError("Право на редактирование сбора отозвано.")
                if await self.bot.call("edit", self.event, **data):
                    await audit(self.bot, interaction, self.event, "Изменён сбор")
                    self.bot.dirty.add(self.event)
            await reply(interaction, "Сведения сохранены.")
        else:
            await reply(interaction, "Выберите роли и голосовой канал, затем откройте параметры.",
                        FormOptions(self.bot, interaction.user.id, data, self.emergency, self.defaults))


class FormOptions(SafeView):
    def __init__(self, bot, owner, data, emergency, defaults):
        super().__init__(timeout=300)
        self.bot, self.owner, self.data, self.emergency = bot, owner, data, emergency
        self.defaults = defaults
        self.submitted = False
        self.options = {key: defaults.get(key, fallback) for key, fallback in
                        (("roles", []), ("priority_roles", []), ("role", 0), ("voice", 0))}
        for key, label, maximum in (("roles", "Допустимые роли", 10),
                                     ("priority_roles", "Приоритетные роли", 10),
                                     ("role", "Роль уведомления", 1), ("voice", "Голосовой канал", 1)):
            self.add_picker(key, label, maximum)
        add_button(self, "Параметры регистрации", self.details, discord.ButtonStyle.primary)

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner:
            return True
        await feedback(interaction, "Эта форма принадлежит другому участнику.")
        return False

    def add_picker(self, key, label, maximum):
        picker_type = discord.ui.ChannelSelect if key == "voice" else discord.ui.RoleSelect
        extra = {"channel_types": [discord.ChannelType.voice, discord.ChannelType.stage_voice]} if key == "voice" else {}
        picker = picker_type(placeholder=label, min_values=0, max_values=maximum, **extra)

        async def selected(interaction):
            await guard(self.bot, interaction)
            values = [item.id for item in picker.values]
            self.options[key] = values if key.endswith("roles") else next(iter(values), 0)
            await interaction.response.defer()
        picker.callback = selected
        self.add_item(picker)

    async def details(self, interaction):
        await guard(self.bot, interaction)
        await interaction.response.send_modal(RegistrationForm(self))


class RegistrationForm(SafeModal, title="Параметры регистрации"):
    capacity = discord.ui.TextInput(label="Основные места / приоритетные", default="30/0", max_length=9)
    closes = discord.ui.TextInput(label="Минут до закрытия, пусто — вручную", required=False, default="", max_length=5)
    mandatory = discord.ui.TextInput(label="Участие обязательно? (да/нет)", default="нет", max_length=3)
    window = discord.ui.TextInput(label="Отметка · минут до / после начала", default="15/60", max_length=10)
    voice = discord.ui.TextInput(label="Минут в голосе для автоотметки · 0 выкл.", default="0", max_length=4)

    def __init__(self, options):
        super().__init__()
        self.options = options
        defaults = options.defaults
        self.capacity.default = f"{defaults.get('capacity', 30)}/{defaults.get('priority_slots', 0)}"
        self.mandatory.default = "да" if defaults.get("mandatory") else "нет"
        self.window.default = f"{defaults.get('check_before', 15)}/{defaults.get('check_after', 60)}"
        self.voice.default = str(defaults.get("voice_minutes", 0))
        self.closes.default = str(defaults["close_before"]) if defaults.get("close_before", -1) >= 0 else ""

    async def on_submit(self, interaction):
        bot = self.options.bot
        await guard(bot, interaction)
        try:
            capacity, priority = map(int, self.capacity.value.split("/"))
            before, after = map(int, self.window.value.split("/"))
            close = int(self.closes.value) if self.closes.value else None
            voice_minutes = int(self.voice.value)
        except ValueError as exc:
            raise ValueError("Укажите числовые параметры и разделите пары знаком /.") from exc
        mandatory = self.mandatory.value.casefold()
        if (not 1 <= capacity <= 500 or not 0 <= priority <= capacity or mandatory not in ("да", "нет")
                or not all(0 <= item <= 1440 for item in (before, after, close or 0, voice_minutes))):
            raise ValueError("Проверьте число мест, интервалы и обязательность.")
        config = dict(self.options.options)
        if priority and not config["priority_roles"]:
            raise ValueError("Для приоритетных мест выберите приоритетные роли.")
        if voice_minutes and not config["voice"]:
            raise ValueError("Для автоматической отметки выберите голосовой канал.")
        start = self.options.data["starts"]
        closes = start - close * 60 if close is not None else None
        if closes is not None and closes <= time.time():
            raise ValueError("Выбранное время закрытия уже прошло.")
        config["extras"] = {key: self.options.defaults[key]
                            for key in ("reserve_limit", "intervals", "embed_color", "image")
                            if key in self.options.defaults}
        config.update(capacity=capacity, priority_slots=priority, check_before=before,
                      check_after=after, voice_minutes=voice_minutes, closes=closes)
        data = dict(self.options.data, mandatory=mandatory == "да", emergency=self.options.emergency)

        async def commit(confirmed):
            if self.options.submitted:
                raise ValueError("Сбор из этой формы уже отправлен.")
            self.options.submitted = True
            await create_event(bot, confirmed, data, config)

        preview = (f"**CRAMER | {data['title']}**\n{data['description'][:600]}\n"
                   f"Начало · <t:{start}:F>\nМесто · {data['place']}\n"
                   f"Мест · {capacity}, приоритетных · {priority}\n"
                   f"Закрытие записи · {f'<t:{closes}:f>' if closes is not None else 'Вручную'}")
        await reply(interaction, preview, ConfirmView(interaction.user.id, commit))


class ConfirmView(SafeView):
    def __init__(self, owner, action):
        super().__init__(timeout=120)
        self.owner, self.action = owner, action
        self.used = False
        add_button(self, "Подтвердить", self.accept, discord.ButtonStyle.danger)
        add_button(self, "Отмена", self.cancel)

    async def accept(self, interaction):
        if interaction.user.id != self.owner or self.used:
            return await feedback(interaction, "Подтверждение недоступно.")
        self.used = True
        await interaction.response.defer(ephemeral=True, thinking=True)
        await self.action(interaction)

    async def cancel(self, interaction):
        if interaction.user.id == self.owner and not self.used:
            self.used = True
            await interaction.response.edit_message(content="Действие отменено.", view=None)
        else:
            await feedback(interaction, "Подтверждение недоступно.")


async def create_event(bot, interaction, data, config):
    await guard(bot, interaction)
    guild = interaction.guild
    settings = await bot.call("settings", guild.id)
    public = guild.get_channel(settings["channels"].get("public", 0))
    if not isinstance(public, discord.TextChannel) or missing_permissions(public):
        raise ValueError("Настройте публичный канал и проверьте права бота.")
    role = guild.get_role(config.get("role", 0))
    if role and role.is_default():
        raise ValueError("Массовое упоминание @everyone недоступно.")
    if not guild.chunked:
        await guild.chunk()
    allowed = set(config["roles"])
    family = set(settings.get("family_roles", []))
    members = [(m.id, m.display_name) for m in guild.members if not m.bot and not m.pending
               and (not allowed or allowed.intersection(item.id for item in m.roles))
               and (not family or family.intersection(item.id for item in m.roles))]
    number = await bot.call("create", guild=guild.id, channel=public.id, organizer=interaction.user.id,
                            role=role.id if role else 0, members=members, **data)
    await bot.call("set_registration", number, interaction.user.id,
                   **{key: value for key, value in config.items() if key != "role"})
    await audit(bot, interaction, number, "Создан сбор")
    try:
        await publish(bot, number, public, role, settings)
    except discord.HTTPException:
        await reply(interaction, f"Сбор №{number} сохранён. Проверьте канал и используйте /опубликовать_сбор.")
        return
    await reply(interaction, f"Сбор №{number} опубликован в {public.mention}.")


async def audit(bot, interaction, number, label, *, history=False):
    guild = interaction.guild_id
    await bot.call("audit", guild, number, interaction.user.id, label)
    settings = await bot.call("settings", guild)
    keys = ("audit", "history") if history else ("audit",)
    for key in keys:
        if not (channel_id := settings["channels"].get(key)):
            continue
        try:
            channel = await bot.channel(channel_id)
            if not channel.permissions_for(interaction.guild.default_role).view_channel:
                await channel.send(f"Сбор №{number} · {label} · <@{interaction.user.id}>", allowed_mentions=QUIET)
        except (discord.HTTPException, OSError):
            LOG.warning("Не удалось отправить запись в канал %s", key)


async def show_event(bot, interaction, number):
    row = await bot.checked_event(interaction, number, manage=True)
    await reply(interaction, event_label(row), EventControl(bot, number))


class EventControl(SafeView):
    def __init__(self, bot, number):
        super().__init__(timeout=240)
        self.bot, self.number = bot, number
        for key, label in (
            ("tag", "Закрыть с тегом"), ("quiet", "Закрыть бесшумно"),
            ("kick", "Выгнать участника"), ("voice", "Кто в войсе"), ("remind", "Напомнить в ЛС"),
            ("add", "Добавить модератора"), ("remove", "Удалить модератора"),
            ("edit", "Изменить сбор"), ("slots", "Изменить количество слотов"),
            ("open", "Открыть регистрацию"), ("completed", "Завершить сбор"),
            ("cancelled", "Отменить сбор"),
        ):
            async def action(interaction, key=key):
                await self.handle(interaction, key)
            add_button(self, label, action)

    async def handle(self, interaction, key):
        bot, number = self.bot, self.number
        event = await bot.checked_event(interaction, number, manage=True)
        if key == "voice":
            config = await bot.call("registration", number)
            voice = interaction.guild.get_channel(config["voice"])
            if not voice:
                raise ValueError("Для сбора не назначен голосовой канал.")
            current = {m.id for m in voice.members if not m.bot}
            signed = {row["member"] for row in await bot.call("lineup", number)}
            groups = (("Записаны и присутствуют", signed & current), ("Записаны и отсутствуют", signed-current),
                      ("В канале без записи", current-signed))
            await reply(interaction, "\n".join(f"{label} ({len(ids)}) · " +
                        (" ".join(f"<@{member}>" for member in sorted(ids)[:20]) or "—")
                        for label, ids in groups))
        elif key == "edit":
            if not await bot.can_manage(interaction, event["organizer"]):
                raise ValueError("Изменять сбор может его коллер или руководство.")
            await interaction.response.send_modal(EventForm(bot, event=number, defaults=dict(event)))
        elif key == "slots":
            if not await bot.can_manage(interaction, event["organizer"]):
                raise ValueError("Изменять лимит может его коллер или руководство.")
            await interaction.response.send_modal(SlotsForm(bot, number))
        elif key in ("kick", "add", "remove"):
            await reply(interaction, "Выберите участника.", MemberActionView(bot, number, key))
        else:
            async def commit(confirmed):
                async with bot.event_lock(number):
                    row = await bot.checked_event(confirmed, number, manage=True)
                    if key in ("completed", "cancelled", "tag", "remind") and not await bot.can_manage(confirmed, row["organizer"]):
                        raise ValueError("Действие доступно коллеру сбора или руководству.")
                    if key in ("tag", "quiet", "open"):
                        changed = await bot.call("registration_state", number, confirmed.user.id, key)
                        if key == "tag" and changed:
                            await tag_lineup(bot, row)
                    elif key == "remind":
                        now = int(time.time())
                        changed = await bot.call("claim", number, row["revision"], f"dm:{now // 1800}", now)
                        if changed:
                            await bot.call("notify", number, key)
                    else:
                        changed = await bot.call("transition", number, key)
                    if changed:
                        await audit(bot, confirmed, number, {
                            "tag": "Закрыта запись с уведомлением", "quiet": "Запись закрыта бесшумно",
                            "open": "Запись открыта", "remind": "Назначено напоминание",
                            "completed": "Сбор завершён", "cancelled": "Сбор отменён",
                        }[key], history=key in ("completed", "cancelled"))
                        bot.dirty.add(number)
                await reply(confirmed, "Действие выполнено." if changed else "Состояние уже было изменено.")
            await reply(interaction, "Подтвердите действие для этого сбора.",
                        ConfirmView(interaction.user.id, commit))


async def tag_lineup(bot, event):
    settings = await bot.call("settings", event["guild"])
    if settings["test"] or not await bot.call("emergency_allowed", event["guild"], int(time.time())):
        return
    try:
        channel = await bot.channel(event["channel"])
        lineup = await bot.call("lineup", event["id"])
        for first in range(0, len(lineup), 60):
            users = [discord.Object(id=row["member"]) for row in lineup[first:first + 60]]
            await channel.send(f"Регистрация на сбор №{event['id']} закрыта. " +
                               " ".join(f"<@{user.id}>" for user in users),
                               allowed_mentions=discord.AllowedMentions(users=users, roles=False, everyone=False))
    except discord.HTTPException:
        LOG.warning("Не удалось отправить теги при закрытии сбора №%s", event["id"])


class SlotsForm(SafeModal, title="Количество слотов"):
    capacity = discord.ui.TextInput(label="Новый лимит (1–500)", max_length=3)

    def __init__(self, bot, event):
        super().__init__()
        self.bot, self.event = bot, event

    async def on_submit(self, interaction):
        if not self.capacity.value.isdecimal():
            raise ValueError("Укажите целое число.")
        limit = int(self.capacity.value)

        async def commit(confirmed):
            row = await self.bot.checked_event(confirmed, self.event, manage=True)
            if not await self.bot.can_manage(confirmed, row["organizer"]):
                raise ValueError("Изменять лимит может его коллер или руководство.")
            config = await self.bot.call("registration", self.event)
            keys = ("closes", "roles", "priority_roles", "priority_slots", "voice",
                    "check_before", "check_after", "voice_minutes")
            values = {key: config[key] for key in keys}
            await self.bot.call("set_registration", self.event, confirmed.user.id,
                                capacity=limit, confirm=True, **values)
            self.bot.dirty.add(self.event)
            await reply(confirmed, "Лимит сохранён.")
        await reply(interaction, "Игроки сверх нового лимита будут переведены в резерв. Подтвердить?",
                    ConfirmView(interaction.user.id, commit))


class MemberActionView(SafeView):
    def __init__(self, bot, number, action):
        super().__init__(timeout=120)
        select = discord.ui.UserSelect(placeholder="Участник", min_values=1, max_values=1)

        async def selected(interaction):
            member = select.values[0]

            async def commit(confirmed):
                row = await bot.checked_event(confirmed, number, manage=True)
                if action == "kick":
                    await bot.call("leave", number, member.id, confirmed.user.id)
                    bot.dirty.add(number)
                else:
                    if not await bot.can_manage(confirmed, row["organizer"]):
                        raise ValueError("Назначать модераторов может коллер сбора или руководство.")
                    if not isinstance(member, discord.Member) or member.bot:
                        raise ValueError("Выберите участника сервера.")
                    await bot.call("assign", number, confirmed.user.id, member.id, action == "add")
                await reply(confirmed, "Действие выполнено.")
            await reply(interaction, f"Подтвердите действие для <@{member.id}>.",
                        ConfirmView(interaction.user.id, commit))
        select.callback = selected
        self.add_item(select)


async def statistics(bot, guild, days):
    end = int(time.time())
    rows = await bot.call("analytics", guild, end - days * 86400, end)
    completed = [row for row in rows if row["state"] == "completed"]
    from .workspace import attendance_rate, percentage
    types = Counter(row["kind"] for row in completed)
    ranks = await bot.call("player_rankings", guild, end - days * 86400, end)
    top = ", ".join(f"<@{row['member']}> {row['rate']:.0%}" for row in ranks[:3]) or "—"
    bottom = ", ".join(f"<@{row['member']}> {row['rate']:.0%}" for row in ranks[-3:][::-1]) or "—"
    return (f"Последние {days} дн.\nПроведено · {len(completed)}\n"
            f"Средняя посещаемость · {percentage(attendance_rate(completed))}\n"
            f"Выше всего · {top}\nНиже всего · {bottom}\n"
            + "\n".join(f"{kind} · {count}" for kind, count in types.most_common(12)))


async def templates(bot, interaction):
    await guard(bot, interaction)
    stored = await bot.call("templates", interaction.guild_id)
    options = list(stored)[:25]
    if not options:
        await reply(interaction, "Шаблонов нет.")
        return
    view = SafeView(timeout=180)
    picker = discord.ui.Select(placeholder="Выбрать шаблон", options=[
        discord.SelectOption(label=name[:100], value=name[:100]) for name in options])

    async def selected(interaction):
        await guard(bot, interaction)
        name = picker.values[0]
        data = (await bot.call("templates", interaction.guild_id)).get(name, {"title": name, "kind": name})
        await interaction.response.send_modal(EventForm(bot, defaults=data, emergency=name == "Экстренный сбор"))
    picker.callback = selected
    view.add_item(picker)
    await reply(interaction, "Выберите шаблон. Для сохранения и удаления используйте /шаблон.", view)


async def update_panel(bot, guild, *, install=False):
    if not await bot.call("guild_enabled", guild.id):
        if install:
            raise ValueError("Сервер отключён.")
        return
    settings = await bot.call("settings", guild.id)
    channel_id = settings["channels"].get("control")
    if not channel_id:
        if install:
            raise ValueError("Не выбран канал управления сборами.")
        return
    existing = await bot.call("panel", guild.id)
    if not install and (not existing or existing["channel"] != channel_id):
        return
    from .channels import ChannelProblem, configured_text_channel
    try:
        channel = await configured_text_channel(bot, guild, channel_id, "control")
    except ChannelProblem:
        if install:
            raise
        return
    if channel.permissions_for(guild.default_role).view_channel:
        if install:
            raise ValueError("Закройте просмотр канала для @everyone в Discord.")
        return
    rows = await bot.call("events", guild.id, True)
    upcoming = next((row for row in rows if row["starts"] >= time.time()), None)
    from .workspace import attendance_rate, percentage
    report = await bot.call("analytics", guild.id)
    players = await bot.call("directory", guild.id)
    from .render import guild_style, control_embed
    style = guild_style(settings, "control")
    if style.get("assets"):
        await bot.resolve_assets(style)
    if style.get("local_images"):
        await bot.resolve_local_images(guild.id, style)
    embed = control_embed(style, {"active": len(rows), "people": len(players),
                          "attendance": percentage(attendance_rate(report)),
                          "next": event_label(upcoming) if upcoming else None})
    view = ControlView(bot, style["buttons"])
    if existing and existing["channel"] == channel_id:
        try:
            await channel.get_partial_message(existing["message"]).edit(embed=embed, view=view)
            return
        except discord.NotFound:
            if not install:
                return
    if install:
        async for candidate in channel.history(limit=100):
            if candidate.author.id == bot.user.id and any(
                getattr(component, "custom_id", "") == "garpi:control:new"
                for row in candidate.components for component in row.children
            ):
                await bot.call("panel", guild.id, channel.id, candidate.id)
                await candidate.edit(embed=embed, view=view)
                return
        message = await channel.send(embed=embed, view=view)
        await bot.call("panel", guild.id, channel.id, message.id)


async def maintenance(bot, now):
    try:
        for event in await bot.call("events", None, True):
            if not bot.get_guild(event["guild"]) or not await bot.call("guild_enabled", event["guild"]):
                continue
            config = await bot.call("registration", event["id"])
            if (not config["voice_minutes"] or not event["starts"] - config["check_before"] * 60
                    <= now <= event["starts"] + max(59, config["check_after"] * 60)):
                for key in list(bot.voice_seen):
                    if key[0] == event["id"]:
                        del bot.voice_seen[key]
                continue
            voice = bot.get_channel(config["voice"])
            if not voice:
                continue
            lineup = {row["member"] for row in await bot.call("lineup", event["id"]) if not row["reserved"]}
            present = lineup.intersection(member.id for member in voice.members)
            for key in list(bot.voice_seen):
                if key[0] == event["id"] and key[1] not in present:
                    del bot.voice_seen[key]
            for member in present:
                key = (event["id"], member)
                first = bot.voice_seen.setdefault(key, now)
                if now - first >= config["voice_minutes"] * 60:
                    try:
                        await bot.call("checkin", event["id"], member, "voice", now)
                    except ValueError:
                        continue
        for item in await bot.call("notifications", "discord"):
            try:
                event = await bot.call("event", item["event"])
                if not event or not await bot.call("guild_enabled", event["guild"]):
                    continue
                user = bot.get_user(item["member"]) or await bot.fetch_user(item["member"])
                text = NOTICES[item["kind"]]
                if item["kind"] == "rescheduled":
                    text += f" Новое начало · <t:{event['starts']}:F>."
                from .render import guild_style, notice_embed
                settings = await bot.call("settings", event["guild"])
                await user.send(embed=notice_embed(guild_style(settings, "notice"), event, text), allowed_mentions=QUIET)
            except discord.HTTPException:
                LOG.info("Личное уведомление Discord недоступно")
        if not getattr(bot, "last_panel_update", 0) or now - bot.last_panel_update >= 60:
            bot.last_panel_update = now
            for guild in bot.guilds:
                if not await bot.call("guild_enabled", guild.id):
                    continue
                try:
                    await update_panel(bot, guild)
                    settings = await bot.call("settings", guild.id)
                    local = datetime.fromtimestamp(now, ZoneInfo(settings["zone"]))
                    weekly = settings["channels"].get("stats")
                    if weekly and local.weekday() == 0:
                        channel = await bot.channel(weekly)
                        if (not channel.permissions_for(guild.default_role).view_channel
                                and await bot.call("weekly_claim", guild.id, local.date().isoformat())):
                            await channel.send(embed=card("ОТЧЁТ ЗА НЕДЕЛЮ", await statistics(bot, guild.id, 7)))
                except discord.HTTPException:
                    LOG.warning("Не удалось обновить панель или опубликовать отчёт Cramer")
    except (OSError, ValueError) as error:
        LOG.warning("Фоновая обработка Cramer (%s)", type(error).__name__)


def register_control(bot):
    tree = bot.tree

    @tree.command(name="центр_управления", description="Установить или обновить закрытую панель")
    @app_commands.guild_only()
    async def panel(interaction: discord.Interaction):
        await guard(bot, interaction, 3)
        await interaction.response.defer(ephemeral=True, thinking=True)
        lock = bot.event_lock(("panel", interaction.guild_id))
        async with lock:
            await update_panel(bot, interaction.guild, install=True)
        await reply(interaction, "Панель управления готова.")

    @tree.command(name="управление", description="Открыть управление конкретным сбором")
    @app_commands.guild_only()
    async def manage(interaction: discord.Interaction, номер: int):
        await show_event(bot, interaction, номер)

    @tree.command(name="шаблон", description="Применить, сохранить, скопировать или удалить шаблон")
    @app_commands.guild_only()
    @app_commands.choices(действие=[app_commands.Choice(name=label, value=value) for label, value in
                                  (("Применить", "use"), ("Сохранить из сбора", "save"),
                                   ("Копировать", "copy"), ("Удалить", "delete"))])
    async def template(interaction: discord.Interaction, действие: app_commands.Choice[str],
                       название: app_commands.Range[str, 1, 80], номер: int | None = None,
                       источник: str | None = None):
        await guard(bot, interaction, 1 if действие.value == "use" else 2)
        guild = interaction.guild_id
        if действие.value == "use":
            if номер:
                event = await bot.checked_event(interaction, номер, manage=True)
                data = dict(event) | await bot.call("registration", номер)
            else:
                data = (await bot.call("templates", guild)).get(название,
                        {"title": название, "kind": название})
            await interaction.response.send_modal(EventForm(bot, defaults=data))
        elif действие.value == "save":
            event = await bot.checked_event(interaction, номер, manage=True)
            data = dict(event) | await bot.call("registration", номер)
            await bot.call("edit_template", guild, название, data)
            await reply(interaction, "Шаблон сохранён.")
        elif действие.value == "copy":
            data = (await bot.call("templates", guild)).get(источник)
            if data is None:
                raise ValueError("Укажите существующий шаблон-источник.")
            await bot.call("edit_template", guild, название, data)
            await reply(interaction, "Шаблон скопирован.")
        else:
            async def commit(confirmed):
                await guard(bot, confirmed, 2)
                await bot.call("edit_template", guild, название, delete=True)
                await reply(confirmed, "Шаблон удалён.")
            await reply(interaction, "Удалить шаблон?", ConfirmView(interaction.user.id, commit))

    @tree.command(name="личное_дело", description="Просмотреть личное дело или отредактировать данные игрока")
    @app_commands.guild_only()
    async def profile(interaction: discord.Interaction, игрок: discord.Member | None = None,
                      ник: app_commands.Range[str, 1, 80] | None = None,
                      статический_id: app_commands.Range[str, 1, 32] | None = None):
        member = игрок or interaction.user
        if member.id != interaction.user.id or ник or статический_id:
            await guard(bot, interaction)
        guild = interaction.guild_id
        stored = await bot.call("profile", guild, member.id)
        if ник or статический_id:
            stored = await bot.call("profile", guild, member.id, ник or (stored["nickname"] if stored else ""),
                                    статический_id or (stored["static_id"] if stored else ""))
        history = await bot.call("report", guild, None, member.id)
        completed = [row for row in history if row["state"] == "completed" and row["eligible"]]
        rate = sum(row["present"] for row in completed)
        percentage_text = f"{rate / len(completed):.1%}" if completed else "Нет статистики"
        await reply(interaction, f"{member.mention} · {member.top_role.name}\n"
                    f"Игровой ник · {discord.utils.escape_markdown(stored['nickname']) if stored else '—'}\n"
                    f"Статический ID · {stored['static_id'] if stored else '—'}\n"
                    f"Доступных завершённых · {len(completed)}\n"
                    f"Регистраций · {sum(row['registered'] for row in history)}\n"
                    f"Посещено · {rate}\n"
                    f"Посещаемость · {percentage_text}\n"
                    f"Последнее мероприятие · {f'<t:{history[0]["starts"]}:d>' if history else '—'}\n"
                    + "\n".join(f"№{r['id']} · <t:{r['starts']}:d>" for r in history[:8]))
