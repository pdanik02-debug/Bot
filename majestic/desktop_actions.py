"""Discord-side operations requested from the local operator console."""
import asyncio
import logging
import sqlite3
import time
from contextlib import nullcontext
from types import SimpleNamespace

import discord

from .bot import QUIET, missing_permissions, publish
from .channels import ChannelProblem, configured_text_channel
from .control import update_panel
from .discord_profiles import sync_directory
from .render import preview_embed, status_text
from .store import registration_defaults



async def eligible_event_member(bot,guild,number,identifier):
    member=guild.get_member(identifier)
    if member is None:
        try:
            member=await guild.fetch_member(identifier)
        except discord.HTTPException:
            raise ValueError("Участник больше недоступен на сервере.") from None
    settings=await bot.call("settings",guild.id)
    roles={role.id for role in member.roles}-{guild.id}
    config=await bot.call("registration",number)
    if (member.bot or member.pending or not roles.intersection(settings.get("family_roles",()))
            or config["roles"] and not roles.intersection(config["roles"])):
        raise ValueError("Игрок должен состоять в семье и иметь доступ к мероприятию.")
    if identifier in {row["member"] for row in await bot.call("lineup",number)}:
        raise ValueError("Игрок уже записан.")
    return member

class DesktopActions:
    def resolve_guild(self, guild_id):
        profile = getattr(self, "test_profile", None)
        if profile and guild_id != profile.guild_id:
            raise ValueError("Этот сервер не входит в профиль TEST.")
        if not self.bot.is_ready():
            raise ValueError("Discord-бот не подключён. Запустите его во вкладке «Подключения».")
        guild = self.bot.get_guild(guild_id)
        if not guild:
            raise ValueError("Выбранный сервер недоступен этому боту. Переключите сервер или пригласите бота.")
        if guild.unavailable:
            raise ValueError("Discord временно не даёт доступ к выбранному серверу. Повторите позже.")
        return guild

    async def operator(self, guild, *, administrator=False, allow_disabled=False):
        application = await self.bot.application_info()
        user = application.owner
        if not user:
            raise ValueError("Не удалось установить владельца приложения Discord.")
        try:
            member = await guild.fetch_member(user.id)
        except discord.HTTPException:
            raise ValueError("Владелец приложения не найден на сервере Discord.") from None
        owner = user.id == await self.bot.system_owner_id()
        if administrator and not owner:
            raise ValueError("Глобальные настройки доступны только владельцу Cramer.")
        if owner:
            if not allow_disabled:
                await self.bot.require_guild(guild.id)
            return member, 3
        tier = await self.bot.tier(SimpleNamespace(guild_id=guild.id, user=member))
        if tier < 1:
            raise ValueError("Владельцу приложения Discord нужна роль коллера или руководителя.")
        return member, tier

    async def set_system_owner(self, guild_id, member):
        guild = self.resolve_guild(guild_id)
        await self.operator(guild, administrator=True, allow_disabled=True)
        try:
            candidate = await guild.fetch_member(member)
        except discord.HTTPException as error:
            raise ValueError("Указанный пользователь не найден на выбранном сервере Discord.") from error
        if candidate.bot:
            raise ValueError("Владельцем системы должен быть пользователь Discord.")
        await self.bot.call("save_owner_id", member)

    async def toggle_guild(self, guild_id, enabled):
        guild = self.resolve_guild(guild_id)
        operator, _ = await self.operator(guild, administrator=True, allow_disabled=True)
        await self.bot.call("set_guild_enabled", guild_id, enabled, operator.id)
        if enabled:
            await self.sync_directory(guild)
            events = await self.bot.call("events", guild_id)
            self.bot.dirty.update(row["id"] for row in events if row["message"])

    async def manage_trash(self, guild_id, ids, action, **confirmation):
        guild = self.resolve_guild(guild_id)
        operator, _ = await self.operator(guild, administrator=True)
        await self.bot.call("trash_operation", guild_id, ids, operator.id, action, **confirmation)
        if action=="restore":
            self.bot.dirty.update(ids)

    async def invitation(self):
        if not self.bot.user:
            raise ValueError("Сначала запустите Discord-бота.")
        permissions = discord.Permissions(view_channel=True, send_messages=True, embed_links=True,
                                          read_message_history=True)
        return discord.utils.oauth_url(self.bot.user.id, permissions=permissions, scopes=("bot", "applications.commands"))

    async def change_caller(self, guild_id, member_id, role_id, add):
        guild = self.resolve_guild(guild_id)
        operator, _ = await self.operator(guild, administrator=True)
        settings = await self.bot.call("settings", guild_id)
        callers = set(settings["access"].get("caller", [])) | {settings["organizer_role"]}
        member = await guild.fetch_member(member_id)
        role = guild.get_role(role_id)
        family = set(settings.get("family_roles", []))
        if member.bot or not role or role.id not in callers or role.managed or role.is_default() or (
                family and not family.intersection(item.id for item in member.roles)):

            raise ValueError("Выберите назначенную роль коллера и участника семьи.")
        if not guild.me.guild_permissions.manage_roles or role >= guild.me.top_role:
            raise ValueError("Боту нужно право «Управлять ролями» и его роль должна быть выше роли коллера.")
        if add:
            await member.add_roles(role, reason="Cramer Helper")
        else:
            await member.remove_roles(role, reason="Cramer Helper")
        await self.bot.call("audit", guild_id, None, operator.id,
                            f"{'Назначен' if add else 'Снят'} коллер · {member.display_name} · {role.name}")
        await self.sync_directory(guild)
        current_ids = {item.id for item in member.roles}
        current_ids = current_ids | {role_id} if add else current_ids - {role_id}
        await self.bot.call("set_directory_caller", guild_id, member.id, bool(current_ids.intersection(callers)))

    async def review_recruitment(self, guild_id, number, action, reason=""):
        from .service_discord import process_application

        guild = self.resolve_guild(guild_id)
        owner, _ = await self.operator(guild, administrator=True)

        async def authorize():
            operator, _ = await self.operator(guild, administrator=True)
            if operator.id != owner.id:
                raise ValueError("Владелец изменился. Повторите действие.")
            return (await self.bot.call("settings", guild_id))["recruitment"]

        return await process_application(self.bot, guild, number, owner.id, action, reason, authorize=authorize)

    async def edit_recruitment_static(self,guild_id,number,value,expected):
        guild=self.resolve_guild(guild_id)
        owner,_=await self.operator(guild,administrator=True)
        await self.bot.call("edit_recruitment_static",guild.id,number,owner.id,value,expected)

    async def edit_recruitment_identity(self,guild_id,number,nickname,static,expected_nick,expected_static):
        guild=self.resolve_guild(guild_id)
        owner,_=await self.operator(guild,administrator=True)
        await self.bot.call("edit_recruitment_identity",guild.id,number,owner.id,nickname,static,expected_static,
                            expected_nick=expected_nick)

    async def change_family_roles(self, guild_id, member_id, baseline, selected):
        guild = self.resolve_guild(guild_id)
        operator, _ = await self.operator(guild, administrator=True)
        return await self.apply_family_roles(guild,operator,member_id,baseline,selected)

    async def apply_family_roles(self,guild,operator,member_id,baseline,selected):
        guild_id=guild.id
        baseline, selected = set(baseline), set(selected)
        changed = baseline ^ selected
        if not changed:
            return
        async with self.bot.event_lock(("family-roles", guild.id, member_id)):
            try:
                async with asyncio.timeout(6):
                    member = await guild.fetch_member(member_id)
            except (discord.HTTPException, OSError) as error:
                raise ValueError("Не удалось получить актуальные роли участника Discord. Повторите позже.") from error
            settings = await self.bot.call("settings", guild_id)
            actual = {role.id for role in member.roles}
            family = set(settings.get("family_roles", [])) - {guild.id}
            if member.bot or member.pending or not family.intersection(actual):
                raise ValueError("Участник больше не входит в состав семьи на сервере.")
            if (member.id == guild.owner_id or not guild.me.guild_permissions.manage_roles
                    or (guild.me.id != guild.owner_id and member.top_role >= guild.me.top_role)):
                raise ValueError("Проверьте право «Управлять ролями» и положение бота выше участника.")
            # Check the complete visible baseline before issuing any role mutations.
            assignable = {role.id: role for role in guild.roles if role.is_assignable()}
            if not changed <= assignable.keys():
                raise ValueError("Доступ к одной из ролей изменился. Обновите состав.")
            if actual.intersection(assignable) != baseline:
                raise ValueError("Роли участника изменились в Discord. Обновите состав и повторите.")
            confirmed = []
            failed = None
            try:
                async with asyncio.timeout(25):
                    for identifiers, enabled in ((selected - baseline, True), (baseline - selected, False)):
                        for identifier in sorted(identifiers):
                            role = assignable[identifier]
                            change = f"{'Назначена' if enabled else 'Снята'} роль «{role.name}» (ID {identifier})"
                            action = member.add_roles if enabled else member.remove_roles
                            await action(role, reason=f"Cramer Helper · оператор {operator.id}")
                            confirmed.append(change)
                            await self.bot.call("audit", guild.id, None, operator.id,
                                                f"Участник {member_id} · {change}")
            except (discord.HTTPException, OSError):
                failed = "Операция прервана. Проверьте текущие роли перед повтором."
            except sqlite3.Error:
                failed = "Discord подтвердил изменения ниже. Запись в журнал прервана ошибкой SQLite."
            try:
                async with asyncio.timeout(6):
                    refreshed = await guild.fetch_member(member_id)
                    async with self.bot.event_lock(("directory", guild.id)):
                        await sync_directory(self.bot, guild, members=[refreshed])
            except (discord.DiscordException, OSError, ValueError, sqlite3.Error):
                logging.getLogger(__name__).warning("Не удалось повторно прочитать роли участника Discord")
                failed = (failed + "\n" if failed else "") + "Локальный состав не обновился. Нажмите «Обновить»."
            if failed:
                details = "\n".join(confirmed) or "Нет подтверждённых изменений."
                raise ValueError(f"{failed}\n\nОтветы Discord:\n{details}")

    async def desktop_inbox(self, guild_id, topic, *, offset=0, number=None, expected=None, response=None):
        guild = self.resolve_guild(guild_id)
        actor, _ = await self.operator(guild, administrator=True)
        if number is None:
            return await self.bot.call("request_list", guild.id, topic, actor.id, owner=True, offset=offset)
        return await self.bot.call("request_review", guild.id, topic, actor.id, number, expected, response)

    async def desktop_member_note(self, guild_id, member_id, text=None, expected=None):
        guild = self.resolve_guild(guild_id)
        operator, _ = await self.operator(guild, administrator=True)
        return await self.bot.call("member_note", guild.id, member_id, operator.id, text=text, expected=expected)

    async def edit_family_identity(self, guild_id, member_id, nickname, static_id, expected=None):
        guild = self.resolve_guild(guild_id)
        operator, _ = await self.operator(guild, administrator=True)
        return await self.bot.call("save_family_identity", guild_id, member_id, operator.id, nickname, static_id,
                                   expected=expected)

    async def refresh_members(self, guild_id):
        guild = self.resolve_guild(guild_id)
        await self.bot.require_guild(guild.id)
        return await self.sync_directory(guild)

    async def sync_directory(self, guild):
        if not self.bot.intents.members:
            raise ValueError("В Discord Developer Portal откройте приложение бота → Bot → Privileged Gateway Intents → Server Members Intent, включите и перезапустите бота.")
        lock = getattr(self.bot, "event_lock", None)
        async with lock(("directory", guild.id)) if lock else nullcontext():
            if not guild.chunked:
                await guild.chunk()
            return await sync_directory(self.bot, guild)

    async def save_routes(self, guild_id, routes, roles):
        guild = self.resolve_guild(guild_id)
        operator, _ = await self.operator(guild, administrator=True)
        return await self.apply_routes(guild,operator,routes,roles)

    async def apply_routes(self,guild,operator,routes,roles):
        guild_id=guild.id
        tracked = set().union(*roles.values())
        missing = [str(role) for role in sorted(tracked)
                   if not (item := guild.get_role(role)) or item.is_default()]
        if missing:
            raise ValueError("Выбранные роли больше недоступны в Discord: " + ", ".join(missing) +
                             ". Снимите недействительные привязки.")
        if not (routes.get("public") or routes.get("capt")):
            raise ValueError("Выберите канал обычных сборов или каптов.")
        prior = await self.bot.call("settings", guild_id)
        for key, identifier in routes.items():
            if not identifier or identifier == prior["channels"].get(key):
                continue
            channel = guild.get_channel(identifier)
            types = (discord.VoiceChannel, discord.StageChannel) if key in ("voice", "capt_voice") else (discord.TextChannel,)
            if not isinstance(channel, types):
                raise ValueError(f"Канал {identifier} отсутствует на выбранном сервере или имеет неподходящий тип.")
        access = {key: values for key, values in roles.items() if key in ("caller", "lead", "admin")}
        role_settings = {"family_roles": roles["family"], "notification_roles": roles.get("notify", []),
                         "capt_notification_roles": roles.get("capt_notify", []),
                         "statistics_roles": roles.get("statistics", [])}
        import sqlite3
        try:
            await self.bot.call("update_settings", guild_id, channels=routes, access=access,
                                organizer_role=0, **role_settings)
            saved = await self.bot.call("settings", guild_id)
        except sqlite3.Error as error:
            raise ValueError(f"SQLite не удалось сохранить настройки: {error}") from None
        if saved["channels"] != routes or saved["access"] != access or any(saved.get(key) != value for key, value in role_settings.items()):
            raise ValueError("Записанные привязки не совпали с выбранными. Повторите сохранение.")
        warnings = []
        try:
            await self.bot.call("audit", guild_id, None, operator.id,
                                f"Настроены каналы и права · {prior['channels']} → {routes}; {prior['access']} → {access}")
        except sqlite3.Error:
            warnings.append("Запись в журнал действий недоступна.")
        try:
            import asyncio
            counts = await asyncio.wait_for(self.sync_directory(guild), timeout=20)
        except (discord.DiscordException, OSError, ValueError, sqlite3.Error) as error:
            counts = None
            reason = ("Discord не прислал список участников вовремя." if isinstance(error, TimeoutError)
                      else str(error) if isinstance(error, (OSError, ValueError, sqlite3.Error))
                      else type(error).__name__)
            warnings.append(f"Состав не обновлён: {reason}")
        return {"channels": saved["channels"], "counts": counts, "warnings": warnings}

    async def check_routes(self, guild_id, routes, choices=None):
        guild = self.resolve_guild(guild_id)
        warnings = []
        settings = await self.bot.call("settings", guild_id)
        access = choices if choices is not None else settings["access"]
        leaders = set().union(*(access.get(key, []) for key in ("caller", "lead", "admin")))
        if choices is None:
            leaders.discard(0)
            if settings["organizer_role"]:
                leaders.add(settings["organizer_role"])
        players = set(choices["family"] if choices is not None else settings.get("family_roles", []))
        purposes = {"public": "Канал обычных сборов", "capt": "Канал каптов", "control": "Управление сборами", "voice": "Голосовой канал",
                    "history": "История", "stats": "Статистика", "dashboard": "Family Hub", "audit": "Журнал", "capt_voice": "Войс каптов"}
        for key, value in routes.items():
            if not value:
                continue
            channel = guild.get_channel(value)
            prefix = f"{purposes[key]} · #{channel.name if channel else value}"
            if key in ("voice", "capt_voice"):
                if not isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
                    warnings.append(f"{prefix}: голосовой канал не найден.")
                elif not channel.permissions_for(guild.me).view_channel:
                    warnings.append(f"{prefix}: боту нужно право «Просмотр канала».")
                continue
            try:
                channel = await configured_text_channel(self.bot, guild, value, key)
            except ChannelProblem as error:
                warnings.append(f"{prefix}: {error}")
                continue
            if key == "control":
                for role_id in sorted(leaders):
                    role = guild.get_role(role_id)
                    if role and not channel.permissions_for(role).view_channel:
                        warnings.append(f"{prefix}: роль «{role.name}» не видит канал.")
                visible = channel.permissions_for(guild.default_role).view_channel or any(
                    not member.bot and not member.guild_permissions.manage_guild
                    and (not players or players.intersection(r.id for r in member.roles))
                    and not leaders.intersection(r.id for r in member.roles)
                    and channel.permissions_for(member).view_channel for member in guild.members)
                if visible:
                    warnings.append(f"{prefix}: канал виден обычным игрокам.")
        return warnings

    async def validate_log_routes(self,guild,routes):
        from .discord_logs import LOG_CHANNELS, log_channel
        if set(routes)!=set(LOG_CHANNELS) or any(type(value) is not int or value<0 for value in routes.values()):
            raise ValueError("Выберите каналы журналов из списка Discord.")
        settings=await self.bot.call("settings",guild.id)
        issues=[]
        for key,title in LOG_CHANNELS.items():
            if not routes[key]:
                continue
            try:
                await log_channel(self.bot,guild,key,routes,settings)
            except ValueError as error:
                issues.append(f"{title}: {error}")
        return issues

    async def check_log_routes(self,guild_id,routes):
        guild=self.resolve_guild(guild_id)
        await self.operator(guild,administrator=True)
        return await self.validate_log_routes(guild,routes)

    async def save_log_routes(self,guild_id,expected,routes):
        guild=self.resolve_guild(guild_id)
        operator,_=await self.operator(guild,administrator=True)
        issues=await self.validate_log_routes(guild,routes)
        if issues:
            raise ValueError("\n".join(issues))
        return await self.bot.call("save_discord_routes",guild.id,operator.id,expected,routes)

    async def personnel_settings(self,guild_id,area,data,revision,*,save=False):
        from .personnel_discord import validate_settings
        guild=self.resolve_guild(guild_id)
        actor,_=await self.operator(guild,administrator=True)
        current=await self.bot.call("people_config",guild.id,area)
        catalog=current.get("catalog")
        if catalog and (data.get("ranks") not in (current["ranks"],current["legacy_ranks"])
                        or data.get("thresholds")!=current["thresholds"]):
            raise ValueError("Откройте каталог и требования в Cramer Helper RC12.")
        config=await validate_settings(guild,actor,area,
            data|{"ranks":current["legacy_ranks"]} if catalog else data,catalog=catalog)
        if area=="publication" and "policy" not in data and current.get("policy")=="all":
            raise ValueError("Этими каналами управляет Cramer Helper RC12.")
        existing=await self.bot.call("combined_log_routes",guild.id)
        separate=set(existing["legacy"].values())-{0}
        separate.add(existing["publication_log"] if area!="publication" else existing["personnel_log"])
        if config["audit"] and config["audit"] in separate:
            raise ValueError("Выберите отдельный канал для журнала.")
        if save:
            return await self.bot.call("save_people_config",guild.id,actor.id,area,config,revision)
        return config

    async def combined_logs(self,guild_id,data,baseline,*,save=False):
        from .discord_logs import LOG_CHANNELS
        from .personnel_discord import checked_channel
        guild=self.resolve_guild(guild_id)
        actor,_=await self.operator(guild,administrator=True)
        legacy={key:data[key] for key in LOG_CHANNELS}
        extra={key:data[key] for key in ("personnel_log","publication_log")}
        selected=[value for value in data.values() if value]
        if len(selected)!=len(set(selected)):
            raise ValueError("Разные журналы должны использовать отдельные каналы.")
        issues=await self.validate_log_routes(guild,legacy)
        if issues:
            raise ValueError("\n".join(issues))
        for identifier in extra.values():
            if identifier:
                await checked_channel(guild,identifier,closed=True)
        if save:
            await self.bot.call("save_discord_routes",guild.id,actor.id,baseline["legacy"],legacy,
                                extra=(extra,baseline["revisions"]))
        return await self.bot.call("combined_log_routes",guild.id)

    async def personnel_baseline(self,guild_id,member_id,stamp):
        from .personnel import rank_for
        from .personnel_discord import is_family,roles_of
        guild=self.resolve_guild(guild_id)
        actor,_=await self.operator(guild,administrator=True)
        target=await guild.fetch_member(member_id)
        config=await self.bot.call("people_config",guild.id,"promotion")
        rank=rank_for(config,roles_of(target))
        if not rank or not is_family(target,guild.id,await self.bot.call("settings",guild.id),config):
            raise ValueError("У участника нет действующего сопоставленного ранга.")
        if actor.id!=guild.owner_id and actor.id!=target.id and not roles_of(actor).intersection(config["baseline"]):
            raise ValueError("У вашей роли нет права установить начало отсчёта.")
        await self.bot.call("people_baseline",guild.id,target.id,rank,config["ranks"][str(rank)],stamp,actor.id)

    async def save_rank_priorities(self, guild_id, enabled, roles, *, capt=False):
        guild = self.resolve_guild(guild_id)
        member, _ = await self.operator(guild, administrator=True)
        if guild.id in roles:
            raise ValueError("Роль @everyone не участвует в приоритетах.")
        changed = await self.bot.call("save_rank_priorities", guild.id, enabled, roles, member.id, capt=capt)
        self.bot.dirty.update(changed)

    async def service_roles(self, guild_id):
        guild = self.resolve_guild(guild_id)
        await self.operator(guild, administrator=True)
        roles = [role for role in await guild.fetch_roles() if not role.is_default() and not role.is_bot_managed()]
        return [(role.id, role.name) for role in roles], {role.id: str(role.color) for role in roles if role.color.value}

    async def validate_service_roles(self, guild, kind, options):
        fields = ({"roles": "Доступ к выплатам", "exclude_roles": "Исключаемые роли"} if kind == "finance" else
                  {"recruiter_roles": "Рекрутеры", "lead_roles": "Руководство", "grant_roles": "Роли при принятии"})
        if not any(options.get(key) for key in fields):
            return
        try:
            roles = {role.id: role for role in await guild.fetch_roles()}
        except discord.HTTPException as error:
            raise ValueError("Не удалось получить свежий список ролей Discord. Повторите проверку.") from error
        problems = []
        for key, label in fields.items():
            for identifier in options.get(key, []):
                role = roles.get(identifier)
                cached = guild.get_role(identifier)
                name = getattr(role or cached, "name", "Неизвестная роль")
                if not role:
                    reason = "роль отсутствует в актуальном списке сервера"
                elif role.is_default():
                    reason = "роль @everyone недопустима"
                elif key == "grant_roles" and role.managed:
                    reason = "роль управляется интеграцией"
                elif key == "grant_roles" and (not guild.me or not guild.me.guild_permissions.manage_roles):
                    reason = "боту требуется право «Управлять ролями»"
                elif key == "grant_roles" and role >= guild.me.top_role:
                    reason = "роль находится на уровне или выше роли бота"
                else:
                    continue
                problems.append(f"{label} · {name} (ID {identifier}) — {reason}")
        if problems:
            raise ValueError("\n".join(problems))

    async def configure_service(self, guild_id, kind, options, *, expected=None):
        guild = self.resolve_guild(guild_id)
        actor, _ = await self.operator(guild, administrator=True)
        return await self.apply_service_options(guild,actor,kind,options,expected=expected)

    async def apply_service_options(self,guild,actor,kind,options,*,expected=None):
        guild_id=guild.id
        if kind not in ("finance", "recruitment"):
            raise ValueError("Неизвестный раздел Discord.")
        if kind == "recruitment" and "questions" in options:
            from .family_features import validate_questions
            validate_questions(options["questions"])
        await self.validate_service_roles(guild, kind, options)
        if options.get("voice") and not isinstance(guild.get_channel(options["voice"]), (discord.VoiceChannel, discord.StageChannel)):
            raise ValueError("Выберите доступный голосовой канал собеседований.")
        if kind == "recruitment":
            from .interviews import interview_channels
            interview_channels(guild, options)
        async with self.bot.event_lock(("service-settings", guild_id, kind)):
            await self.bot.call("save_service_options", guild_id, kind, options, actor.id, expected=expected)

    async def publish_service(self, guild_id, kind, *, expected):
        from .service_discord import install_panel
        guild = self.resolve_guild(guild_id)
        if kind not in ("finance", "recruitment"):
            raise ValueError("Неизвестный раздел Discord.")
        await self.operator(guild,administrator=True)
        async with self.bot.event_lock(("service-settings", guild_id, kind)):
            current = (await self.bot.call("settings", guild_id)).get(kind, {})
            if expected != current:
                raise ValueError("Сохраните настройки перед публикацией или откройте форму заново.")
            await self.check_service(guild_id, kind, current)
            await install_panel(self.bot, guild, kind, options=current)

    async def desktop_work_journal(self, guild_id, category, query=""):
        import asyncio
        from .work_journal import work_journal
        guild = self.resolve_guild(guild_id)
        await self.operator(guild, administrator=True)
        areas = {"administration", "events", "recruitment", "promotion", "discipline", "publication", "voice", "leave"}
        if category:
            if category not in areas:
                raise ValueError("Неизвестная категория журнала.")
            areas = {category}
        return await asyncio.to_thread(work_journal, self.bot.store, guild.id, areas, query[:100])

    async def desktop_custom_panels(self, guild_id, action="list", panel=None, revision=None, data=None):
        from .custom_panels import publish_custom_panel
        guild = self.resolve_guild(guild_id)
        await self.operator(guild, administrator=True)
        if action == "list":
            return await self.bot.call("custom_panels", guild.id)
        if action == "publish":
            return await publish_custom_panel(self.bot, guild, panel, revision, data)
        if action != "remove":
            raise ValueError("Неизвестная операция.")
        async with self.bot.event_lock(("custom-panel", guild.id, panel)):
            previous = await self.bot.call("custom_panel", guild.id, panel)
            if not previous or previous["revision"] != revision:
                raise ValueError("Панель изменилась. Обновите список.")
            await self.bot.call("custom_panel_disable", guild.id, panel, revision)
            try:
                channel = await guild.fetch_channel(previous["config"]["channel"])
                if channel.guild.id == guild.id:
                    await channel.get_partial_message(previous["message"]).delete()
            except discord.NotFound:
                pass
            except (discord.HTTPException, OSError):
                return {"message": "Панель отключена. Удалить сообщение в Discord не удалось."}
            return {"message": "Панель удалена."}

    async def desktop_leave_policy(self, guild_id, options=None, expected=None):
        guild = self.resolve_guild(guild_id)
        actor, _ = await self.operator(guild, administrator=True)
        if options is None:
            return await self.bot.call("leave_policy", guild.id)
        if "channel" in options:
            raise ValueError("Выберите канал через публикацию панели отпуска.")
        if options.get("role"):
            from .leave_discord import validate_leave_role
            await validate_leave_role(self.bot, guild, options["role"])
        return await self.bot.call("save_leave_policy", guild.id, actor.id, options, expected=expected)

    async def desktop_own_leave(self, guild_id, first, last, reason):
        from .personnel_discord import is_family
        guild = self.resolve_guild(guild_id)
        actor, _ = await self.operator(guild, administrator=True)
        settings = await self.bot.call("settings", guild.id)
        promotion = await self.bot.call("people_config", guild.id, "promotion")
        if actor.bot or actor.pending or not is_family(actor, guild.id, settings, promotion):
            raise ValueError("Для своей заявки требуется действующая роль семьи.")
        number = await self.bot.call("leave_submit", guild.id, actor.id, first, last, reason)
        return await self.bot.call("leave_receipt", guild.id, number, actor.id)

    async def desktop_leave_rows(self, guild_id):
        guild = self.resolve_guild(guild_id)
        await self.operator(guild, administrator=True)
        return await self.bot.call("leave_rows", guild.id)

    async def desktop_leave_action(self, guild_id, number, action, revision, reason, end_date=None):
        guild = self.resolve_guild(guild_id)
        actor, _ = await self.operator(guild, administrator=True)
        return await self.bot.call("leave_action", guild.id, number, actor.id, action, revision,
                                   reason, staff=True, end_date=end_date)

    async def desktop_voice_audit(self, guild_id, channel=None, member=None, before=None):
        guild = self.resolve_guild(guild_id)
        actor, _ = await self.operator(guild, administrator=True)
        if channel is not None:
            from .voice_audit import voice_destination
            if channel:
                await voice_destination(self.bot, guild, channel)
            previous = await self.bot.call("voice_route", guild.id)
            await self.bot.call("save_voice_route", guild.id, actor.id, channel)
            if channel and not previous:
                active = {member.id: member.voice.channel.id for member in guild.members
                          if not member.bot and member.voice and member.voice.channel}
                await self.bot.call("voice_reconcile", guild.id, active)
        return {"channel": await self.bot.call("voice_route", guild.id),
                "rows": await self.bot.call("voice_logs", guild.id, member, before=before)}

    async def desktop_publish_leave(self, guild_id, channel):
        from .leave_discord import publish_leave
        guild = self.resolve_guild(guild_id)
        actor, _ = await self.operator(guild, administrator=True)
        await publish_leave(self.bot, guild, actor.id, channel)

    async def publish_statistics(self,guild_id):
        from .service_discord import install_panel
        guild=self.resolve_guild(guild_id)
        await self.operator(guild,administrator=True)
        settings=await self.bot.call("settings",guild_id)
        await install_panel(self.bot,guild,"statistics",options={"channel":settings["channels"].get("stats")})

    async def publish_family_hub(self,guild_id):
        from .family_hub import refresh_hub
        guild=self.resolve_guild(guild_id)
        await self.operator(guild,administrator=True)
        if not (await self.bot.call("settings",guild_id))["channels"].get("dashboard"):
            raise ValueError("Сначала сохраните канал Family Hub.")
        await refresh_hub(self.bot,guild,force=True)

    async def statistics_reset(self,guild_id,action,**options):
        profile=getattr(self,"test_profile",None)
        if profile and guild_id != profile.guild_id:
            raise ValueError("Этот сервер не входит в профиль TEST.")
        cache=getattr(self,"statistics_owner_cache",{})
        if action == "all" and not self.bot.is_ready():
            owner,expires=cache.get(guild_id,(None,0))
            if (expires <= time.monotonic() or owner != await self.bot.system_owner_id()
                    or not await self.bot.call("guild_enabled",guild_id)):
                raise ValueError("Для проверки владельца сначала подключите Discord.")
        else:
            guild=self.resolve_guild(guild_id)
            actor,_=await self.operator(guild,administrator=True)
            owner=actor.id
            if action == "all":
                cache[guild_id]=(owner,time.monotonic()+600)
                self.statistics_owner_cache=cache
        prepare=options.pop("prepare",False)
        if prepare:
            if action != "all" or set(options) != {"receipt","digest"}:
                raise ValueError("Некорректные параметры резервной копии.")
            return await self.bot.call("prepare_full_reset",guild_id,owner,options["receipt"],options["digest"])
        receipt=options.get("receipt")
        if not receipt:
            return await self.bot.call("statistics_reset_plan",guild_id,action,**options)
        result=await self.bot.call("apply_statistics_reset",guild_id,owner,action,**options)
        self.bot.stats_refresh_at=0
        return result

    async def desktop_finance_cleanup(self,guild_id,mode,**request):
        guild=self.resolve_guild(guild_id)
        operator,_=await self.operator(guild,administrator=True)
        if not request:
            return await self.bot.call("finance_cleanup_plan",guild_id,mode)
        if request.pop("prepare",False):
            return await self.bot.call("prepare_finance_cleanup",guild_id,operator.id,mode,**request)
        return await self.bot.call("apply_finance_cleanup",guild_id,operator.id,mode,**request)

    async def reset_statistics_period(self,guild_id):
        guild=self.resolve_guild(guild_id)
        operator,_=await self.operator(guild,administrator=True)
        return await self.bot.call("backup_and_start_period",guild_id,operator.id)

    async def archive_test_rows(self,guild_id,events,finances):
        profile=getattr(self,"test_profile",None)
        if not profile or profile.guild_id!=guild_id:
            raise ValueError("Архив доступен только в изолированном режиме TEST.")
        guild=self.resolve_guild(guild_id)
        operator,_=await self.operator(guild,administrator=True)
        return await self.bot.call("archive_test_rows",guild_id,operator.id,events,finances)

    async def diagnose_discord(self, guild_id):
        from .diagnostics import CHECKS
        guild = self.resolve_guild(guild_id)
        await self.operator(guild, administrator=True)
        roles = {role.id for role in await guild.fetch_roles()}
        settings = await self.bot.call("settings", guild_id)
        routes = {key: value for key, value in settings["channels"].items()
                  if key in ("public", "capt", "control", "voice", "capt_voice", "history", "stats", "dashboard", "audit")}
        configured = set(settings.get("family_roles", []))
        for group in settings["access"].values():
            configured.update(group)
        for key in ("notification_roles", "capt_notification_roles", "statistics_roles", "rank_priorities", "capt_priorities"):
            configured.update(settings.get(key, []))
        warnings = await self.check_routes(guild_id, routes)
        return {
            CHECKS[0]: "Discord API ответил на запрос ролей",
            CHECKS[1]: (f"Discord · замечаний: {len(warnings)}" if warnings else "Discord · настроенные каналы доступны")
            if any(routes.values()) else "Каналы ещё не настроены",
            CHECKS[2]: ("Discord · часть привязок ролей отсутствует" if configured - (roles - {guild.id})
                        else "Discord · привязки ролей доступны") if configured else "Роли ещё не настроены",
        }

    async def check_service(self, guild_id, kind, options):
        from .service_discord import private_channel, review_channel
        guild = self.resolve_guild(guild_id)
        await self.operator(guild, administrator=True)
        await self.validate_service_roles(guild, kind, options)
        if kind == "finance":
            channel = await configured_text_channel(self.bot, guild, options.get("channel", 0), "finance")
            private_channel(channel, guild, set(options.get("roles", [])), "выплат")
        else:
            await configured_text_channel(self.bot, guild, options.get("public", 0), "recruitment")
            channel = await review_channel(self.bot, guild, options)
            from .interviews import interview_channels
            voices = interview_channels(guild, options)
            if voices is None:
                voice = guild.get_channel(options.get("voice", 0))
                if not isinstance(voice, (discord.VoiceChannel, discord.StageChannel)):
                    raise ValueError("Настройте голосовые каналы собеседований.")
                voices = [voice]
            if any(not voice.permissions_for(guild.me).view_channel for voice in voices):
                raise ValueError("Боту нужен доступ ко всем выбранным голосовым каналам.")
            if len(voices) == 3 and (not voices[0].permissions_for(guild.me).move_members
                                     or any(not voice.permissions_for(guild.me).connect for voice in voices[1:])):
                raise ValueError("Для перевода кандидата боту нужны права перемещения и подключения.")
            if not guild.me.guild_permissions.manage_roles or not guild.me.guild_permissions.manage_nicknames:
                raise ValueError("Боту нужны права управления ролями и никнеймами.")
        if kind=="finance" and not channel.permissions_for(guild.me).attach_files:
            raise ValueError(f"#{channel.name}: боту необходимо право прикреплять файлы.")

    async def publish_control(self, guild_id):
        guild = self.resolve_guild(guild_id)
        await self.operator(guild, administrator=True)
        settings = await self.bot.call("settings", guild_id)
        issues = await self.check_routes(guild_id, {"control": settings["channels"].get("control")})
        if issues:
            raise ChannelProblem("\n".join(issues))
        async with self.bot.event_lock(("panel", guild_id)):
            await update_panel(self.bot, guild, install=True)

    async def test_embed(self, guild_id, channel_id, kind, style):
        guild = self.resolve_guild(guild_id)
        await self.operator(guild, administrator=True)
        channel = guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel) or missing_permissions(channel):
            raise ValueError("Проверьте права бота в выбранном канале.")
        if style.get("local_images"):
            await self.bot.resolve_local_images(guild_id, style)
        status = status_text(style, kind)
        await channel.send("Предпросмотр оформления Cramer" + (f"\n{status}" if status else ""),
                           embed=preview_embed(kind, style), allowed_mentions=QUIET)

    async def attendance_admin(self, guild_id, operation, event=None, member=None, reason=""):
        guild = self.resolve_guild(guild_id)
        operator, tier = await self.operator(guild, administrator=operation != "remove")
        if tier < 2:
            raise ValueError("Требуются права руководства Cramer.")
        if operation == "remove":
            async with self.bot.event_lock(event):
                await self.bot.call("remove_visit", guild.id, event, member, operator.id, reason)
                self.bot.dirty.add(event)
                return 1
        from .workspace import month_window
        reset = operation == "reset"
        period = month_window((await self.bot.call("settings", guild.id))["zone"]) if reset else None
        return await self.bot.call("clear_event_history", guild.id, operator.id,
                                   statistics_only=reset, period=period)

    async def update_bot_identity(self, guild_id, name, avatar=None):
        guild = self.resolve_guild(guild_id)
        await self.operator(guild, administrator=True)
        current = self.bot.user
        updates = {}
        if current.name != name:
            updates["username"] = name
        if avatar is not None:
            updates["avatar"] = avatar
        try:
            saved = await current.edit(**updates) if updates else current
            verified = await self.bot.fetch_user(current.id)
        except discord.HTTPException as error:
            raise ValueError(f"Discord не подтвердил сохранение профиля (HTTP {error.status}). "
                             "Проверьте имя, изображение и ограничения на изменение профиля.") from error
        if verified.name != name or avatar is not None and (not saved.avatar or verified.avatar != saved.avatar):
            raise ValueError("Профиль Discord прочитан повторно, но имя или аватар пока не совпадают.")
        nick = guild.me.nick if guild.me else None
        if nick and nick != name:
            return f"Глобальное имя: {verified.name}. На сервере отображается никнейм «{nick}»."
        if verified.global_name and verified.global_name != name:
            return f"Имя аккаунта: {verified.name}. Отображаемое имя Discord: {verified.global_name}."
        return f"Профиль Discord подтверждён: {verified.name}."

    async def add_late_member(self, guild_id, number, identifier):
        guild = self.resolve_guild(guild_id)
        actor, tier = await self.operator(guild)
        event = await self.bot.call("event", number, guild.id)
        if not event or tier < 2 and event["organizer"] != actor.id and not await self.bot.call("manager",number,actor.id):
            raise ValueError("Нет полномочий для этого сбора.")
        config=await self.bot.call("registration",number)
        player=(await eligible_event_member(self.bot,guild,number,identifier) if config.get("rc4_finish_minutes")
                else guild.get_member(identifier))
        if not player or player.bot or player.pending:
            raise ValueError("Выберите действующего участника этого Discord-сервера.")
        async with self.bot.event_lock(number):
            reserved = await self.bot.call("signup", number, player.id, player.display_name,
                                          [role.id for role in player.roles], added_by=actor.id)
            self.bot.dirty.add(number)
            return "Участник в резерве." if reserved else "Участник в основном составе."

    async def desktop_bonus(self, guild_id, number, *, profit=None, percent=None, excluded=None,
                            export=False, static_ids=None):
        guild = self.resolve_guild(guild_id)
        actor, _ = await self.operator(guild, administrator=True)
        # The desktop operator has already passed the system-owner check.
        if export:
            return await self.bot.call("bonus_export", guild.id, number, actor.id, profit, percent,
                                       excluded or (), static_ids=static_ids)
        return await self.bot.call("bonus_preview", guild.id, number, profit, percent, excluded,
                                   static_ids=static_ids)

    async def export_contract(self, guild_id, number, *, static_ids=None):
        guild = self.resolve_guild(guild_id)
        actor, tier = await self.operator(guild)
        event = await self.bot.call("event", number, guild.id)
        if not event or tier < 2 and event["organizer"] != actor.id:
            raise ValueError("Выплата доступна коллеру этого сбора или руководству.")
        return await self.bot.call("contract_payout", guild.id, number, actor.id, static_ids=static_ids)

    async def desktop_event(self, guild_id, fields, number=None):
        bot = self.bot
        guild = self.resolve_guild(guild_id)
        member, tier = await self.operator(guild)
        settings = await bot.call("settings", guild_id)
        channel = None
        event_type = fields.get("event_type", "regular")
        if not number:
            target = "capt" if event_type == "capt" else "public"
            channel = await configured_text_channel(bot,guild,fields.get("channel") or settings["channels"].get(target),target)
        if fields["voice"] and not isinstance(guild.get_channel(fields["voice"]),
                                               (discord.VoiceChannel, discord.StageChannel)):
            raise ValueError("Выбранный голосовой канал недоступен.")
        data = {key: fields[key] for key in ("title", "description", "starts", "place")}
        data["kind"] = fields["title"][:80]
        config = {key: fields[key] for key in ("capacity", "roles", "voice")}
        config["extras"] = {"reserve_limit": fields.get("reserve_limit"),
                            "auto_check_close": settings["auto_check_close"]}
        capt_rates = fields.get("capt_rates")
        if capt_rates is not None and (number or event_type != "capt" or tier < 2):
            raise ValueError("Индивидуальные ставки нового капта доступны руководству.")
        chosen_role = guild.get_role(fields["role"]) if fields["role"] else None
        if fields["role"] and (not chosen_role or chosen_role.is_default() or chosen_role.is_bot_managed()):
            raise ValueError("Выберите доступную роль уведомлений.")
        if not number:
            from .control import notification_roles
            configured = settings.get("capt_notification_roles" if event_type == "capt" else "notification_roles", [])
            if configured and fields["role"] == configured[0]:
                roles = notification_roles(guild, configured, channel, bot, settings)
                config["extras"]["notification_roles"] = [role.id for role in roles]
            if any(not (role := guild.get_role(identifier)) or role.is_default() or role.is_bot_managed()
                   for identifier in fields["roles"]):
                raise ValueError("Одна из сохранённых ролей доступа недоступна. Проверьте настройки.")
            if chosen_role and not settings["test"] and not bot.role_mention(channel, chosen_role, True):
                raise ValueError(f"Канал #{channel.name} · бот не может упомянуть роль «{chosen_role.name}».")
            if not guild.chunked:
                await guild.chunk()
            family = set(settings.get("family_roles", [])) - {guild.id}
            restrictions = [family] + ([set(fields["roles"])] if fields["roles"] else [])
            members = [(item.id, item.display_name) for item in guild.members
                       if not item.bot and not item.pending
                       and all(roles.intersection(role.id for role in item.roles) for roles in restrictions)]
            eligible = {identifier for identifier, _ in members}
            member_roles = {player.id: [role.id for role in player.roles] for player in guild.members
                            if player.id in eligible}
            defaults = registration_defaults(settings, fields["starts"])
            config["extras"].update(defaults.pop("extras"))
            config.update(defaults)
            if event_type=="capt":
                config["closes"]=fields["starts"]
            elif fields.get("close_before", -1)>=0:
                config["closes"]=fields["starts"]-fields["close_before"]*60
            config.update(check_before=5,check_after=0)
            config["extras"].update(rc4_finish_minutes=fields.get("finish_minutes",5),auto_check_close=False,
                                     rc5_event=True,at_start=event_type=="capt")
            if event_type=="regular":
                config["extras"]["reserve_limit"]=0
            number = await bot.call("create", guild=guild_id, channel=channel.id, organizer=member.id,
                                    role=fields["role"], emergency=False, mandatory=False, members=members,
                                    member_roles=member_roles, registration=config, event_type=event_type,
                                    request=fields.get("request"),capt_rates=capt_rates,publish_pending=True,
                                    audit_label="Создан сбор из Windows", **data)
            try:
                await publish(bot, number, channel, chosen_role, settings)
            except (discord.HTTPException, OSError):
                return {"number": number, "pending": True}
            await bot.call("finish_discord_publish",guild_id,number)
        else:
            async with bot.event_lock(number):
                event = await bot.call("event", number, guild_id)
                if not event or tier < 2 and event["organizer"] != member.id:
                    raise ValueError("Доступны только свои сборы.")
                if not await bot.call("edit", number, **data):
                    raise ValueError("Сбор уже закрыт.")
                previous = await bot.call("registration", number)
                config["extras"] = {key: previous[key] for key in ("intervals", "embed_color", "image", "at_start") if key in previous} | config["extras"]
                if fields["role"] and fields["role"] == event["role"]:
                    config["extras"]["notification_roles"] = previous.get("notification_roles", [])
                config["extras"]["auto_check_close"] = previous.get("auto_check_close", True)
                minutes = fields.get("close_before")
                cutoff = previous["closes"] if minutes is None or minutes<0 else fields["starts"]-minutes*60
                config.update(check_before=previous["check_before"], check_after=previous["check_after"], closes=cutoff)
                await bot.call("set_registration", number, member.id, **config, confirm=True)
                await bot.call("event_options", number, fields["role"], event["emergency"])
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
                await bot.call("registration_state", number, member.id, key)
            elif key.startswith("kick:"):
                await bot.call("leave", number, int(key.split(":")[1]), member.id)
            elif key.startswith("attendance:"):
                _, player, present = key.split(":")
                await bot.call("confirm", number, int(player), member.id, None if present == "?" else present == "1")
                await bot.call("audit", guild.id, number, member.id, "Скорректирован учёт участия в сборе")
            elif await bot.call("transition", number, key):
                await bot.call("audit", guild.id, number, member.id,
                               "Сбор завершён" if key == "completed" else "Сбор отменён")
            bot.dirty.add(number)

    async def save_capt_settings(self,guild_id,rate,roles,**approval):
        guild=self.resolve_guild(guild_id)
        actor,_=await self.operator(guild,administrator=True)
        fresh={role.id for role in await guild.fetch_roles()}-{guild_id}
        if not set(roles)<=fresh:
            raise ValueError("Одна из ролей проверки недоступна на этом сервере.")
        plan=await self.bot.call("capt_rate_apply",guild_id,actor.id,rate,roles=list(dict.fromkeys(roles)),**approval)
        self.bot.dirty.update(item["event"] for item in plan["events"])

    async def desktop_settlement(self,guild_id,action,**values):
        guild=self.resolve_guild(guild_id)
        actor,_=await self.operator(guild,administrator=True)
        if action=="export":
            return await self.bot.call("settlement_export",guild_id,actor.id,**values)
        return await self.bot.call("settlement_action",guild_id,actor.id,action=action,**values)

    async def desktop_payout(self,guild_id,action,**fields):
        guild=self.resolve_guild(guild_id)
        actor,_=await self.operator(guild,administrator=True)
        return await self.bot.call("payout_action",guild_id,actor.id,action,**fields)

    async def desktop_capt(self,guild_id,event,action,**fields):
        guild = self.resolve_guild(guild_id)
        member,tier = await self.operator(guild,administrator=action not in ("finish","finish_results"))
        bot = self.bot
        async with bot.event_lock(event):
            row = await bot.call("capt_detail",guild_id,event)
            if action in ("finish","finish_results"):
                if tier < 2 and row["organizer"] != member.id:
                    raise ValueError("Завершать можно только свои капты.")
                config=await bot.call("registration",event)
                if config.get("rc4_finish_minutes"):
                    if config.get("rc5_event") and tier<2:
                        raise ValueError("Исход капта выбирает руководство.")
                    await bot.call("finish_capt",guild_id,event,member.id,fields["outcome"])
                elif action=="finish_results":
                    await bot.call("complete_capt_results",guild_id,event,member.id,fields["outcome"],fields["entries"],digest=fields["digest"])
                else:
                    await bot.call("finish_capt",guild_id,event,member.id,fields["outcome"])
            elif action == "historical":
                await bot.call("finish_capt",guild_id,event,member.id,fields["outcome"],historical=True,
                               reason=fields["reason"])
            else:
                await bot.call("capt_change",guild_id,event,member.id,action,**fields)
            bot.dirty.add(event)

    async def desktop_capt_sheet(self,guild_id,action,**fields):
        guild = self.resolve_guild(guild_id)
        member,_ = await self.operator(guild,administrator=True)
        return await self.bot.call("capt_sheet_action",guild_id,member.id,action,**fields)
