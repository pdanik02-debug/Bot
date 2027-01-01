import logging
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import discord
from discord import app_commands

from .bot import QUIET, feedback, missing_permissions, publish
from .store import parse_event_time, registration_defaults

LOG = logging.getLogger(__name__)
RED = 0xD93446
NOTICES = {"promoted": "Вы переведены из резерва в основной состав.",
           "reserve": "Вы переведены в резерв после изменения лимита.",
           "closed": "Регистрация закрыта.", "cancelled": "Сбор отменён.",
           "rescheduled": "Время сбора изменилось.", "remind": "Напоминание о сборе."}


def card(title, text):
    return discord.Embed(title=title.removeprefix("CRAMER | "), description=text or None, color=RED)


async def wizard_reply(interaction, text, view=None, *, embed=None, file=None):
    if getattr(interaction,"is_expired",lambda:False)():
        if file:
            file.close()
        return
    payload={"content":text,"view":view,"allowed_mentions":QUIET}
    if embed is not None:
        payload["embed"]=embed
    flags=getattr(getattr(interaction,"message",None),"flags",None)
    ephemeral=bool(getattr(flags,"ephemeral",False))
    response=interaction.response
    deferred_channel=response.is_done() and getattr(response,"type",None)==discord.InteractionResponseType.deferred_channel_message
    deferred_update=ephemeral and response.is_done() and getattr(response,"type",None)==discord.InteractionResponseType.deferred_message_update
    try:
        if deferred_channel or deferred_update:
            await interaction.edit_original_response(**payload,attachments=[file] if file else [])
        elif ephemeral and not response.is_done():
            await response.edit_message(**payload,**({"attachments":[file] if file else []} if embed is not None else {}))
        else:
            sender=interaction.followup.send if response.is_done() else response.send_message
            if embed is None and file is None:
                await sender(text,view=view,ephemeral=True,allowed_mentions=QUIET)
            else:
                await sender(**payload,ephemeral=True,**({"file":file} if file else {}))
    finally:
        if file:
            file.close()


async def reply(interaction, text, view=None):
    await wizard_reply(interaction,text,view)


def add_button(view, label, callback, style=discord.ButtonStyle.secondary, custom_id=None, row=None):
    item = discord.ui.Button(label=label, style=style, custom_id=custom_id, row=row)
    item.callback = callback
    view.add_item(item)
    return item


async def guard(bot, interaction, tier=1):
    if not interaction.guild_id or await bot.tier(interaction) < tier:
        raise ValueError("Недостаточно полномочий Cramer.")


def log_interaction_error(message,error):
    import traceback
    stack=" → ".join(f"{frame.name}:{frame.lineno}" for frame in traceback.extract_tb(error.__traceback__))
    LOG.warning("%s (%s) · %s",message,type(error).__name__,stack)


def can_report_interaction_error(interaction,error):
    if isinstance(error,discord.InteractionResponded) or getattr(error,"code",None) in (10015,10062,40060):
        return False
    response_type=getattr(interaction.response,"type",None)
    return response_type not in (discord.InteractionResponseType.channel_message,
                                 discord.InteractionResponseType.message_update,
                                 discord.InteractionResponseType.modal)


class SafeView(discord.ui.View):
    async def on_error(self, interaction, error, item):
        from .discord_response import report_error
        await report_error(interaction,error)


class SafeModal(discord.ui.Modal):
    async def on_error(self, interaction, error):
        from .discord_response import report_error
        await report_error(interaction,error)


class ControlView(SafeView):
    def __init__(self, bot, button_config=()):
        super().__init__(timeout=None)
        self.bot = bot
        for key, label in (
            ("new", "Создать сбор"), ("emergency", "Экстренный сбор"),
            ("active", "Активные сборы"), ("edit", "Редактировать сбор"),
            ("stats", "Статистика состава"), ("history", "История сборов"),
            ("settings", "Настройки"),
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
        await self.bot.require_owner(interaction.user.id)
        panel = await self.bot.call("panel", interaction.guild_id)
        if not panel or panel["message"] != interaction.message.id:
            raise ValueError("Откройте действующую панель управления.")
        if action not in ("active", "edit"):
            await guard(self.bot, interaction)
        if action in ("new", "emergency"):
            await interaction.response.send_modal(CreateEventForm(self.bot, emergency=action == "emergency"))
        elif action in ("active", "edit"):
            await choose_event(self.bot, interaction)
        elif action == "history":
            rows = await self.bot.call("event_cards",interaction.guild_id,history=True)
            completed=[row for row in rows if row["state"]!="active"]
            await reply(interaction, "\n".join(event_label(row) for row in completed[-10:][::-1]) or "Нет завершённых мероприятий")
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
    return f"{row['title']} · <t:{row['starts']}:f>"


async def choose_event(bot, interaction):
    rows = await bot.call("events", interaction.guild_id, True)
    visible = []
    for row in rows:
        try:
            await bot.checked_event(interaction, row["id"], manage=True)
        except ValueError:
            continue
        visible.append(row)
    hint = "Выберите сбор."
    if not visible:
        await reply(interaction, "У вас нет доступных активных сборов.")
        return
    view = SafeView(timeout=180)
    zone=ZoneInfo((await bot.call("settings",interaction.guild_id))["zone"])
    selector = discord.ui.Select(placeholder="Активные сборы", options=[
        discord.SelectOption(label=row["title"][:100], value=str(row["id"]),
                             description=datetime.fromtimestamp(row["starts"],zone).strftime("%d.%m · %H:%M"))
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
    starts = discord.ui.TextInput(label="Дата и время · ДД.ММ.ГГГГ ЧЧ:ММ", max_length=40)
    place = discord.ui.TextInput(label="Место встречи", max_length=250)

    def __init__(self, bot, *, emergency=False, event=None, defaults=None):
        super().__init__()
        self.bot, self.emergency, self.event = bot, emergency, event
        self.defaults = defaults or {}
        for name, item in (("title", self.name), ("description", self.description),
                           ("place", self.place)):
            item.default = self.defaults.get(name) or None

    async def on_submit(self, interaction):
        settings = await self.bot.call("settings", interaction.guild_id)
        starts = parse_event_time(self.starts.value, settings["zone"])
        data = dict(title=self.name.value, description=self.description.value, starts=starts,
                    place=self.place.value, kind=self.defaults.get("kind") or "Сбор")
        async with self.bot.event_lock(self.event):
            current = await self.bot.checked_event(interaction, self.event, manage=True)
            if not await self.bot.can_manage(interaction, current["organizer"]):
                raise ValueError("Право на редактирование сбора отозвано.")
            if await self.bot.call("edit", self.event, **data):
                await audit(self.bot, interaction, self.event, "Изменён сбор")
                self.bot.dirty.add(self.event)
        await reply(interaction, "Сведения сохранены.")


class CreateEventForm(SafeModal, title="Создание сбора"):
    name = discord.ui.TextInput(label="Название сбора", max_length=150)
    starts = discord.ui.TextInput(label="Когда состоится сбор?", placeholder="Сегодня 20:30 или Через 15", max_length=40)
    capacity = discord.ui.TextInput(label="Количество мест", default="30", max_length=3)
    description = discord.ui.TextInput(label="Описание (необязательно)", required=False,
                                       style=discord.TextStyle.paragraph, max_length=1500)

    def __init__(self, bot, *, emergency=False, defaults=None):
        super().__init__()
        self.bot, self.emergency = bot, emergency
        self.defaults = defaults or {}
        self.name.default = self.defaults.get("title")
        self.description.default = self.defaults.get("description")
        self.capacity.default = str(self.defaults.get("capacity", 30))

    async def on_submit(self, interaction):
        await guard(self.bot, interaction)
        await interaction.response.defer(ephemeral=True, thinking=True)
        await submit_event(self.bot, interaction, self.name.value, self.starts.value, self.capacity.value,
                           self.description.value, self.defaults, self.emergency)


async def submit_event(bot, interaction, title, when, capacity, description, defaults=None, emergency=False):
    defaults = defaults or {}
    settings = await bot.call("settings", interaction.guild_id)
    try:
        capacity = int(capacity)
    except ValueError:
        raise ValueError("Введите количество мест от 1 до 500.") from None
    if not 1 <= capacity <= 500:
        raise ValueError("Введите количество мест от 1 до 500.")
    starts = parse_event_time(when, settings["zone"])
    data = dict(title=title, starts=starts, description=description, emergency=emergency,
                event_type=defaults.get("event_type","regular"),
                kind=title[:80], place=defaults.get("place", ""), mandatory=False)
    capt = data["event_type"] == "capt"
    notify = settings.get("capt_notification_roles" if capt else "notification_roles", [])
    config = dict(capacity=capacity, roles=defaults.get("roles", settings.get("family_roles", [])),
                  role=defaults.get("role", (notify or [0])[0]),
                  voice=defaults.get("voice", settings["channels"].get("capt_voice" if capt else "voice", 0)))
    config.update(registration_defaults(settings, starts))
    config["extras"] = config.get("extras", {}) | {"auto_check_close": settings["auto_check_close"],
                          "notification_roles": notify if "role" not in defaults else []} | {
        key: defaults[key] for key in ("reserve_limit", "embed_color", "image") if key in defaults}
    channel = "каптов" if data["event_type"] == "capt" else "обычных сборов"
    async def publish_confirmed(confirmed):
        await create_event(bot, confirmed, data, config)
    await reply(interaction, f"**{discord.utils.escape_markdown(title)}** · <t:{starts}:F>\n"
                f"Мест: {capacity} · канал {channel}\n{description}",
                ConfirmView(interaction.user.id, publish_confirmed))


class ConfirmView(SafeView):
    def __init__(self, owner, action, *, private_update=False):
        super().__init__(timeout=120)
        self.owner, self.action = owner, action
        self.private_update = private_update
        self.used = False
        add_button(self, "Подтвердить", self.accept, discord.ButtonStyle.danger)
        add_button(self, "Отмена", self.cancel)

    async def accept(self, interaction):
        if interaction.user.id != self.owner or self.used:
            return await feedback(interaction, "Подтверждение недоступно.")
        self.used = True
        flags = getattr(getattr(interaction,"message",None),"flags",None)
        await interaction.response.defer(ephemeral=True, thinking=not (self.private_update and getattr(flags,"ephemeral",False)))
        await self.action(interaction)

    async def cancel(self, interaction):
        if interaction.user.id == self.owner and not self.used:
            self.used = True
            await interaction.response.edit_message(content="Действие отменено.", view=None)
        else:
            await feedback(interaction, "Подтверждение недоступно.")


def notification_roles(guild, identifiers, channel, bot, settings):
    roles = []
    for identifier in dict.fromkeys(identifiers):
        role = guild.get_role(identifier)
        if not role or role.is_default() or role.is_bot_managed():
            raise ValueError(f"Роль уведомлений {identifier} недоступна.")
        if not settings["test"] and not bot.role_mention(channel, role, True):
            raise ValueError(f"Канал #{channel.name} · бот не может упомянуть роль «{role.name}».")
        roles.append(role)
    return roles


async def create_event(bot, interaction, data, config, *, channel_id=None, request=None, preferences=None, capt_rates=None):
    await guard(bot, interaction)
    guild = interaction.guild
    settings = await bot.call("settings", guild.id)
    from .channels import configured_text_channel
    target = "capt" if data.get("event_type") == "capt" else "public"
    public = await configured_text_channel(bot,guild,channel_id or settings["channels"].get(target),target)
    notification_roles(guild, config.get("extras", {}).get("notification_roles", []), public, bot, settings)
    if config.get("voice") and not isinstance(guild.get_channel(config["voice"]), (discord.VoiceChannel, discord.StageChannel)):
        raise ValueError("Выбранный голосовой канал недоступен этому серверу.")
    role = guild.get_role(config.get("role", 0))
    if config.get("role") and (not role or role.is_default() or role.is_bot_managed()):
        raise ValueError("Выбранная роль уведомлений недоступна.")
    if role and not settings["test"] and not bot.role_mention(public, role, True):
        raise ValueError(f"Канал #{public.name} · бот не может упомянуть роль «{role.name}».")
    if not guild.chunked:
        await guild.chunk()
    allowed = set(config["roles"])
    if any(not (item:=guild.get_role(key)) or item.is_default() or item.is_bot_managed() for key in allowed):
        raise ValueError("Одна из сохранённых ролей доступа недоступна. Проверьте настройки.")
    family = set(settings.get("family_roles", [])) - {guild.id}
    members = [(m.id, m.display_name) for m in guild.members if not m.bot and not m.pending
               and (not allowed or allowed.intersection(item.id for item in m.roles))
               and family.intersection(item.id for item in m.roles)]
    eligible = {identifier for identifier, _ in members}
    member_roles = {member.id: [role.id for role in member.roles] for member in guild.members if member.id in eligible}
    number = await bot.call("create", guild=guild.id, channel=public.id, organizer=interaction.user.id,
                            role=role.id if role else 0, members=members, member_roles=member_roles,
                            registration=config,request=request,preferences=preferences,capt_rates=capt_rates,publish_pending=True,**data)
    from .discord_response import committed
    committed(interaction)
    await audit(bot, interaction, number, "Создан сбор")
    try:
        await publish(bot, number, public, role, settings)
    except (discord.HTTPException, OSError):
        await wizard_reply(interaction, None, embed=card("МЕРОПРИЯТИЕ СОХРАНЕНО", f"«{data['title']}». Обновление карточки ожидается."))
        return
    await bot.call("finish_discord_publish",guild.id,number)
    await wizard_reply(interaction,None,embed=card("ОПУБЛИКОВАНО",f"«{data['title']}» опубликован в {public.mention}."))


async def audit(bot, interaction, number, label, *, history=False):
    guild = interaction.guild_id
    await bot.call("audit", guild, number, interaction.user.id, label)
    settings = await bot.call("settings", guild)
    event = await bot.call("event", number)
    keys = ("audit", "history") if history else ("audit",)
    for key in keys:
        if not (channel_id := settings["channels"].get(key)) or (event and channel_id == event["channel"]):
            continue
        try:
            channel = await bot.channel(channel_id)
            if not channel.permissions_for(interaction.guild.default_role).view_channel:
                await channel.send(f"{event['title'] if event else 'Мероприятие'} · {label} · <@{interaction.user.id}>", allowed_mentions=QUIET)
        except (discord.HTTPException, OSError):
            LOG.warning("Не удалось отправить запись в канал %s", key)


async def show_event(bot, interaction, number):
    row = await bot.checked_event(interaction, number, manage=True)
    view = EventControl(bot, number, owner=interaction.user.id)
    config = await bot.call("registration", number)
    view.simple = row["event_type"]=="regular" and bool(config.get("rc4_finish_minutes"))
    view.closed = config["closed"]
    view.started = row["starts"] <= int(time.time())
    view.build()
    await wizard_reply(interaction,None,view,embed=card("УПРАВЛЕНИЕ СБОРОМ",event_label(row)))


class EventControl(SafeView):
    def __init__(self, bot, number, *, owner=None):
        super().__init__(timeout=240)
        self.bot, self.number, self.owner = bot, number, owner
        self.category = "Участники"
        self.simple = False
        self.closed = False
        self.started = False
        self.build()

    def build(self):
        self.clear_items()
        choices = {"Участники": (("late", "Добавить"), ("kick", "Исключить"), ("voice", "Кто в войсе"),
                                 ("remind", "Напомнить в ЛС"), ("to_main", "В основной"), ("to_reserve", "В резерв")),
                   "Настройки": (("edit", "Изменить сбор"), ("slots", "Основные места"), ("reserve_limit", "Места резерва")),
                   "Модераторы": (("add", "Добавить модератора"), ("remove", "Удалить модератора"))}
        if self.simple:
            rows = (
                ((("late","Добавить участника",discord.ButtonStyle.success),) if not self.closed else ())+
                (("kick","Исключить участника",discord.ButtonStyle.danger),),
                (("voice","Кто в войсе",discord.ButtonStyle.secondary),
                 ("remind","Напомнить в ЛС",discord.ButtonStyle.secondary)),
                () if self.closed else (("quiet","Закрыть регистрацию",discord.ButtonStyle.secondary),),
                (("completed","Завершить сбор",discord.ButtonStyle.secondary),
                 ("cancelled","Отменить сбор",discord.ButtonStyle.danger)),
            )
            for index,row in enumerate(rows):
                for key,caption,style in row:
                    async def action(interaction,key=key):
                        await self.handle(interaction,key)
                    add_button(self,caption,action,style,row=index)
            return
        picker = discord.ui.Select(placeholder="Категория управления", options=[
            discord.SelectOption(label=name, default=name == self.category) for name in choices])
        async def select(interaction):
            if self.owner is not None and interaction.user.id != self.owner:
                raise ValueError("Откройте собственное меню управления.")
            row = await self.bot.checked_event(interaction, self.number, manage=True)
            cfg = await self.bot.call("registration", self.number)
            self.closed, self.started = cfg["closed"], row["starts"] <= int(time.time())
            self.category = picker.values[0]
            self.build()
            await interaction.response.edit_message(view=self)
        picker.callback = select
        self.add_item(picker)
        actions = (("open", "Открыть регистрацию"),) if self.closed and not self.started and not self.simple else (
            (("tag", "Закрыть с тегом"), ("quiet", "Закрыть бесшумно")) if not self.closed else ())
        for key, caption in (*choices[self.category], *actions, ("completed", "Завершить сбор"), ("cancelled", "Отменить сбор")):
            async def action(interaction, key=key):
                await self.handle(interaction, key)
            add_button(self, caption, action, discord.ButtonStyle.danger if key == "cancelled" else discord.ButtonStyle.secondary)

    async def handle(self, interaction, key):
        bot, number = self.bot, self.number
        if self.owner is not None and interaction.user.id != self.owner:
            raise ValueError("Откройте собственное меню управления.")
        event = await bot.checked_event(interaction, number, manage=True)
        if key == "voice":
            config = await bot.call("registration", number)
            voice = interaction.guild.get_channel(config["voice"])
            if not voice:
                raise ValueError("Для сбора не назначен голосовой канал.")
            settings = await bot.call("settings",interaction.guild_id)
            family=set(settings.get("family_roles",()))-{interaction.guild_id}
            current = {m.id for m in voice.members if not m.bot and family.intersection(role.id for role in m.roles)}
            signed = {row["member"] for row in await bot.call("lineup", number)}
            groups = (("Записаны и присутствуют", signed & current), ("Записаны и отсутствуют", signed-current),
                      ("В канале без записи", current-signed))
            view=SafeView(timeout=240)
            async def back(current):
                await show_event(bot,current,number)
            add_button(view,"Назад",back)
            await wizard_reply(interaction,"\n".join(f"{label} ({len(ids)}) · " +
                        (" ".join(f"<@{member}>" for member in sorted(ids)[:20]) or "—")
                        for label, ids in groups),view)
        elif key == "completed" and event["event_type"] == "capt":
            from .capt_discord import finish_menu
            await finish_menu(bot, interaction, event)
        elif key == "edit":
            await interaction.response.send_modal(EventForm(bot, event=number, defaults=dict(event)))
        elif key in ("slots", "reserve_limit"):
            await interaction.response.send_modal(SlotsForm(bot, number, reserve=key == "reserve_limit"))
        elif key in ("add", "remove", "to_main", "to_reserve", "remind"):
            if key in ("add", "remove") and not await bot.can_manage(interaction,event["organizer"]):
                raise ValueError("Модераторов назначают и снимают создатель и руководство.")
            await interaction.response.send_modal(MemberSearch(bot, number, key))
        elif key in ("kick", "late"):
            await member_action_panel(bot,interaction,number,key)
        else:
            async def commit(confirmed):
                async with bot.event_lock(number):
                    row = await bot.checked_event(confirmed, number, manage=True)
                    if key in ("completed", "cancelled") and not await bot.can_manage(confirmed, row["organizer"]):
                        raise ValueError("Действие доступно коллеру сбора или руководству.")
                    if key in ("tag", "quiet", "open"):
                        changed = await bot.call("registration_state", number, confirmed.user.id, key)
                    else:
                        changed = await bot.call("transition", number, key)
                    if changed:
                        from .discord_response import committed
                        committed(confirmed)
                        bot.dirty.add(number)
                        await audit(bot, confirmed, number, {
                            "tag": "Закрыта запись с уведомлением", "quiet": "Запись закрыта бесшумно",
                            "open": "Запись открыта", "remind": "Назначено напоминание",
                            "completed": "Сбор завершён", "cancelled": "Сбор отменён",
                        }[key], history=key in ("completed", "cancelled"))
                        bot.dirty.add(number)
                await reply(confirmed, "Действие выполнено." if changed else "Состояние уже было изменено.")
            await reply(interaction, "Подтвердите действие для этого сбора.",
                        ConfirmView(interaction.user.id, commit))


class SlotsForm(SafeModal, title="Количество слотов"):
    capacity = discord.ui.TextInput(label="Новый лимит", max_length=3)

    def __init__(self, bot, event, *, reserve=False):
        super().__init__()
        self.bot, self.event, self.reserve = bot, event, reserve
        self.capacity.placeholder = "0–500, -1 без ограничения" if reserve else "1–500"

    async def on_submit(self, interaction):
        try:
            limit = int(self.capacity.value)
        except ValueError:
            raise ValueError("Укажите целое число.") from None
        if not (-1 if self.reserve else 1) <= limit <= 500:
            raise ValueError("Лимит за пределами допустимого диапазона.")

        async def commit(confirmed):
            async with self.bot.event_lock(self.event):
                await self.bot.checked_event(confirmed, self.event, manage=True)
                config = await self.bot.call("registration", self.event)
                keys = ("roles", "voice", "check_before", "check_after", "closes")
                values = {key: config[key] for key in keys}
                if self.reserve:
                    rows = await self.bot.call("lineup", self.event)
                    if limit >= 0 and sum(row["reserved"] for row in rows) > limit:
                        raise ValueError("Сначала освободите нужное число мест резерва.")
                    extras = {key: config[key] for key in ("intervals", "embed_color", "image", "auto_check_close") if key in config}
                    values["extras"] = extras | {"reserve_limit": limit if limit >= 0 else None}
                await self.bot.call("set_registration", self.event, confirmed.user.id,
                                    capacity=config["capacity"] if self.reserve else limit, confirm=True, **values)
                self.bot.dirty.add(self.event)
            await reply(confirmed, "Лимит сохранён.")
        await reply(interaction, "Подтвердить изменение лимита резерва?" if self.reserve else
                    "Игроки сверх нового лимита будут переведены в резерв. Подтвердить?",
                    ConfirmView(interaction.user.id, commit))


def in_event_voice(guild, member, voice):
    state=guild.voice_states.get(member)
    return bool(state and state.channel and state.channel.id==voice)


class MemberSearch(SafeModal, title="Участники сбора"):
    query = discord.ui.TextInput(label="Ник или Static ID", required=False, max_length=80)

    def __init__(self, bot, event, action):
        super().__init__()
        self.bot, self.event, self.action = bot, event, action

    async def on_submit(self, interaction):
        bot, number, action = self.bot, self.event, self.action
        event = await bot.checked_event(interaction, number, manage=True)
        if action in ("add", "remove") and not await bot.can_manage(interaction, event["organizer"]):
            raise ValueError("Модераторов назначают и снимают создатель и руководство.")
        assigned = set(await bot.call("moderators", number)) if action == "remove" else set()
        players = await bot.call("lineup", number)
        query = self.query.value.strip().casefold()
        matches = [row for row in players if query in f"{row['name']} {row['static_id']}".casefold()
                   and (action != "remove" or row["member"] in assigned)
                   and (action != "to_main" or row["reserved"])
                   and (action != "to_reserve" or not row["reserved"])]
        if action=="remind":
            voice=(await bot.call("registration",number))["voice"]
            if not voice or not isinstance(interaction.guild.get_channel(voice),(discord.VoiceChannel,discord.StageChannel)):
                raise ValueError("Укажите действующий голосовой канал сбора.")
            matches=[row for row in matches if not in_event_voice(interaction.guild,row["member"],voice)]
        if not matches:
            return await reply(interaction, "Участники по этому запросу не найдены.")
        view = SafeView(timeout=120)
        owner = interaction.user.id
        picker = discord.ui.Select(options=[discord.SelectOption(
            label=f"{row['name']} · {row['static_id'] or 'без Static ID'}"[:100], value=str(row["member"]))
            for row in matches[:25]], max_values=min(len(matches),25) if action in ("add","remove") else 1)

        async def selected(choose):
            if choose.user.id != owner:
                raise ValueError("Это меню открыто другим пользователем.")
            chosen = [int(value) for value in picker.values]

            async def commit(confirmed):
                async with bot.event_lock(number):
                    latest = await bot.checked_event(confirmed, number, manage=True)
                    if action in ("add","remove"):
                        if not await bot.can_manage(confirmed, latest["organizer"]):
                            raise ValueError("Назначение модераторов запрещено.")
                        await bot.call("assign_moderators", number, confirmed.user.id, chosen, action == "add")
                    elif action in ("to_main","to_reserve"):
                        await bot.call("move_player", number,chosen[0],confirmed.user.id,reserve=action == "to_reserve")
                    else:
                        if chosen[0] not in {row["member"] for row in await bot.call("lineup",number)}:
                            raise ValueError("Участник покинул сбор.")
                        recipient = confirmed.guild.get_member(chosen[0]) or await confirmed.guild.fetch_member(chosen[0])
                        voice=(await bot.call("registration",number))["voice"]
                        if not voice or not isinstance(confirmed.guild.get_channel(voice),(discord.VoiceChannel,discord.StageChannel)):
                            raise ValueError("Укажите действующий голосовой канал сбора.")
                        if in_event_voice(confirmed.guild,recipient.id,voice):
                            raise ValueError("Участник уже находится в голосовом канале сбора.")
                        attempt=await bot.call("claim_event_reminder",number,recipient.id,int(time.time()))
                        if not attempt:
                            raise ValueError("Напоминание уже отправлялось недавно.")
                        try:
                            await recipient.send(f"Напоминание о сборе «{latest['title']}» · <t:{latest['starts']}:F>",
                                                 allowed_mentions=QUIET)
                        except discord.Forbidden:
                            raise ValueError("Участник не принимает личные сообщения от бота.") from None
                        await bot.call("audit", latest["guild"], number, confirmed.user.id, f"Личное напоминание · {chosen[0]}")
                    bot.dirty.add(number)
                await reply(confirmed, "Действие выполнено.")
            targets=", ".join(row["name"] for row in matches if row["member"] in chosen)
            prompt=f"Отправить личное напоминание: {targets}?" if action=="remind" else "Подтвердить действие?"
            await wizard_reply(choose,prompt,ConfirmView(owner,commit,private_update=True))

        picker.callback = selected
        view.add_item(picker)
        await reply(interaction, "Выберите участников." + (" Уточните поиск для остальных результатов." if len(matches)>25 else ""), view)


async def member_action_panel(bot,interaction,number,action,page=0,query=""):
    event=await bot.checked_event(interaction,number,manage=True)
    scope=interaction.guild_id,interaction.user.id
    lineup=await bot.call("lineup",number)
    signed={row["member"] for row in lineup}
    if action=="late":
        settings=await bot.call("settings",event["guild"])
        family=set(settings.get("family_roles",()))-{event["guild"]}
        allowed=set((await bot.call("registration",number))["roles"])
        members=[(m.id,m.display_name) for m in interaction.guild.members if not m.bot and not m.pending and m.id not in signed
                 and family.intersection(role.id for role in m.roles)
                 and (not allowed or allowed.intersection(role.id for role in m.roles))]
    else:
        members=[(row["member"],f"{row['name']} · {row['static_id'] or 'без Static ID'}") for row in lineup]
    people=sorted((p for p in members if query.casefold() in p[1].casefold()),key=lambda p:(p[1].casefold(),p[0]))
    view=SafeView(timeout=900)
    async def check(current):
        if (current.guild_id,current.user.id)!=scope:
            raise ValueError("Откройте собственное меню управления.")
        await bot.checked_event(current,number,manage=True)
    page=max(0,min(page,(len(people)-1)//20))
    visible=people[page*20:(page+1)*20]
    if visible:
        select=discord.ui.Select(placeholder="Участник",
            options=[discord.SelectOption(label=name[:100],value=str(identifier)) for identifier,name in visible])
        async def apply(current):
            await check(current)
            identifier=int(select.values[0])
            if action=="late":
                from .desktop_actions import eligible_event_member
                member=await eligible_event_member(bot,current.guild,number,identifier)
                await bot.call("signup",number,member.id,member.display_name,[role.id for role in member.roles],added_by=scope[1])
            elif not await bot.call("leave",number,identifier,scope[1]):
                raise ValueError("Игрок уже покинул состав.")
            bot.dirty.add(number)
            await member_action_panel(bot,current,number,action,page,query)
        select.callback=apply
        view.add_item(select)
    def turn(target):
        async def navigate(current):
            await check(current)
            await member_action_panel(bot,current,number,action,target,query)
        return navigate
    if page:
        add_button(view,"‹",turn(page-1))
    if len(people)>(page+1)*20:
        add_button(view,"›",turn(page+1))
    async def search(current):
        await check(current)
        from .payout_discord import InputForm
        async def entered(submitted,term):
            await check(submitted)
            await member_action_panel(bot,submitted,number,action,query="" if term=="*" else term)
        await current.response.send_modal(InputForm("Найти участника",(("term","Ник или Static ID (* — все)",query or "*",80),),entered))
    async def back(current):
        await check(current)
        await show_event(bot,current,number)
    add_button(view,"Поиск",search)
    add_button(view,"Назад",back)
    await wizard_reply(interaction,None,view,embed=card("ВЫБОР УЧАСТНИКА",
        "Добавить в состав" if action=="late" else "Исключить из состава"))


class MemberActionView(SafeView):
    def __init__(self, bot, number, action):
        super().__init__(timeout=120)
        select = discord.ui.UserSelect(placeholder="Участник", min_values=1, max_values=1)

        async def selected(interaction):
            member = select.values[0]

            async def commit(confirmed):
                async with bot.event_lock(number):
                    row = await bot.checked_event(confirmed, number, manage=True)
                    if action == "kick":
                        await bot.call("leave", number, member.id, confirmed.user.id)
                        bot.dirty.add(number)
                    elif action == "late":
                        if not isinstance(member, discord.Member) or member.bot or member.pending or member.guild.id != row["guild"]:
                            raise ValueError("Выберите участника этого Discord-сервера.")
                        await bot.call("signup", number, member.id, member.display_name,
                                       [role.id for role in member.roles], added_by=confirmed.user.id)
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
    summary=await bot.call("attendance_summary",guild,end-days*86400,end)
    from .workspace import percentage
    lines=[f"**{title}** · Проведено {row['events']} · Явка {percentage(row['rate'])} "
           f"({row['attended']}/{row['eligible']}) · Сборы без данных о допуске {row['unknown']}"
           for kind,title in (("regular","Обычные сборы"),("capt","Капты")) if (row:=summary[kind])]
    return f"Последние {days} дн.\n"+"\n".join(lines)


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
        await interaction.response.send_modal(CreateEventForm(bot, defaults=data, emergency=name == "Экстренный сбор"))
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
        for item in await bot.call("notifications", "discord"):
            try:
                event = await bot.call("event", item["event"])
                if not event or not await bot.call("guild_enabled", event["guild"]):
                    continue
                settings = await bot.call("settings", event["guild"])
                kind = item["kind"]
                if event["state"] != "active" or (kind != "closed" and not settings.get("private_reminders_enabled", False)):
                    continue
                user = bot.get_user(item["member"]) or await bot.fetch_user(item["member"])
                if kind.startswith("private:"):
                    text = f"Начало сбора · <t:{event['starts']}:R>."
                elif kind in NOTICES:
                    text = NOTICES[kind]
                else:
                    continue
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
                    settings = await bot.call("settings", guild.id)
                    local = datetime.fromtimestamp(now, ZoneInfo(settings["zone"]))
                    weekly = settings["channels"].get("stats")
                    if weekly and local.weekday() == 0:
                        channel = await bot.channel(weekly)
                        if (weekly != settings["channels"].get("public") and not channel.permissions_for(guild.default_role).view_channel
                                and await bot.call("weekly_claim", guild.id, local.date().isoformat())):
                            await channel.send(embed=card("ОТЧЁТ ЗА НЕДЕЛЮ", await statistics(bot, guild.id, 7)))
                except discord.HTTPException:
                    LOG.warning("Не удалось обновить панель или опубликовать отчёт Cramer")
    except (OSError, ValueError) as error:
        LOG.warning("Фоновая обработка Cramer (%s)", type(error).__name__)


def register_control(bot):
    tree = bot.tree

    @tree.command(name="центр_управления", description="Показать настройки владельца")
    @app_commands.guild_only()
    async def panel(interaction: discord.Interaction):
        from .discord_roster import owner_menu
        await owner_menu(bot,interaction)

    @tree.command(name="управление", description="Открыть управление конкретным сбором")
    @app_commands.guild_only()
    @app_commands.rename(номер="мероприятие")
    async def manage(interaction: discord.Interaction, номер: int):
        event=await bot.checked_event(interaction,номер,active_only=False)
        if event["event_type"]=="capt" and event["state"]=="completed":
            from .capt_discord import manage_results
            return await manage_results(bot,interaction,номер)
        await show_event(bot, interaction, номер)

    @manage.autocomplete("номер")
    async def manageable(interaction:discord.Interaction,current:str):
        from .bot import suggest_events
        return await suggest_events(bot,interaction,current,manager=True)

    @tree.command(name="шаблон", description="Применить, сохранить, скопировать или удалить шаблон")
    @app_commands.guild_only()
    @app_commands.rename(номер="мероприятие")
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
            await interaction.response.send_modal(CreateEventForm(bot, defaults=data))
        elif действие.value == "save":
            event = await bot.checked_event(interaction, номер, manage=True, active_only=False)
            data = dict(event) | await bot.call("registration", номер)
            await bot.call("edit_template", guild, название, data)
            await reply(interaction, "Шаблон сохранён.")
        elif действие.value == "copy":
            data = (await bot.call("templates", guild)).get(источник)
            if data is None:
                raise ValueError("Укажите существующий шаблон-источник.")
            await bot.call("edit_template", guild, название, data, create_only=True)
            await reply(interaction, "Шаблон скопирован.")
        else:
            async def commit(confirmed):
                await guard(bot, confirmed, 2)
                await bot.call("edit_template", guild, название, delete=True)
                await reply(confirmed, "Шаблон удалён.")
            await reply(interaction, "Удалить шаблон?", ConfirmView(interaction.user.id, commit))

    @template.autocomplete("номер")
    async def template_events(interaction:discord.Interaction,current:str):
        from .bot import suggest_events
        return await suggest_events(bot,interaction,current,manager=True)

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
        history = await bot.call("report",guild,None,member.id,statistics=True)
        from .workspace import percentage
        aggregate=await bot.call("attendance_summary",guild,0,2**62,member=member.id)
        lines=[f"{label}: {percentage(aggregate[kind]['rate'])} · "
               f"{aggregate[kind]['attended']}/{aggregate[kind]['eligible']} · "
               f"Посещений {aggregate[kind]['visits']} · Без снимка {aggregate[kind]['unknown']}"
               for kind,label in (("regular","Обычные сборы"),("capt","Капты"))]
        await reply(interaction, f"{member.mention} · {member.top_role.name}\n"
                    f"Игровой ник · {discord.utils.escape_markdown(stored['nickname']) if stored else '—'}\n"
                    f"Статический ID · {stored['static_id'] if stored else '—'}\n"+"\n".join(lines)
                    +"\n"+"\n".join(f"{r['title']} · <t:{r['starts']}:f>"
                                   for r in history if r["state"]=="completed" and r["present"])[:850])
