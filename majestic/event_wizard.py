"""Private Discord drafts for standard events and capts."""
import time
from zoneinfo import ZoneInfo
from datetime import datetime

import discord

from .control import SafeModal, SafeView, add_button, create_event, guard, wizard_reply
from .store import Store, parse_event_time, registration_defaults


class DraftDetails(SafeModal, title="Данные сбора"):
    name = discord.ui.TextInput(label="Название", max_length=150)
    capacity = discord.ui.TextInput(label="Основных мест", max_length=3)
    description = discord.ui.TextInput(label="Описание", required=False, max_length=1500,
                                       style=discord.TextStyle.paragraph)
    place = discord.ui.TextInput(label="Место", required=False, max_length=250)

    def __init__(self, draft):
        super().__init__()
        self.draft, self.revision = draft, draft.revision
        self.name.default = draft.title or None
        self.capacity.default = str(draft.capacity)
        self.description.default = draft.description or None
        self.place.default = draft.place or None

    async def on_submit(self, interaction):
        await self.draft.check(interaction)
        if self.revision != self.draft.revision:
            raise ValueError("Откройте последнее сообщение мастера.")
        places = self.capacity.value.strip()
        if not places.isdecimal() or not 1 <= int(places) <= 500 or not self.name.value.strip():
            raise ValueError("Введите название и целое количество мест от 1 до 500.")
        self.draft.title = self.name.value.strip()
        self.draft.capacity = int(places)
        self.draft.description = self.description.value.strip()
        self.draft.place = self.place.value.strip()
        await self.draft.show(interaction)


class DraftTime(SafeModal, title="Начало сбора"):
    when = discord.ui.TextInput(label="Дата и время", placeholder="Сегодня 22:45 или Через 15", max_length=65)

    def __init__(self, draft):
        super().__init__()
        self.draft, self.revision = draft, draft.revision
        self.when.default = datetime.fromtimestamp(draft.starts, ZoneInfo(draft.settings["zone"])).strftime("%d.%m.%Y %H:%M")

    async def on_submit(self, interaction):
        await self.draft.check(interaction)
        if self.revision != self.draft.revision:
            raise ValueError("Откройте последнее сообщение мастера.")
        self.draft.starts = parse_event_time(self.when.value, self.draft.settings["zone"])
        await self.draft.show(interaction)


class EventDraft:
    def __init__(self, bot, interaction, settings, kind):
        self.bot, self.settings, self.kind = bot, settings, kind
        self.context = interaction.guild_id, interaction.user.id
        self.title = "Капт" if kind == "capt" else ""
        self.description = self.place = ""
        self.capacity, self.starts = 30, int(time.time())+900
        self.revision = 0
        self.done = False
        self.roles = [key for key in settings.get("family_roles", []) if key != interaction.guild_id]
        self.notify = [key for key in settings.get("capt_notification_roles" if kind == "capt" else "notification_roles", [])
                       if key != interaction.guild_id]
        channels = settings["channels"]
        self.channel = channels.get("capt" if kind == "capt" else "public", 0)
        self.voice = channels.get("capt_voice" if kind == "capt" else "voice", 0)

    async def check(self, interaction):
        if self.context != (interaction.guild_id, interaction.user.id) or self.done:
            raise ValueError("Этот черновик уже закрыт или принадлежит другому пользователю.")
        await guard(self.bot, interaction)

    def view(self):
        return SafeView(timeout=480)

    def bind(self, action):
        revision = self.revision

        async def run(interaction):
            if revision != self.revision:
                raise ValueError("Откройте последнее сообщение мастера.")
            await self.check(interaction)
            if revision != self.revision or self.done:
                raise ValueError("Мастер уже обновлён.")
            await action(interaction)
        return run

    def button(self, view, text, action, style=discord.ButtonStyle.secondary, *, row=None):
        add_button(view, text, self.bind(action), style, row=row)

    def routing(self):
        pings = ", ".join(f"<@&{key}>" for key in self.notify[:12]) or "без уведомления"
        return f"Канал: {f'<#{self.channel}>' if self.channel else 'не настроен'}\n" + (
            f"Войс: <#{self.voice}>\n" if self.voice else "Войс: не выбран\n") + f"Уведомления: {pings}"

    async def details(self, interaction):
        await interaction.response.send_modal(DraftDetails(self))

    async def custom(self, interaction):
        await interaction.response.send_modal(DraftTime(self))

    async def cancel(self, interaction):
        self.done = True
        await interaction.response.edit_message(content="Создание сбора отменено.", view=None)

    async def show(self, interaction):
        self.revision += 1
        view = self.view()

        def shortcut(minutes):
            async def choose(interaction):
                self.starts = int(time.time()) + minutes*60
                await self.show(interaction)
            return choose

        for minutes in (5,10,15,30):
            self.button(view, f"+{minutes} мин", shortcut(minutes), row=0)
        self.button(view, "Своё время", self.custom, row=0)
        self.button(view, "Название и описание", self.details, row=1)
        self.button(view, "Дополнительные настройки", self.advanced, row=1)
        self.button(view, "Отмена", self.cancel, row=2)
        self.button(view, "Предпросмотр", self.preview, discord.ButtonStyle.primary, row=2)
        await wizard_reply(interaction, f"**CRAMER | СОЗДАНИЕ {'КАПТА' if self.kind=='capt' else 'СБОРА'}**\n"
                    f"Название: {discord.utils.escape_markdown(self.title) or 'введите название'}\n"
                    f"Начало: <t:{self.starts}:F>\nОсновных мест: {self.capacity}\n"
                    f"{self.routing()}\n{self.description[:1250]}", view)

    async def advanced(self, interaction):
        self.revision += 1
        view = self.view()
        guild = interaction.guild

        def choose_roles(field, placeholder, row):
            existing = getattr(self, field)
            selector = discord.ui.RoleSelect(placeholder=placeholder, min_values=0, max_values=25, row=row,
                default_values=[role for key in existing[:25] if (role := guild.get_role(key)) is not None])

            async def selected(choose):
                if any(role.is_default() or role.is_bot_managed() for role in selector.values):
                    raise ValueError("Выберите доступные роли Discord.")
                setattr(self, field, [role.id for role in selector.values])
                await self.advanced(choose)
            selector.callback = self.bind(selected)
            view.add_item(selector)

        choose_roles("roles", "Допустимые роли", 0)
        choose_roles("notify", "Роли уведомлений", 1)
        voice = guild.get_channel(self.voice)
        channel = discord.ui.ChannelSelect(placeholder="Голосовой канал", min_values=0, max_values=1, row=2,
            channel_types=[discord.ChannelType.voice, discord.ChannelType.stage_voice],
            default_values=[voice] if voice else [])

        async def selected(choose):
            self.voice = channel.values[0].id if channel.values else 0
            await self.advanced(choose)
        channel.callback = self.bind(selected)
        view.add_item(channel)
        self.button(view, "Название, места, описание и место", self.details, row=3)
        self.button(view, "Назад", self.show, row=3)
        await wizard_reply(interaction, "**Дополнительные настройки**\nДопустимые роли дополняют общие требования семьи.\n"
                    + self.routing(), view)

    async def preview(self, interaction):
        Store.validate(self.title, self.description, self.starts, self.place, self.title[:80])
        self.revision += 1
        view = self.view()
        self.button(view, "Назад", self.show)
        self.button(view, "Отмена", self.cancel)
        self.button(view, "Опубликовать", self.publish, discord.ButtonStyle.success)
        await wizard_reply(interaction, f"**ПРЕДПРОСМОТР — {discord.utils.escape_markdown(self.title)}**\n"
                    f"Организатор: <@{self.context[1]}>\nНачало: <t:{self.starts}:F>\n"
                    f"Основных мест: {self.capacity}\n{self.routing()}\n{self.description[:1250]}", view)

    async def publish(self, interaction):
        self.done = True
        flags = getattr(getattr(interaction, "message", None), "flags", None)
        source_is_private = getattr(flags, "ephemeral", False)
        await interaction.response.defer(ephemeral=True, thinking=not source_is_private)
        settings = await self.bot.call("settings", self.context[0])
        data = dict(title=self.title, description=self.description, starts=self.starts, place=self.place,
                    kind=self.title[:80], event_type=self.kind, emergency=False, mandatory=False)
        config = registration_defaults(settings, self.starts)
        config.update(capacity=self.capacity, voice=self.voice, roles=self.roles, role=(self.notify or [0])[0])
        config["extras"].update(auto_check_close=settings["auto_check_close"], notification_roles=self.notify)
        try:
            await create_event(self.bot, interaction, data, config)
            if source_is_private:
                try:
                    await interaction.edit_original_response(view=None)
                except discord.HTTPException:
                    pass
        except ValueError:
            self.done = False
            raise


async def open_event_wizard(bot, interaction, kind):
    await guard(bot, interaction)
    settings = await bot.call("settings", interaction.guild_id)
    await EventDraft(bot, interaction, settings, kind).show(interaction)
