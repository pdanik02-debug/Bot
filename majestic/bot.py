import asyncio
from collections import OrderedDict
from datetime import datetime
import sqlite3
import logging
import os
import time
from weakref import WeakValueDictionary
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .store import parse_event_time

LOG = logging.getLogger(__name__)
THEMES = {"Красный": 0xD93446}
STATUS = {"yes": "Буду", "no": "Не буду", "late": "Опоздаю", None: "Без ответа"}
STATES = {"active": "Открыт", "cancelled": "Отменён", "completed": "Завершён"}
QUIET = discord.AllowedMentions.none()


class EventView(discord.ui.View):
    def __init__(self, bot, event, kind="public", style=None, *, check_available=True, legacy=False, modern=None, capture=False):
        super().__init__(timeout=None)
        from .render import defaults, publication_buttons
        self.bot = bot
        self.event = event
        for action, label, color, emoji in publication_buttons(kind,style or defaults(kind),
                                                                modern=modern,capture=capture,legacy=legacy):
            if action=="status":
                from .capt_status import add_status_button
                add_status_button(self,bot,event)
                continue
            if action=="roster":
                from .discord_roster import add_roster_button
                add_roster_button(self,bot,event)
                continue
            button = discord.ui.Button(label=label, style=discord.ButtonStyle(color), emoji=emoji,
                                       custom_id=f"garpi:{event}:{action}", disabled=(action == "check" and not check_available) or (action == "join" and kind == "closed"))

            async def callback(interaction, action=action):
                if action == "manage":
                    from .control import show_event
                    try:
                        await show_event(bot, interaction, event)
                    except ValueError as error:
                        await feedback(interaction, str(error))
                    return
                if capture:
                    from .capt_status import personal_capture
                    return await personal_capture(bot,interaction,event,action=action)
                received=time.perf_counter()
                await interaction.response.defer()
                LOG.info("Кнопка события · этап ACK %.0f мс",(time.perf_counter()-received)*1000)
                try:
                    message = await bot.player_action(interaction.guild, event, interaction.user, action)
                except ValueError as exc:
                    await bot.personal_status(interaction,event,str(exc),error=True)
                else:
                    from .discord_response import committed
                    committed(interaction)
                    await bot.personal_status(interaction,event,message)
                finally:
                    LOG.info("Кнопка события · полный ответ %.0f мс",(time.perf_counter()-received)*1000)

            button.callback = callback
            self.add_item(button)

    async def on_error(self, interaction, error, item):
        from .discord_response import report_error
        await report_error(interaction,error)


async def feedback(interaction, message):
    if getattr(interaction,"is_expired",lambda:False)():
        return
    send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
    try:
        await send(message, ephemeral=True, allowed_mentions=QUIET)
    except (discord.NotFound,discord.InteractionResponded):
        return


class FamilyBot(commands.Bot):
    def __init__(self, store, state=lambda _: None, *, test_guild=None):
        intents = discord.Intents(guilds=True, members=True, voice_states=True,
                                  presences=os.getenv("CRAMER_DISCORD_PRESENCES")=="1")
        super().__init__(command_prefix=commands.when_mentioned, intents=intents, allowed_mentions=QUIET)
        self.store = store
        self.test_guild = test_guild
        self.set_state = state
        self.locks = WeakValueDictionary()
        self.dirty = set()
        self.personal_messages = OrderedDict()
        self.card_updates = {}
        self.missing_cards = set()
        self.card_jobs = {}
        self.card_gate = asyncio.Semaphore(4)
        self.stats_refresh_at = 0
        self.hub_signatures = {}
        self.stats_labels = {}
        self.refreshed_recruitment_cards = set()
        self.telegram = None
        self.tree.interaction_check = self.check_app_guild
        register(self)
        from .control import register_control
        register_control(self)
        from .service_discord import register_services
        register_services(self)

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
        if method == "guild_enabled" and self.test_guild is not None and args[0] != self.test_guild:
            return False
        return await asyncio.to_thread(getattr(self.store, method), *args, **kwargs)

    async def setup_hook(self):
        from .capt_discord import CaptView
        pending = set(await self.call("capt_sync_pending"))
        for event in await self.call("events", self.test_guild):
            if event["message"]:
                if event["state"] == "active":
                    from .discord_roster import add_roster_button
                    view=EventView(self,event["id"],legacy=True,capture=event["event_type"]=="capt")
                    if event["event_type"]!="capt":
                        add_roster_button(view,self,event["id"])
                    self.add_view(view,message_id=event["message"])
                    self.dirty.add(event["id"])
                elif event["event_type"] == "capt" and event["state"] == "completed":
                    from .discord_roster import add_roster_button
                    view=CaptView(self,event["id"])
                    from .capt_status import add_status_button
                    add_status_button(view,self,event["id"])
                    add_roster_button(view,self,event["id"])
                    self.add_view(view,message_id=event["message"])
                    if event["id"] in pending:
                        self.dirty.add(event["id"])
        from .service_discord import ServicePanel, ReviewPanel
        self.add_view(ServicePanel(self,"recruitment"))
        from .finance_rc4 import finance_view
        from .statistics_rc4 import statistics_view
        self.add_view(finance_view(self,persistent=True))
        self.add_view(statistics_view(self))
        from .discipline_discord import persistent_discipline_view
        self.add_view(persistent_discipline_view(self))
        from .staff_statistics import statistics_staff_view
        self.add_view(statistics_staff_view(self))
        from .leave_discord import leave_view
        self.add_view(leave_view(self))
        from .custom_panels import panel_view
        for panel in await self.call("custom_panels", self.test_guild):
            self.add_view(panel_view(self, panel["id"], panel["config"], panel["revision"]),
                          message_id=panel["message"])
        from .family_hub import hub_view
        self.add_view(hub_view(self))
        self.add_view(ReviewPanel(self))
        from .personnel_discord import PromotionButton
        self.add_dynamic_items(PromotionButton)
        self.reminders.start()

    async def on_guild_join(self, guild):
        if self.test_guild is not None and guild.id != self.test_guild:
            await self.close()
            self.set_state("Посторонний сервер в TEST. Подключение остановлено.")
            return
        await self.call("remember_guild", guild.id, guild.name)
        self.set_state("Подключён")

    async def on_guild_remove(self, guild):
        self.set_state("Подключён")

    async def update_member_profiles(self, guild, *, members=None, departed=()):
        from .discord_profiles import sync_directory
        if guild.unavailable or not await self.call("guild_enabled", guild.id):
            return
        async with self.event_lock(("directory", guild.id)):
            try:
                await sync_directory(self, guild, members=members, departed=departed)
            except (OSError, ValueError):
                LOG.warning("Состав Discord временно недоступен для сервера %s", guild.id)

    async def on_member_join(self, member):
        from .discord_logs import observe_member
        await observe_member(self,member,True)
        await self.update_member_profiles(member.guild, members=[member])
        await self.sync_rank_members(member.guild, [member])

    async def on_member_remove(self, member):
        from .discord_logs import observe_member
        await observe_member(self,member,False)
        await self.update_member_profiles(member.guild, members=[], departed=[member.id])
        if await self.call("guild_enabled", member.guild.id):
            self.dirty.update(await self.call("sync_signup_roles", member.guild.id, {member.id: []}))

    async def reconcile_recruitment_membership(self,guild,members):
        if guild.unavailable or not await self.call("guild_enabled",guild.id):
            return
        settings=await self.call("settings",guild.id)
        roles=set(settings["family_roles"])-{guild.id}
        matched=[member.id for member in members if not member.bot and not member.pending
                 and roles.intersection(role.id for role in member.roles)]
        await self.call("accept_recruitment_by_membership",guild.id,matched)

    async def on_member_update(self, before, after):
        if before.roles != after.roles:
            from .personnel_discord import observe_rank
            await observe_rank(self,before,after)
            await self.sync_rank_members(after.guild, [after])
            await self.reconcile_recruitment_membership(after.guild,[after])
        await self.update_member_profiles(after.guild, members=[after])

    async def on_voice_state_update(self,member,before,after):
        if member.bot or member.guild.unavailable or not await self.call("guild_enabled",member.guild.id):
            return
        previous, current = (getattr(item.channel, "id", None) for item in (before, after))
        if previous != current:
            await self.call("voice_transition", member.guild.id, member.id, previous, current)
        config=(await self.call("settings",member.guild.id)).get("recruitment",{})
        waiting=config.get("waiting_voice") or config.get("voice")
        was=getattr(before.channel,"id",None)==waiting
        now=getattr(after.channel,"id",None)==waiting
        if waiting and was != now:
            await self.call("recruitment_voice_state",member.guild.id,member.id,"waiting" if now else "left",waiting)

    async def on_user_update(self, before, after):
        for guild in self.guilds:
            if member := guild.get_member(after.id):
                await self.update_member_profiles(guild, members=[member])

    async def on_raw_message_delete(self,payload):
        if not payload.guild_id or not await self.call("guild_enabled",payload.guild_id):
            return
        saved=await self.call("service_panel",payload.guild_id,"family_hub")
        if saved and (saved["channel"],saved["message"])==(payload.channel_id,payload.message_id):
            self.hub_signatures.pop(payload.guild_id,None)
            self.stats_refresh_at=0

    async def on_guild_channel_create(self, channel):
        self.set_state("Подключён")

    async def on_guild_channel_update(self, before, after):
        self.set_state("Подключён")

    async def on_guild_channel_delete(self, channel):
        self.set_state("Подключён")

    async def on_guild_role_create(self, role):
        self.set_state("Подключён")

    async def on_guild_role_update(self, before, after):
        await self.update_member_profiles(after.guild)
        self.set_state("Подключён")

    async def on_guild_role_delete(self, role):
        await self.sync_rank_members(role.guild, excluded=role.id)
        await self.update_member_profiles(role.guild)
        self.set_state("Подключён")

    async def sync_rank_members(self, guild, members=None, *, excluded=None):
        if not await self.call("guild_enabled", guild.id):
            return
        players = {member.id: [role.id for role in member.roles if role.id != excluded]
                   for member in (guild.members if members is None else members)}
        self.dirty.update(await self.call("sync_signup_roles", guild.id, players, excluded))

    async def on_ready(self):
        if self.test_guild is not None and {guild.id for guild in self.guilds} != {self.test_guild}:
            await self.close()
            self.set_state("Список серверов TEST изменился. Подключение остановлено.")
            return
        self.set_state("Подключён")
        for guild in self.guilds:
            await self.call("remember_guild", guild.id, guild.name)
            if not await self.call("guild_enabled", guild.id):
                continue
            if not guild.unavailable and await self.call("voice_route", guild.id):
                current = {member.id: member.voice.channel.id for member in guild.members
                           if not member.bot and member.voice and member.voice.channel}
                await self.call("voice_reconcile", guild.id, current)
            if guild.chunked and not guild.unavailable:
                await self.sync_rank_members(guild)
                await self.reconcile_recruitment_membership(guild,guild.members)
            await self.update_member_profiles(guild)
            if not guild.unavailable and guild.id not in self.refreshed_recruitment_cards:
                await self.call("queue_text_recruitment_cards",guild.id)
                self.refreshed_recruitment_cards.add(guild.id)
            from .service_discord import refresh_recruitment_panel
            try:
                await refresh_recruitment_panel(self,guild)
            except (discord.HTTPException,OSError,ValueError):
                LOG.warning("Не удалось обновить сохранённую панель рекрутинга на сервере %s",guild.id)
        try:
            self.tree.remove_command("шаблон")
            if self.test_guild is None:
                await self.tree.sync()
            else:
                target = discord.Object(id=self.test_guild)
                self.tree.copy_global_to(guild=target)
                await self.tree.sync(guild=target)
            LOG.info("Команды Discord синхронизированы")
        except discord.HTTPException:
            LOG.warning("Не удалось синхронизировать команды Discord")

    async def on_resumed(self):
        self.set_state("Подключён")
        try:
            events = await self.call("events", self.test_guild, True)
            self.dirty.update(event["id"] for event in events if event["message"])
        except sqlite3.OperationalError:
            LOG.warning("Не удалось восстановить очередь обновления карточек после подключения")

    async def on_disconnect(self):
        self.set_state("Переподключение")

    async def close(self):
        self.reminders.cancel()
        await super().close()

    async def checked_event(self, interaction, number, *, manage=False, active_only=True):
        if interaction.guild_id is None:
            raise ValueError("Действие доступно только на сервере.")
        await self.require_guild(interaction.guild_id)
        event = await self.call("event", number, interaction.guild_id)
        if not event:
            raise ValueError("Сбор не найден на этом сервере.")
        if manage:
            if active_only and event["state"] != "active":
                raise ValueError("Управление доступно только для активного сбора.")
            if not (await self.can_manage(interaction, event["organizer"])
                    or event["state"] == "active" and await self.call("manager", number, interaction.user.id)):
                raise ValueError("У вас нет полномочий для управления этим сбором.")
        return event

    async def system_owner_id(self):
        configured = await self.call("owner_id")
        if configured:
            return configured
        application = self.application or await self.application_info()
        return application.owner.id if application.owner else 0

    async def require_owner(self, member):
        if not member or member != await self.system_owner_id():
            raise ValueError("Глобальные настройки доступны только владельцу Cramer.")

    async def tier(self, interaction):
        await self.require_guild(interaction.guild_id)
        settings = await self.call("settings", interaction.guild_id)
        owner = await self.call("owner_id")
        if not owner and self.application and self.application.owner:
            owner = self.application.owner.id
        if owner and interaction.user.id == owner:
            return 3
        roles = {role.id for role in interaction.user.roles} - {interaction.guild_id}
        access = settings["access"]
        if interaction.user.guild_permissions.manage_guild or roles.intersection(access.get("admin", [])):
            return 3
        if roles.intersection(access.get("lead", [])):
            return 2
        if roles.intersection(access.get("caller", []) + [settings["organizer_role"],settings.get("personnel_duties",{}).get("caller")]):
            return 1
        return 0

    async def can_manage(self, interaction, organizer=None):
        tier = await self.tier(interaction)
        return tier >= 2 or (organizer is None and tier >= 1) or organizer == interaction.user.id

    async def personal_status(self,interaction,event,message,*,error=False):
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True, thinking=False)
        guild, player = interaction.guild_id, interaction.user.id
        key = (guild,event,player)
        async with self.event_lock(("personal",key)):
            now = time.monotonic()
            old = self.personal_messages.get(key)
            if not error:
                row = await self.call("event",event,guild)
                if row:
                    state = next((p for p in await self.call("event_detail",event) if p["member"]==player),None)
                    text = "Вы не записаны на сбор." if not state else (
                        ("Вы в резерве." if state["reserved"] else "Вы в основном составе.")
                        + (" Готовность подтверждена." if state["ready"] else "")
                        + (" Фактическая отметка сохранена." if state["present"] else ""))
                    if row["event_type"]=="capt" and row["state"]=="completed" and state:
                        capt = await self.call("capt_detail",guild,event)
                        record = next((p for p in capt["players"] if p["member"]==player),None)
                        if record and record["kills"] is not None:
                            text += f" Киллы: {record['kills']}."
                    message = text
            if old and old[1] == message:
                self.personal_messages.move_to_end(key)
                return
            if old and old[0] > now and old[2]:
                try:
                    await old[2].edit(content=message, allowed_mentions=QUIET)
                except discord.HTTPException:
                    pass
                else:
                    self.personal_messages[key] = (old[0],message,old[2])
                    return
            if getattr(interaction,"is_expired",lambda:False)():
                return
            try:
                sent = await interaction.followup.send(message, ephemeral=True, allowed_mentions=QUIET,wait=True)
            except (discord.NotFound,discord.InteractionResponded):
                return
            self.personal_messages[key] = (now+840,message,sent)
            self.personal_messages.move_to_end(key)
            if len(self.personal_messages)>1500:
                self.personal_messages.popitem(last=False)

    def queue_card(self,number):
        self.dirty.add(number)
        if number in self.card_jobs or not self.is_ready():
            return
        async def worker():
            queued=time.perf_counter()
            try:
                await asyncio.sleep(.18)
                async with self.card_gate:
                    LOG.info("Карточка события · очередь %.0f мс",(time.perf_counter()-queued)*1000)
                    await self.refresh(number)
            except (discord.NotFound,discord.Forbidden):
                self.dirty.discard(number)
                LOG.warning("Не удалось обновить карточку события %s",number)
            except (discord.HTTPException,OSError,sqlite3.OperationalError):
                self.dirty.add(number)
            finally:
                self.card_jobs.pop(number,None)
        self.card_jobs[number]=asyncio.create_task(worker())

    async def player_action(self, guild, number, member, action):
        if not guild or not await self.call("guild_enabled", guild.id) or not (event:=await self.call("event", number, guild.id)):
            raise ValueError("Сбор не найден на этом сервере.")
        if member.bot or member.pending:
            raise ValueError("Регистрация доступна участникам сервера.")
        started=time.perf_counter()
        async with self.event_lock(number):
            locked=time.perf_counter()
            settings = await self.call("settings", guild.id)
            family = set(settings.get("family_roles", [])) - {guild.id}
            if action == "join" and not {role.id for role in member.roles}.intersection(family):
                raise ValueError("Требуется роль участника семьи.")
            if action == "join":
                reserve = await self.call("signup", number, member.id, member.display_name,
                                          {role.id for role in member.roles})
                message = "Вы в резерве." if reserve else "Вы в основном составе."
            elif action == "leave":
                left = await self.call("leave", number, member.id)
                message = "Вы покинули сбор." if left else "Вы не записаны на этот сбор."
            elif action=="ready" and (event["event_type"]=="capt" or (await self.call("registration",number)).get("rc4_finish_minutes")):
                await self.call("ready",number,member.id)
                message="Готовность подтверждена."
            elif action == "ready":
                if await self.call("has_replacement_offer", number, member.id):
                    await self.call("accept_replacement", number, member.id)
                    message = "Предложенное место занято. Теперь можно отметиться."
                else:
                    method, saved = await self.call("mark_player", number, member.id)
                    if method == "ready":
                        message = "Готовность подтверждена." if saved else "Вы уже подтвердили готовность."
                    else:
                        message = "Фактическая отметка сохранена." if saved else "Вы уже отметились."
            elif action == "offer":
                await self.call("accept_replacement", number, member.id)
                message = "Предложенное место занято. Теперь можно отметиться."
            elif action == "check":
                checked = await self.call("checkin", number, member.id)
                message = "Фактическая отметка сохранена." if checked else "Вы уже отметились."
            else:
                raise ValueError("Неизвестное действие.")
            self.queue_card(number)
        LOG.info("Кнопка события · ожидание %.0f мс · БД %.0f мс",(locked-started)*1000,(time.perf_counter()-locked)*1000)
        return message

    async def presentation(self,event):
        from .render import event_embed, event_kind, guild_style, status_text
        from .discord_roster import add_roster_button
        settings=await self.call("settings",event["guild"])
        config=await self.call("registration",event["id"])
        kind=event_kind(event,config)
        players=[dict(row) for row in await self.call("event_detail",event["id"])]
        style=guild_style(settings,kind)
        if style.get("assets"):
            await self.resolve_assets(style)
        if style.get("local_images"):
            await self.resolve_local_images(event["guild"],style)
        view=None
        description=None
        if event["state"]=="active":
            if event["event_type"]=="capt" and config.get("rc4_finish_minutes"):
                rates=await self.call("capt_detail",event["guild"],event["id"])
                config["display_rates"]=(rates["rate"],rates["damage_rate"])
            modern=event["event_type"] if config.get("rc4_finish_minutes") else None
            window=modern!="capt" or event["starts"]-300<=time.time()<config.get("auto_finish_due",float("inf"))
            view=EventView(self,event["id"],kind,style,modern=modern,check_available=window,capture=event["event_type"]=="capt")
        if event["event_type"]=="capt" and event["state"]=="completed":
            from .capt_discord import CaptView
            from .capt_results import OUTCOMES
            capt=await self.call("capt_detail",event["guild"],event["id"])
            results={p["member"]:p for p in capt["players"]}
            for player in players:
                if p:=results.get(player["member"]):
                    player.update(kills=p["kills"],static_id=p["historic_static"] or player["static_id"])
            opened=bool(capt["outcome"] and not capt["approved"] and not capt["intake_closed"] and not capt["sheet_state"] and not capt["legacy_paid"])
            description=OUTCOMES.get(capt["outcome"],"Ожидает исхода")+(" · Приём результатов открыт" if opened else " · Приём закрыт")
            if opened:
                description+=f"\nСдали {sum(p['kills'] is not None for p in results.values())}/{len(results)}"
            if capt["rc4_review"] and capt["intake_closed"] and not capt["approved"]:
                description+=" · Ожидает утверждения"
            if capt["damage_rate"] is not None and capt["outcome"]:
                description += (f"\nУчастники: {sum(not p['reserved'] for p in players)} · Отметились: {len(results)}"
                                f"\nКиллы: {sum(p['kills'] or 0 for p in results.values())} · "
                                f"Урон: {sum(p['damage'] or 0 for p in results.values()):,} · Начислено: "
                                f"{sum(p['amount'] for p in results.values()):,} $" if capt["approved"] else "\nНачисления появятся после утверждения.")
            view=CaptView(self,event["id"],disabled=not opened)
        if view and (event["event_type"]!="capt" or event["state"]!="active"):
            if event["event_type"]=="capt":
                from .capt_status import add_status_button
                add_status_button(view,self,event["id"])
            add_roster_button(view,self,event["id"])
        embed=event_embed(event,config|{"named_roster":True,"discord_compact":True},players,style)
        if description:
            embed.add_field(name="Капт завершён" if capt["outcome"] else "Результат капта",value=description,inline=False)
        modern_regular=event["event_type"]=="regular" and bool(config.get("rc4_finish_minutes"))
        status=({"public":"Регистрация открыта","closed":"Регистрация закрыта",
                 "completed":"Завершён","cancelled":"Отменён"}.get(kind, "") if modern_regular else status_text(style,kind))
        return {"embed":embed,"view":view,"content":status}

    async def embed(self, event):
        return (await self.presentation(event))["embed"]

    async def resolve_local_images(self, guild, style):
        from pathlib import Path
        settings = await self.call("settings", guild)
        channel_id = settings["channels"].get("control")
        if not channel_id or channel_id == settings["channels"].get("public"):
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

    async def remove_extra_cards(self, event, channel):
        known = await self.call("event_pages", event["id"])
        for page, message_id in known.items():
            try:
                await channel.get_partial_message(message_id).delete()
            except discord.NotFound:
                pass
            await self.call("event_pages", event["id"], page)

    async def channel(self, channel_id):
        return self.get_channel(channel_id) or await self.fetch_channel(channel_id)

    async def refresh(self, number):
        started=time.perf_counter()
        self.dirty.discard(number)
        regular_revision = await self.call("regular_card_revision",number)
        event = await self.call("event", number)
        if not event or not await self.call("guild_enabled", event["guild"]):
            self.dirty.discard(number)
            return
        capt_revision = None
        if event["event_type"] == "capt" and event["state"] == "completed":
            capt_revision = (await self.call("capt_detail",event["guild"],number))["revision"]
        if event["message"] and event["message"] not in self.missing_cards:
            channel = await self.channel(event["channel"])
            message = channel.get_partial_message(event["message"])
            payload = await self.presentation(event)
            import hashlib
            digest = hashlib.sha256(repr((event["message"],payload["embed"].to_dict(),payload["content"],
                        payload["view"].to_components() if payload["view"] else None)).encode()).digest()
            try:
                if digest != self.card_updates.get(number):
                    if isinstance(message,discord.PartialMessage):
                        payload["attachments"] = []
                    editing=time.perf_counter()
                    await message.edit(**payload, allowed_mentions=QUIET)
                    LOG.info("Карточка события · REST редактирование %.0f мс",(time.perf_counter()-editing)*1000)
                    self.card_updates[number] = digest
                await self.remove_extra_cards(event, channel)
                if event["state"] != "active" and not await self.call("event",number,include_hidden=True):
                    await self.call("message",number,event["message"])
            except discord.NotFound:
                self.missing_cards.add(event["message"])
                LOG.info("Исходное сообщение события №%s удалено. История сохранена.",number)
        if regular_revision is not None:
            await self.call("regular_card_delivered",number,regular_revision)
        if capt_revision is not None:
            await self.call("capt_synced",number,capt_revision)
        LOG.info("Карточка события · полный путь %.0f мс",(time.perf_counter()-started)*1000)
        if self.telegram:
            await self.telegram.refresh(event)

    @tasks.loop(seconds=15, reconnect=True)
    async def reminders(self):
        try:
            await self.reminder_tick()
        except sqlite3.OperationalError:
            LOG.warning("SQLite временно недоступна. Очередь будет проверена в следующем цикле.")

    async def reminder_tick(self):
        from .reset_discord import reconcile_resets
        from .discord_logs import reconcile_discord_logs
        await reconcile_resets(self)
        now = int(time.time())
        self.dirty.update(await self.call("auto_close", now))
        self.dirty.update(await self.call("auto_finish", now))
        self.dirty.update(await self.call("queued_regular_cards"))
        # Time alone can open the marking buttons even if nobody clicks a card.
        self.dirty.update(await self.call("capt_windows_open",now))
        if now>=self.stats_refresh_at:
            self.stats_refresh_at=now+90
            from .statistics_rc4 import refresh_statistics
            for guild in self.guilds:
                if await self.call("guild_enabled",guild.id):
                    try:
                        await refresh_statistics(self,guild)
                    except (ValueError,discord.HTTPException,OSError):
                        LOG.warning("Панель статистики не обновилась")
                    from .personnel_discord import maintenance as maintain_personnel
                    try:
                        await maintain_personnel(self,guild,now)
                    except (ValueError,discord.HTTPException,OSError):
                        LOG.warning("Очередь RC11 ожидает Discord")
                    from .family_hub import refresh_hub
                    try:
                        await refresh_hub(self,guild)
                    except (ValueError,discord.HTTPException,OSError):
                        LOG.warning("Family Hub временно не обновился")
        changes, _ = await self.call("process_replacements", now)
        self.dirty.update(changes)
        from .service_discord import publish_review
        for guild_id, number in await self.call("recruitment_pending_messages"):
            guild = self.get_guild(guild_id)
            if guild and await self.call("guild_enabled",guild_id):
                try:
                    async with self.event_lock(("application",guild_id,number)):
                        await publish_review(self,guild,number)
                except (discord.HTTPException,OSError,ValueError):
                    LOG.warning("Заявка %s ожидает отправки рекрутерам",number)
        await reconcile_discord_logs(self)
        from .control import maintenance
        await maintenance(self, now)
        for event, slot in await asyncio.to_thread(lambda: list(self.store.pending(now, private=True))):
            async with self.event_lock(event["id"]):
                if await self.call("claim", event["id"], event["revision"], f"private:{slot}", now):
                    await self.call("notify_private_reminder", event["id"], slot)
        for number in sorted(self.dirty-self.card_jobs.keys())[:12]:
            try:
                await self.refresh(number)
            except (discord.NotFound, discord.Forbidden):
                self.dirty.discard(number)
                LOG.warning("Сообщение сбора №%s недоступно", number)
            except (discord.HTTPException, OSError):
                self.dirty.add(number)
                LOG.warning("Повтор обновления сбора №%s отложен", number)

    @reminders.before_loop
    async def wait_for_discord(self):
        await self.wait_until_ready()

    @staticmethod
    def role_mention(channel, role, enabled):
        return role.mention if enabled and role and not role.is_default() and (
            role.mentionable or channel.permissions_for(channel.guild.me).mention_everyone) else ""


async def suggest_events(bot,interaction,current,*,manager=False,active=None,regular=False):
    if not interaction.guild_id or not await bot.call("guild_enabled",interaction.guild_id):
        return []
    rows=await bot.call("events",interaction.guild_id,active)
    zone=ZoneInfo((await bot.call("settings",interaction.guild_id))["zone"])
    query=str(current).casefold()
    choices=[]
    for row in reversed(rows):
        if query not in row["title"].casefold() or (regular and (row["event_type"]!="regular" or row["state"]!="completed")):
            continue
        if manager and not await bot.can_manage(interaction,row["organizer"]):
            if row["state"]!="active" or not await bot.call("manager",row["id"],interaction.user.id):
                continue
        choices.append(app_commands.Choice(name=f"{row['title'][:75]} · {datetime.fromtimestamp(row['starts'],zone):%d.%m %H:%M}",
                                          value=row["id"]))
        if len(choices)==25:
            break
    return choices


def register(bot):
    tree = bot.tree

    @tree.error
    async def on_error(interaction, error):
        from .discord_response import report_error
        await report_error(interaction,error)

    @tree.command(name="сбор", description="Создать и опубликовать сбор")
    @app_commands.guild_only()
    async def create(interaction: discord.Interaction):
        from .event_wizard import open_event_wizard
        await open_event_wizard(bot, interaction, "regular")

    @tree.command(name="капт", description="Создать капт в отдельном канале")
    @app_commands.guild_only()
    async def create_capt(interaction: discord.Interaction):
        from .event_wizard import open_event_wizard
        await open_event_wizard(bot, interaction, "capt")

    @tree.command(name="выплата", description="Получить приватный файл выплаты за завершённый сбор")
    @app_commands.guild_only()
    @app_commands.rename(номер="мероприятие")
    async def contract(interaction: discord.Interaction, номер: int):
        async def authorize(current):
            event = await bot.checked_event(current, номер)
            if event["state"] != "completed" or not await bot.can_manage(current, event["organizer"]):
                raise ValueError("Выплата доступна создателю завершённого сбора и руководству.")

        await authorize(interaction)
        await interaction.response.defer(ephemeral=True, thinking=True)
        from .discord_profiles import sync_directory
        async with bot.event_lock(("directory", interaction.guild_id)):
            if not interaction.guild.chunked:
                await interaction.guild.chunk()
            await sync_directory(bot, interaction.guild)
        from .service_discord import confirm_contract
        await confirm_contract(bot, interaction, номер, authorize)

    @contract.autocomplete("номер")
    async def finished_contracts(interaction:discord.Interaction,current:str):
        return await suggest_events(bot,interaction,current,manager=True,active=False,regular=True)

    @tree.command(name="опубликовать_сбор", description="Восстановить публикацию сохранённого сбора")
    @app_commands.guild_only()
    @app_commands.rename(номер="мероприятие")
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
        await feedback(interaction, "Публикация сбора восстановлена.")

    @tree.command(name="состав",description="Показать полный состав события в личном меню")
    @app_commands.guild_only()
    @app_commands.rename(номер="мероприятие")
    async def event_roster(interaction:discord.Interaction,номер:int):
        from .discord_roster import roster
        await roster(bot,interaction,номер)

    @tree.command(name="сборы", description="Показать предстоящие сборы")
    @app_commands.guild_only()
    async def upcoming(interaction: discord.Interaction):
        rows = await bot.call("events", interaction.guild_id, True)
        lines = [f"{discord.utils.escape_markdown(row['title'])} · <t:{row['starts']}:f>"
                 for row in rows if row["starts"] >= time.time()]
        if not lines:
            await feedback(interaction, "Предстоящих сборов нет.")
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        for first in range(0, min(len(lines), 30), 6):
            await feedback(interaction, "\n".join(lines[first:first + 6]))

    @tree.command(name="изменить_сбор", description="Изменить сведения о сборе или перенести его")
    @app_commands.guild_only()
    @app_commands.rename(номер="мероприятие")
    async def edit(interaction: discord.Interaction, номер: int, название: str | None = None,
                   описание: str | None = None, время: str | None = None,
                   место: str | None = None):
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with bot.event_lock(номер):
            row = await bot.checked_event(interaction, номер, manage=True)
            settings = await bot.call("settings", interaction.guild_id)
            try:
                starts = parse_event_time(время, settings["zone"]) if время else row["starts"]
            except ValueError as exc:
                raise ValueError(str(exc)) from None
            result = await bot.call("edit", номер, название if название is not None else row["title"],
                                    описание if описание is not None else row["description"], starts,
                                    место if место is not None else row["place"],
                                    название[:80] if название is not None else row["kind"])
            if not result:
                raise ValueError("Изменять можно только открытый сбор.")
            from .discord_response import committed
            committed(interaction)
            bot.queue_card(номер)
            await bot.call("audit", interaction.guild_id, номер, interaction.user.id, "Изменён сбор")
            await refresh_after_write(bot, interaction, номер)

    @tree.command(name="закрыть_сбор", description="Отменить или завершить сбор")
    @app_commands.guild_only()
    @app_commands.rename(номер="мероприятие")
    @app_commands.choices(действие=[app_commands.Choice(name="Отменить", value="cancelled"),
                                     app_commands.Choice(name="Завершить", value="completed")])
    async def close_event(interaction: discord.Interaction, номер: int, действие: discord.app_commands.Choice[str]):
        event = await bot.checked_event(interaction, номер, manage=True)
        if event["event_type"] == "capt" and действие.value == "completed":
            from .capt_discord import finish_menu
            return await finish_menu(bot,interaction,event)
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with bot.event_lock(номер):
            event = await bot.checked_event(interaction, номер, manage=True)
            if not await bot.can_manage(interaction, event["organizer"]):
                raise ValueError("Завершить или отменить сбор может его коллер или руководство.")
            if not await bot.call("transition", номер, действие.value):
                raise ValueError("Сбор уже закрыт.")
            from .discord_response import committed
            committed(interaction)
            bot.queue_card(номер)
            await bot.call("audit", interaction.guild_id, номер, interaction.user.id, STATES[действие.value])
            await refresh_after_write(bot, interaction, номер)

    @republish.autocomplete("номер")
    @edit.autocomplete("номер")
    @close_event.autocomplete("номер")
    async def active_managed_events(interaction:discord.Interaction,current:str):
        return await suggest_events(bot,interaction,current,manager=True,active=True)

    @event_roster.autocomplete("номер")
    async def roster_events(interaction:discord.Interaction,current:str):
        return await suggest_events(bot,interaction,current)

    @tree.command(name="статистика", description="Общие или индивидуальные итоги сборов")
    @app_commands.guild_only()
    @app_commands.describe(канал_панели="Опубликовать закрытую панель в этом канале")
    async def statistics(interaction: discord.Interaction, участник: discord.Member | None = None,
                         дней: app_commands.Range[int, 1, 365] | None = None,
                         канал_панели: discord.TextChannel | None = None):
        if канал_панели is not None:
            from .service_discord import install_panel
            await bot.require_owner(interaction.user.id)
            await interaction.response.defer(ephemeral=True)
            await install_panel(bot, interaction.guild, "staff_statistics", options={"channel": канал_панели.id})
            await feedback(interaction, "Закрытая панель статистики опубликована.")
            return
        if await bot.tier(interaction) == 0:
            участник = interaction.user
        from .workspace import month_window, percentage
        user_settings = await bot.call("settings", interaction.guild_id)
        if дней is None:
            start, end = month_window(user_settings["zone"])
            end -= 1
            title = "Статистика за текущий месяц"
        else:
            end = int(time.time())
            start = end - дней*86400
            title = f"Статистика за {дней} дн."
        card = discord.Embed(title=title, color=THEMES["Красный"])
        summary = await bot.call("attendance_summary",interaction.guild_id,start,end,member=участник.id if участник else None)
        for kind,label in (("regular","Обычные сборы"),("capt","Капты")):
            result = summary[kind]
            card.add_field(name=label, value=f"Явка: {percentage(result['rate'])} · {result['attended']} из {result['eligible']}\n"
                           f"Посещений: {result['visits']} · Уникальных: {result['visitors']} · Без снимка: {result['unknown']}",inline=False)
        capt=await bot.call("capt_statistics",interaction.guild_id,start,end,member=участник.id if участник else None)
        known=capt["win"]+capt["loss"]
        win_rate=percentage(capt["win"]/known if known else None)
        card.add_field(name="Результаты каптов",value=f"Победы {capt['win']} · Поражения {capt['loss']} · "
                       f"Побед {win_rate} · Без исхода {capt['unknown']}\nКиллы {capt['kills']} · В победах {capt['winning_kills']}\n"
                       f"Урон {capt['damage'] if capt['damage_records'] else 'нет данных'} · Начислено {capt['accrued']:,} $",
                       inline=False)
        await interaction.response.send_message(embed=card, ephemeral=True)

    @tree.command(name="настройки", description="Настроить сервер и проверить разрешения бота")
    @app_commands.guild_only()
    async def settings(interaction: discord.Interaction, пояс: str | None = None,
                       интервалы: str | None = None, тема: str | None = None, логотип: str | None = None,
                       организаторы: discord.Role | None = None, тест: bool | None = None):
        if all(value is None for value in (пояс,интервалы,тема,логотип,организаторы,тест)):
            from .discord_admin import settings_menu
            return await settings_menu(bot,interaction)
        await bot.require_owner(interaction.user.id)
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

    @tree.command(name="сообщение", description="Создать сообщение от имени бота в разрешённом канале")
    @app_commands.guild_only()
    async def publication_command(interaction: discord.Interaction):
        from .publication_discord import publication_panel
        await publication_panel(bot,interaction,(interaction.guild_id,interaction.user.id))

    @tree.command(name="дисциплина", description="Открыть закрытую панель взысканий")
    @app_commands.guild_only()
    @app_commands.describe(опубликовать="Обновить постоянную карточку в настроенном канале")
    async def discipline_command(interaction: discord.Interaction, опубликовать: bool = False):
        from .discipline_discord import discipline_panel
        if опубликовать:
            from .service_discord import install_panel
            await bot.require_owner(interaction.user.id)
            await interaction.response.defer(ephemeral=True)
            config = await bot.call("people_config", interaction.guild_id, "discipline")
            await install_panel(bot, interaction.guild, "discipline", options=config)
            await feedback(interaction, "Панель дисциплины опубликована.")
            return
        await discipline_panel(bot,interaction,(interaction.guild_id,interaction.user.id))

    @tree.command(name="отпуск", description="Открыть личный отпуск или опубликовать панель")
    @app_commands.guild_only()
    async def leave_command(interaction: discord.Interaction, канал_панели: discord.TextChannel | None = None):
        from .leave_discord import leave_menu, publish_leave
        if канал_панели is None:
            await leave_menu(bot, interaction)
        else:
            await bot.require_owner(interaction.user.id)
            await interaction.response.defer(ephemeral=True)
            await publish_leave(bot, interaction.guild, interaction.user.id, канал_панели.id)
            await feedback(interaction, "Панель отпуска опубликована.")

    @tree.command(name="помощь", description="Справка по командам Cramer Helper")
    @app_commands.guild_only()
    async def help_command(interaction: discord.Interaction):
        from .help_discord import show_help
        await show_help(bot, interaction)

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
        await feedback(interaction, "Сбор сохранён. Обновление сообщения ожидает повтора.")
    else:
        await feedback(interaction, "Сбор обновлён.")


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
        roles = [role] if role else []
        if hasattr(channel, "guild") and hasattr(channel.guild, "get_role") and not quiet and not settings["test"]:
            config = await bot.call("registration", number)
            persisted = config.get("notification_roles", [])
            if persisted:
                roles = [item for identifier in persisted if (item := channel.guild.get_role(identifier))
                         and not item.is_default() and not item.is_bot_managed()]
        mentions = [(item, bot.role_mention(channel, item, not quiet and not settings["test"])) for item in roles]
        mention = " ".join(value for _, value in mentions if value)
        if mention and event["emergency"] and not await bot.call("emergency_allowed", event["guild"], int(time.time())):
            mention = ""
        payload = await bot.presentation(event)
        content = " ".join(filter(None, (mention, payload.pop("content"))))
        message = await channel.send(content or None, nonce=f"cramer-event-{number}", **payload,
                                     allowed_mentions=discord.AllowedMentions(roles=[item for item, value in mentions if value] if mention else False,
                                                                               users=False, everyone=False, replied_user=False))
        await bot.call("message", number, message.id)
        if bot.telegram:
            await bot.telegram.announce(await bot.call("event", number))
