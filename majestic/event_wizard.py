"""Private Discord drafts for standard events and capts."""
import time
from zoneinfo import ZoneInfo
from datetime import datetime
from uuid import uuid4

import discord

from .control import SafeModal, SafeView, add_button, card, create_event, guard, wizard_reply
from .capt_results import combat_number
from .store import Store, parse_event_time, registration_defaults


class DraftDetails(SafeModal, title="Данные сбора"):
    name = discord.ui.TextInput(label="Название", max_length=150)
    description = discord.ui.TextInput(label="Описание", required=False, max_length=1500,
                                       style=discord.TextStyle.paragraph)
    place = discord.ui.TextInput(label="Место", required=False, max_length=250)

    def __init__(self, draft):
        super().__init__()
        self.draft, self.revision = draft, draft.revision
        self.name.default = draft.title or None
        self.description.default = draft.description or None
        self.place.default = draft.place or None

    async def on_submit(self, interaction):
        await self.draft.check(interaction)
        if self.revision != self.draft.revision:
            raise ValueError("Откройте последнее сообщение мастера.")
        if not self.name.value.strip():
            raise ValueError("Введите название мероприятия.")
        self.draft.title = self.name.value.strip()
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


class Composition(SafeModal,title="Состав мероприятия"):
    capacity=discord.ui.TextInput(label="Основных мест",max_length=3)
    reserve=discord.ui.TextInput(label="Резерв: пусто — без лимита, 0 — выключить",required=False,max_length=3)
    priority=discord.ui.TextInput(label="Приоритеты сервера: да / нет",max_length=3)

    def __init__(self,draft):
        super().__init__()
        self.draft,self.revision=draft,draft.revision
        self.capacity.default=str(draft.capacity)
        self.reserve.default=str(draft.reserve) if draft.reserve is not None else None
        self.priority.default="да" if draft.priority else "нет"

    async def on_submit(self,interaction):
        draft=self.draft
        await draft.check(interaction,self.revision)
        capacity=combat_number(self.capacity.value,500)
        reserve=combat_number(self.reserve.value,500) if self.reserve.value.strip() else None
        value=self.priority.value.strip().casefold()
        if not capacity or value not in ("да","нет"):
            raise ValueError("Укажите 1–500 основных мест и включение приоритетов: да или нет.")
        draft.capacity,draft.reserve,draft.priority=capacity,reserve,value=="да"
        await draft.show(interaction)


class Rates(SafeModal,title="Индивидуальные ставки капта"):
    kills=discord.ui.TextInput(label="Ставка за килл",max_length=10)
    damage=discord.ui.TextInput(label="Ставка за 500 урона",max_length=10)

    def __init__(self,draft):
        super().__init__()
        self.draft,self.revision=draft,draft.revision
        self.kills.default,self.damage.default=map(str,draft.rates())

    async def on_submit(self,interaction):
        await self.draft.check(interaction,self.revision)
        await self.draft.check_rates(interaction)
        self.draft.individual=(combat_number(self.kills.value),combat_number(self.damage.value))
        await self.draft.payout(interaction)


class Timing(SafeModal,title="Интервалы мероприятия"):
    duration=discord.ui.TextInput(label="Завершение после закрытия (5 или 10 мин)",max_length=2)

    def __init__(self,draft):
        super().__init__()
        self.draft,self.revision=draft,draft.revision
        self.duration.default=str(draft.finish_minutes)

    async def on_submit(self,interaction):
        await self.draft.check(interaction,self.revision)
        minutes=combat_number(self.duration.value,10)
        if minutes not in (5,10):
            raise ValueError("Выберите 5 или 10 минут.")
        self.draft.finish_minutes=minutes
        await self.draft.advanced(interaction)


class EventDraft:
    def __init__(self, bot, interaction, settings, kind, preferences=None):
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

        self.reserve=None
        self.finish_minutes=5
        self.priority=settings.get(("capt_priorities" if kind=="capt" else "rank_priorities")+"_enabled",False)
        self.close_before=settings["registration_close_before"] if settings["auto_registration_close"] else 0
        self.check_before,self.check_after=settings["check_before"],settings["check_after"]
        fields=("title","description","place","capacity","reserve","priority","roles","notify","channel",
                "voice","finish_minutes")
        self.preference_fields=fields
        for key in fields:
            if preferences and key in preferences:
                setattr(self,key,preferences[key])
        saved_rates=(preferences or {}).get("individual")
        self.individual=tuple(saved_rates) if saved_rates and kind=="capt" else None
        self.request=uuid4().hex

    async def check(self, interaction, revision=None):
        if self.context != (interaction.guild_id, interaction.user.id) or self.done or revision is not None and revision!=self.revision:
            raise ValueError("Этот черновик уже закрыт или принадлежит другому пользователю.")
        await guard(self.bot, interaction)
        if revision is not None and revision!=self.revision:
            raise ValueError("Черновик уже обновлён.")

    def view(self):
        return SafeView(timeout=1800)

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

    async def persist(self):
        snapshot={key:getattr(self,key) for key in (*self.preference_fields,"individual","starts")}
        await self.bot.call("event_draft",*self.context,self.kind,self.request,self.revision,snapshot)

    async def cancel(self, interaction):
        self.done = True
        await self.bot.call("event_draft",*self.context,self.kind,self.request,self.revision,delete=True)
        await wizard_reply(interaction,None,embed=card("СОЗДАНИЕ ОТМЕНЕНО","Публикация отменена."))

    async def show(self, interaction):
        self.revision += 1
        await self.persist()
        view = self.view()

        def shortcut(minutes):
            async def choose(interaction):
                self.starts = int(time.time()) + minutes*60
                await self.show(interaction)
            return choose

        for minutes in (5,10,15,30):
            self.button(view, f"+{minutes} мин", shortcut(minutes), row=0)
        self.button(view, "Своё время", self.custom, row=0)
        self.button(view, "Название" if self.kind=="capt" else "Мероприятие", self.details, row=1)
        if self.kind=="capt":
            self.button(view, "Состав", self.composition, row=1)
        self.button(view, "Настройки", self.advanced, row=1)
        if self.kind=="capt":
            self.button(view,"Выплаты",self.payout,row=1)
        self.button(view, "Отмена", self.cancel, discord.ButtonStyle.danger,row=2)
        self.button(view, "Предпросмотр", self.preview, discord.ButtonStyle.primary, row=2)
        counts=f"Лимит: {self.capacity} · Завершение через {self.finish_minutes} мин после закрытия."
        if self.kind=="capt":
            counts+=f"\nРезерв: {self.reserve if self.reserve is not None else 'без лимита'} · Отметки: <t:{self.starts-300}:t>"
        rates=f"\nКилл: {self.rates()[0]:,} $ · 500 урона: {self.rates()[1]:,} $" if self.kind=="capt" else ""
        embed=card("СОЗДАНИЕ КАПТА" if self.kind=="capt" else "СОЗДАНИЕ СБОРА",
                   f"**{discord.utils.escape_markdown(self.title) or 'Введите название'}**\nНачало: <t:{self.starts}:F>\n"
                   f"{counts}\n{self.routing()}{rates}\n{self.description[:1150]}")
        await wizard_reply(interaction,None,view,embed=embed)

    async def composition(self,interaction):
        await interaction.response.send_modal(Composition(self))

    def rates(self):
        return self.individual or (self.settings["capt_rate"],self.settings["capt_damage_rate"])

    async def check_rates(self,interaction):
        if await self.bot.tier(interaction)<2:
            raise ValueError("Индивидуальные ставки доступны руководству.")

    async def payout(self,interaction):
        self.revision+=1
        await self.persist()
        view=self.view()
        async def edit(current):
            await self.check_rates(current)
            await current.response.send_modal(Rates(self))
        async def reset(current):
            await self.check_rates(current)
            self.individual=None
            await self.payout(current)
        if await self.bot.tier(interaction)>=2:
            self.button(view,"Изменить ставки",edit)
            self.button(view,"Сбросить к глобальным",reset)
        self.button(view,"Назад",self.show)
        kill,damage=self.rates()
        await wizard_reply(interaction,None,view,embed=card("ВЫПЛАТЫ ЗА КАПТ",
            f"За килл: {kill:,} $\nЗа 500 урона при 0 киллов: {damage:,} $\n"
            f"Источник: {'индивидуальные' if self.individual else 'глобальные'}. Только победа. Суммы не складываются."))

    async def advanced(self, interaction):
        self.revision += 1
        await self.persist()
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
        publish=discord.ui.ChannelSelect(placeholder="Канал публикации",min_values=1,max_values=1,row=3,
            channel_types=[discord.ChannelType.text],
            default_values=[target] if (target:=guild.get_channel(self.channel)) else [])
        async def choose_channel(current):
            identifier=publish.values[0].id
            await self.destination(current,identifier)
            self.channel=identifier
            await self.advanced(current)
        publish.callback=self.bind(choose_channel)
        view.add_item(publish)
        async def timing(current):
            await current.response.send_modal(Timing(self))
        self.button(view,"Интервалы",timing,row=4)
        self.button(view,"Назад",self.show,row=4)
        await wizard_reply(interaction,None,view,embed=card("НАСТРОЙКИ МЕРОПРИЯТИЯ",self.routing()))

    async def destination(self,interaction,identifier):
        from .channels import configured_text_channel
        from .control import notification_roles
        fresh=await self.bot.call("settings",interaction.guild_id)
        mode="capt" if self.kind=="capt" else "public"
        target=await configured_text_channel(self.bot,interaction.guild,identifier,mode)
        if identifier!=fresh["channels"].get(mode) and not target.permissions_for(interaction.user).send_messages:
            raise ValueError("У вас нет права публиковать в выбранном канале.")
        notification_roles(interaction.guild,self.notify,target,self.bot,fresh)
        return target

    def payload(self,settings):
        data=dict(title=self.title,description=self.description,starts=self.starts,place=self.place,
                  kind=self.title[:80],event_type=self.kind,emergency=False,mandatory=False)
        config=registration_defaults(settings,self.starts)
        config.update(capacity=self.capacity,voice=self.voice,roles=self.roles,role=(self.notify or [0])[0],
                      closes=self.starts if self.kind=="capt" else None,check_before=5,check_after=0)
        config["extras"].update(auto_check_close=False,notification_roles=self.notify,
                                reserve_limit=self.reserve if self.kind=="capt" else 0,
                                priority_enabled=self.priority if self.kind=="capt" else False,
                                rc4_finish_minutes=self.finish_minutes,at_start=self.kind=="capt")
        return data,config

    async def preview(self, interaction):
        Store.validate(self.title, self.description, self.starts, self.place, self.title[:80])
        await self.destination(interaction,self.channel)
        from .render import event_embed, guild_style
        self.settings=await self.bot.call("settings",interaction.guild_id)
        data,config=self.payload(self.settings)
        if self.kind=="capt":
            config["display_rates"]=self.rates()
        embed=event_embed(data | {"id":0,"organizer":self.context[1],"state":"active"},
                          config | config["extras"] | {"closed":False},[],guild_style(self.settings,"public"))
        self.revision += 1
        await self.persist()
        view = self.view()
        self.button(view,"Назад",self.show)
        self.button(view,"Отмена",self.cancel,discord.ButtonStyle.danger)
        self.button(view,"Опубликовать",self.publish,discord.ButtonStyle.success)
        await wizard_reply(interaction,f"Предпросмотр публикации в <#{self.channel}>\n"+self.routing(),view,embed=embed)

    async def publish(self, interaction):
        self.done = True
        flags = getattr(getattr(interaction, "message", None), "flags", None)
        source_is_private = getattr(flags, "ephemeral", False)
        await interaction.response.defer(ephemeral=True, thinking=not source_is_private)
        try:
            if self.individual is not None:
                await self.check_rates(interaction)
            await self.destination(interaction,self.channel)
            settings=await self.bot.call("settings",self.context[0])
            data,config=self.payload(settings)
            await create_event(self.bot,interaction,data,config,channel_id=self.channel,request=self.request,
                               preferences={key:getattr(self,key) for key in (*self.preference_fields,"individual")},
                               capt_rates=self.individual)
            await self.bot.call("event_draft",*self.context,self.kind,self.request,self.revision,delete=True)
        except ValueError:
            self.done = False
            raise


async def open_event_wizard(bot, interaction, kind):
    await guard(bot, interaction)
    settings = await bot.call("settings", interaction.guild_id)
    preferences=await bot.call("event_preferences",interaction.guild_id,interaction.user.id,kind)
    if preferences.get("individual") and await bot.tier(interaction)<2:
        preferences.pop("individual")
    draft=EventDraft(bot,interaction,settings,kind,preferences)
    saved=await bot.call("event_draft",*draft.context,kind)
    if saved:
        draft.request,previous,data=saved
        draft.revision=previous+1
        for key in draft.preference_fields:
            if key in data:
                setattr(draft,key,data[key])
        draft.starts=data["starts"]
        if kind=="capt" and data.get("individual") and await bot.tier(interaction)>=2:
            draft.individual=tuple(data["individual"])
        view=draft.view()
        draft.button(view,"Продолжить",draft.show,discord.ButtonStyle.success)
        draft.button(view,"Отменить черновик",draft.cancel,discord.ButtonStyle.danger)
        return await wizard_reply(interaction,None,view,embed=card("ЧЕРНОВИК СОХРАНЁН",
            f"{draft.title or 'Мероприятие'} · <t:{draft.starts}:f>. При необходимости измените время."))
    await draft.show(interaction)
