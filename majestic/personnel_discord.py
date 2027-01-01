"""Private Discord entry points and durable promotion delivery."""
import json
import logging
import re
import time
from datetime import datetime, timezone

import discord

from .bot import QUIET
from .control import SafeModal, SafeView, add_button, wizard_reply
from .personnel import CRITERIA, PANELS, RANKS, normalize_config, rank_for
from .rank_catalog import active_ranks, catalog_of, matching_ranks, next_rank, rank_position, rank_row, rank_title, PERIODS, OPS
from .discord_profiles import parse_nickname

LOG = logging.getLogger(__name__)
ACCENT = 0xb51e38
STATUS = {"pending": "На рассмотрении", "sync": "Ожидает синхронизации", "cancelled": "Отменена",
          "rejected": "Отклонена", "accepted": "Принята", "conflict": "Требуется сверка ролей"}
DIRECTIONS = {"": "—", "caller": "Коллер", "recruiter": "Рекрут", "both": "Коллер и рекрут"}


def embed(title, description):
    return discord.Embed(title=f"CRAMER | {title}", description=description or None, color=ACCENT)


def escaped(value, limit=650):
    return discord.utils.escape_markdown(str(value or "")[:limit])


def roles_of(member):
    return {role.id for role in member.roles}


def assert_person(interaction, scope):
    if (interaction.guild_id, interaction.user.id) != scope:
        raise ValueError("Откройте собственное меню.")


async def private_member(bot, interaction, scope, *, fresh=False):
    assert_person(interaction, scope)
    await bot.require_guild(scope[0])
    member = await interaction.guild.fetch_member(scope[1]) if fresh else interaction.user
    if member.bot or member.pending:
        raise ValueError("Меню доступно участникам сервера.")
    return member


def is_family(member, guild, settings, promotion):
    family = {promotion["family"]} if promotion["family"] else set(settings.get("family_roles", ()))
    return bool(roles_of(member) & (family - {0, guild}))


async def check_family(bot, interaction, scope, *, fresh=False):
    member = await private_member(bot, interaction, scope, fresh=fresh)
    settings = await bot.call("settings", scope[0])
    promotion = await bot.call("people_config", scope[0], "promotion")
    if not is_family(member, scope[0], settings, promotion):
        raise ValueError("Требуется действующая семейная роль.")
    return member, promotion


async def authorized(bot, guild, actor_id, area, right, *, context=None):
    await bot.require_guild(guild.id)
    config = await bot.call("people_config", guild.id, area)
    if not config["enabled"]:
        raise ValueError("Функция отключена в настройках этого сервера.")
    if context and context[0] not in {config[key] for key in context[1]}:
        raise ValueError("Перейдите в настроенный закрытый канал.")
    actor = await guild.fetch_member(actor_id)
    if actor.bot or actor.pending or not roles_of(actor).intersection(config[right]):
        raise ValueError("У вашей роли нет разрешения на это действие.")
    if context:
        channel = await guild.fetch_channel(context[0])
        if not channel.permissions_for(actor).view_channel:
            raise ValueError("Канал управления больше недоступен.")
    return actor, config


async def checked_channel(guild, number, *, closed=False, embed_links=True, history=True):
    if not number:
        raise ValueError("Канал не настроен.")
    channel = await guild.fetch_channel(number)
    if not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id:
        raise ValueError("Нужен действующий текстовый канал выбранного сервера.")
    permission = channel.permissions_for(guild.me)
    if not (permission.view_channel and permission.send_messages) or (embed_links and not permission.embed_links
            or history and not permission.read_message_history):
        raise ValueError(f"У бота недостаточно прав в «{channel.name}».")
    if closed and channel.permissions_for(guild.default_role).view_channel:
        raise ValueError(f"Закройте «{channel.name}» для @everyone.")
    return channel


def validate_role_assignment(role, guild, actor):
    if (role is None or role.is_default() or role.managed or role.permissions.administrator
            or not guild.me.guild_permissions.manage_roles or role >= guild.me.top_role
            or actor.id != guild.owner_id and role >= actor.top_role):
        raise ValueError("Проверьте «Управлять ролями» и иерархию Discord для назначаемых ролей.")


async def validate_settings(guild, actor, area, data, *, catalog=None):
    config = normalize_config(area, data, guild.id,catalog=catalog)
    configured_roles = set().union(*(config[key] for key in PANELS[area]["roles"]))
    roles = {role.id: role for role in await guild.fetch_roles()}
    if area == "promotion":
        rank_roles=[rank["role"] for rank in active_ranks({"catalog":catalog})] if catalog else list(config["ranks"].values())
        mapped = [config[key] for key in ("caller", "recruiter")] + (rank_roles if catalog else rank_roles[:6])
        for role in filter(None, mapped):
            validate_role_assignment(roles.get(role), guild, actor)
        configured_roles.update(filter(None, (*rank_roles, config["family"])))
        if config["enabled"] and not catalog and config["ranks"]["9"] not in config["leaders"]:
            raise ValueError("Добавьте сопоставленную роль лидера в право финального решения.")
    if configured_roles.difference(roles):
        raise ValueError("Удалённые роли нужно заменить или снять.")
    for key in PANELS[area]["channels"]:
        if config[key]:
            await checked_channel(guild, config[key], closed=True)
    if area == "publication":
        for identifier in config["destinations"]:
            await checked_channel(guild, identifier, embed_links=False)
    return config


class Form(SafeModal):
    def __init__(self, title, fields, callback, *, choices=None, checklist=None):
        super().__init__(title=title)
        self.callback = callback
        self.inputs = []
        for label, default, maximum, required in fields:
            item=discord.ui.TextInput(label=label, default=default, max_length=maximum,
                required=required, style=discord.TextStyle.paragraph if maximum > 140 else discord.TextStyle.short)
            self.inputs.append(item)
            self.add_item(item)
        self.choice = None
        if choices:
            self.choice=discord.ui.Select(options=[discord.SelectOption(label=label, value=value) for value,label in choices])
            self.add_item(discord.ui.Label(text="Направление",component=self.choice))
        self.checklist = None
        if checklist:
            self.checklist=discord.ui.CheckboxGroup(min_values=len(checklist),max_values=len(checklist),
                options=[discord.CheckboxGroupOption(label=label,value=str(index)) for index,label in enumerate(checklist)])
            self.add_item(discord.ui.Label(text="Подтвердите каждый ручной пункт",component=self.checklist))
            self.checklist_size=len(checklist)

    async def on_submit(self, interaction):
        if self.checklist is not None and len(set(self.checklist.values))!=self.checklist_size:
            raise ValueError("Проверьте и подтвердите ручные требования.")
        values=[str(item.value).strip() for item in self.inputs]
        if self.choice is not None:
            values.append(self.choice.values[0])
        await self.callback(interaction,*values)


async def acknowledge(interaction):
    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True,
            thinking=not getattr(getattr(getattr(interaction, "message", None), "flags", None), "ephemeral", False))


async def search_form(interaction, callback, initial=""):
    await interaction.response.send_modal(Form("Поиск", [("Ник или Static ID", initial, 85, False)], callback))


def show_button(view, label, callback, *, row=None, primary=False):
    return add_button(view, label, callback, discord.ButtonStyle.primary if primary else discord.ButtonStyle.secondary, row=row)


def navigation(view, page, pages, redraw, *, row=0):
    async def previous(current):
        await redraw(current, page-1)

    async def following(current):
        await redraw(current, page+1)

    show_button(view, "Назад", previous, row=row).disabled = page == 0
    show_button(view, "Далее", following, row=row).disabled = page + 1 >= pages


def family_pages(rows, query, config, requested=0, size=15):
    unique = {row["member"]: row for row in rows}
    filtered = [row | {"level": rank_for(config, row["roles"])} for row in unique.values()
                if query.casefold() in f"{row['name']} {row.get('static_id') or ''}".casefold()]
    filtered.sort(key=lambda row: (-rank_position(config,row["level"]), row["name"].casefold(), row["member"]))
    count = len(filtered)
    pages = max(1, (count + size - 1) // size)
    page = min(max(0, requested), pages-1)
    return len(unique), count, page, pages, filtered[page*size:(page+1)*size]


async def guild_roster(bot, guild, *, fetch=False):
    options = await bot.call("people_config", guild.id, "promotion")
    settings = await bot.call("settings", guild.id)
    if guild.unavailable:
        complete = False
        people = []
    elif guild.chunked and not fetch:
        complete = True
        people = guild.members
    else:
        try:
            people = [member async for member in guild.fetch_members(limit=None)]
            complete = True
        except (discord.HTTPException, discord.ClientException, OSError):
            people, complete = guild.members, False
    cached = {row["member"]: dict(row) for row in await bot.call("directory", guild.id)}
    if not people and not complete:
        rows = [dict(member=row["member"], name=row["nickname"] or row["name"], static_id=row["static_id"],
                     roles={int(role) for role in json.loads(row["roles"]) if str(role).isdecimal()}) for row in cached.values()]
    else:
        rows = []
        for member in people:
            if member.bot or member.pending or not is_family(member, guild.id, settings, options):
                continue
            nickname, static_id, _ = parse_nickname(member.display_name)
            saved = cached.get(member.id, {})
            rows.append(dict(member=member.id, name=saved.get("nickname") or nickname,
                             static_id=saved.get("static_id") or static_id, roles=roles_of(member)))
    return rows, options, complete


async def family_directory(bot, interaction, scope, page=0, query="", *, fetch=False):
    await private_member(bot, interaction, scope)
    await acknowledge(interaction)
    rows, config, complete = await guild_roster(bot, interaction.guild, fetch=fetch)
    total, count, page, pages, entries = family_pages(rows, query, config, page)
    intro = f"Участников: {total}" if complete else f"Участников в доступном составе: {total} · Полный список недоступен"
    if query:
        intro += f"\nНайдено: {count}"
    body = [f"{intro}\nСтраница {page + 1}/{pages}"]
    last = None
    for row in entries:
        rank = row["level"]
        if rank != last:
            body.append(f"\n**{rank_position(config,rank)} · {escaped(rank_title(config,rank),80)}**" if rank else "**Без назначенного ранга**")
            last = rank
        duties = [label for key, label in (("caller", "Коллер"), ("recruiter", "Рекрут"))
                  if config[key] in row["roles"]]
        body.append(escaped(row["name"], 60) + (" · " + " / ".join(duties) if duties else ""))
    if not entries:
        body.append("Участники не найдены.")
    view = SafeView(timeout=900)

    async def redraw(current, new_page):
        await family_directory(bot, current, scope, new_page, query)

    async def search(current):
        assert_person(current, scope)

        async def apply(submitted, value):
            await family_directory(bot, submitted, scope, 0, value)

        await search_form(current, apply, query)

    async def refresh(current):
        await family_directory(bot, current, scope, page, query, fetch=True)

    async def back(current):
        assert_person(current, scope)
        from .family_hub import hub_private
        await hub_private(bot, current, *scope)

    navigation(view, page, pages, redraw)
    show_button(view, "Поиск", search, row=0)
    show_button(view, "Обновить", refresh, row=0)
    show_button(view, "К панели", back, row=0)
    show_button(view,"Ранги и условия",lambda current:family_ranks(bot,current,scope),row=1)
    await wizard_reply(interaction, None, view, embed=embed("СОСТАВ СЕМЬИ", "\n".join(body)))


async def family_ranks(bot,interaction,scope,page=0,identifier=None,rule_page=0):
    await private_member(bot,interaction,scope)
    config=await bot.call("people_config",scope[0],"promotion")
    ranks=active_ranks(config)
    count=max(1,(len(ranks)+9)//10)
    page=max(0,min(page,count-1))
    view=SafeView(timeout=900)
    rank=rank_row(config,identifier)
    if rank and not rank["archived"]:
        rules=[rule for rule in rank["rules"] if rule.get("enabled",True)]
        pages=max(1,(len(rules)+9)//10)
        rule_page=min(max(0,rule_page),pages-1)
        lines=[f"**{escaped(rank['name'],80)}**", "Доступен по заявке" if rank["application"] else "Назначается руководством",
               f"Страница требований {rule_page+1}/{pages}"]
        for rule in rules[rule_page*10:(rule_page+1)*10]:
            descriptor="Ручная проверка" if rule["kind"] in ("manual","leader","recommend") else (
                "Нет действующего блокирующего взыскания" if rule["kind"]=="clear" else
                f"{OPS.get(rule.get('operator','>='),'')} {rule.get('threshold',0)} · {PERIODS[rule.get('period','rank')]}")
            lines.append(f"• {escaped(rule['title'],85)} · {descriptor}")
        if not rules:
            lines.append("Условия проверяет руководство.")
        navigation(view,rule_page,pages,lambda current,index:family_ranks(bot,current,scope,page,identifier,index))
        show_button(view,"К рангам",lambda current:family_ranks(bot,current,scope,page),row=0)
    else:
        selection=ranks[page*10:(page+1)*10]
        lines=[f"Ранги · {len(ranks)} · Страница {page+1}/{count}"]
        for item in selection:
            lines.append(f"{rank_position(config,item['id'])}. {escaped(item['name'],80)}")
        duties=[label for key,label in (("caller","Коллер"),("recruiter","Рекрут")) if config[key]]
        if duties:
            lines.append("Должности: "+", ".join(duties))
        select=discord.ui.Select(placeholder="Требования ранга",options=[
            discord.SelectOption(label=item["name"][:100],value=str(item["id"])) for item in selection],row=1)
        async def select_rank(current):
            await family_ranks(bot,current,scope,page,int(select.values[0]))
        select.callback=select_rank
        view.add_item(select)
        navigation(view,page,count,lambda current,index:family_ranks(bot,current,scope,index))
        show_button(view,"К составу",lambda current:family_directory(bot,current,scope),row=0)
    await wizard_reply(interaction,None,view,embed=embed("РАНГИ И УСЛОВИЯ","\n".join(lines)))


async def family_history(bot, interaction, scope, cursor=None, previous=()):
    await check_family(bot, interaction, scope)
    records = await bot.call("people_audit", *scope, before=cursor)
    visible = records[:10]
    content = "\n".join(f"<t:{row['stamp']}:d> · {row['action']}" for row in visible) or "Записей пока нет."
    view = SafeView(timeout=900)

    async def forward(current):
        await family_history(bot, current, scope, visible[-1]["id"], (*previous, cursor))

    async def earlier(current):
        await family_history(bot, current, scope, previous[-1], previous[:-1])

    async def back(current):
        await personal_profile(bot, current, scope)

    if previous:
        show_button(view, "Предыдущая", earlier)
    if len(records) > 10:
        show_button(view, "Далее", forward)
    show_button(view, "Назад", back)
    await wizard_reply(interaction, None, view, embed=embed("ИСТОРИЯ", content))


async def personal_profile(bot, interaction, scope):
    member, options = await check_family(bot, interaction, scope)
    progress = await bot.call("people_progress", *scope, roles_of(member))
    rows = await bot.call("directory", scope[0], member=scope[1])
    saved = dict(rows[0]) if rows else {}
    nickname, static_id, _ = parse_nickname(member.display_name)
    duties = [label for key, label in (("caller", "Коллер"), ("recruiter", "Рекрут")) if options[key] in roles_of(member)]
    card = embed("МОЙ ПРОФИЛЬ", f"{escaped(saved.get('nickname') or nickname, 90)} | {saved.get('static_id') or static_id or '—'}")
    card.set_thumbnail(url=member.display_avatar.url)
    card.add_field(name="Текущий ранг", value=progress["rank_name"])
    card.add_field(name="Обязанности", value=" / ".join(duties) or "—")
    if progress["blocks"]:
        card.add_field(name="Активные блокировки",value=str(progress["blocks"]))
    if progress["target"]:
        card.add_field(name="Следующий ранг", value=progress["target_name"], inline=False)
        if progress["required"]:
            level=progress["count"]
            total=progress["required"]
            bar="▰"*min(10,level*10//total)+"▱"*max(0,10-level*10//total)
            card.add_field(name="Мероприятия с получения ранга",value=(f"{bar}  {level}/{total}"
                if progress["since"] is not None else "Начало отсчёта не установлено"),inline=False)
    if progress["since"] is not None:
        card.add_field(name="В текущем ранге с",value=f"<t:{progress['since']}:D>")
    if progress.get("joined") is not None:
        card.add_field(name="В семье с",value=f"<t:{progress['joined']}:D>")
    if not progress["blocks"]:
        card.add_field(name="Активные блокировки",value="Нет")
    view = SafeView(timeout=900)

    async def promote(current):
        await promotion_profile(bot, current, scope)

    async def discipline(current):
        from .discipline_discord import my_sanctions
        await my_sanctions(bot, current, scope)

    async def history(current):
        await family_history(bot, current, scope)

    async def back(current):
        assert_person(current, scope)
        from .family_hub import hub_private
        await hub_private(bot, current, *scope)

    async def leave(current):
        from .leave_discord import leave_menu
        await leave_menu(bot, current, owner=scope[1])

    for label, callback in (("Повышение", promote), ("Мои взыскания", discipline), ("Мой отпуск", leave),
                            ("История", history), ("Назад", back)):
        show_button(view, label, callback)
    await wizard_reply(interaction, None, view, embed=card)


def progress_text(progress,page=0):
    target=progress["target"]
    title=progress.get("rank_name") or RANKS[progress["rank"]]
    if target:
        title+=f" → {progress.get('target_name') or RANKS[target]}"
    lines=[f"**{escaped(title,165)}**"]
    if progress["required"]:
        lines.append(f"Мероприятия: {progress['count']}/{progress['required']}")
    if progress["reason"]:
        lines.append(escaped(progress["reason"],300))
    checks=progress.get("checks",())
    if checks:
        statuses={"passed":"Выполнено","failed":"Не выполнено","review":"Ручная проверка",
                  "unknown":"Нет данных","disabled":"Отключено"}
        for rule in checks[page*12:(page+1)*12]:
            value=rule["value"]
            condition=f" · {value} {rule['operator']} {rule['threshold']}" if value is not None else ""
            deadline = f" · до <t:{rule['cycle_deadline']}:f>" if "cycle_deadline" in rule else ""
            if rule.get("cycle_waiting"):
                deadline = " · отсчёт начнётся с первого посещения"
            if rule.get("cycle_retained"):
                deadline = " · выполнение сохранено до решения"
            if rule.get("cycle_paused") and not rule.get("cycle_retained"):
                deadline = f" · пауза, осталось {rule['cycle_remaining'] // 3600} ч."
            lines.append(f"• {escaped(rule['title'],100)} · {statuses[rule['status']]}{condition}{deadline}")
    elif target and not progress.get("catalog_revision"):
        lines.extend(f"• {criterion} · ручная проверка" for criterion in CRITERIA.get(target,()))
        if target == 4:
            lines.append("• Рекомендация старшего состава")
        if target == 5:
            lines.append("• Финальное решение лидера")
    return "\n".join(lines)


async def promotion_profile(bot, interaction, scope, *, status=False,page=0,apply=False,authorize=None):
    member, config = await check_family(bot, interaction, scope)
    progress = await bot.call("people_progress", *scope, roles_of(member))
    current = await bot.call("promotion_current", *scope)
    view = SafeView(timeout=900)

    async def submit_dialog(clicked):
        assert_person(clicked, scope)

        async def submit(submitted, reason, direction=""):
            await acknowledge(submitted)
            if authorize:
                await authorize(submitted)
            fresh, _ = await check_family(bot, submitted, scope, fresh=True)
            choice = {"коллер": "caller", "рекрут": "recruiter", "оба": "both"}.get(direction.casefold(), direction)
            latest=await bot.call("people_progress",*scope,roles_of(fresh))
            if (latest["target"],latest["catalog_revision"])!=(progress["target"],progress["catalog_revision"]):
                raise ValueError("Условия изменились. Откройте повышение заново.")
            number = await bot.call("promotion_submit", *scope, roles_of(fresh), choice, reason)
            await try_promotion_card(bot, submitted.guild, number)
            await promotion_profile(bot, submitted, scope, status=True)

        fields = [("Почему хотите повыситься?", "", 650, True)]
        choices=list(DIRECTIONS.items())[1:] if progress["duties"] else None
        await clicked.response.send_modal(Form("Подать заявку на повышение",fields,submit,choices=choices))

    async def cancel(clicked):
        assert_person(clicked, scope)
        await bot.call("promotion_decide", scope[0], current["id"], scope[1], "cancel")
        await try_promotion_card(bot, clicked.guild, current["id"])
        await promotion_profile(bot, clicked, scope, status=True)

    async def own(clicked):
        await promotion_profile(bot, clicked, scope, status=True)

    async def back(clicked):
        if status:
            await promotion_profile(bot, clicked, scope)
        else:
            await personal_profile(bot, clicked, scope)

    if status:
        body = "Заявка пока не подавалась."
        if current is not None:
            body = f"**{STATUS[current['state']]}** · {escaped(rank_title(config,current['rank']),80)}\n{escaped(current['reason'])}"
            if current["state"] == "rejected":
                body += f"\nПричина: {escaped(current['decision'], 550)}"
            if current["state"] == "pending":
                show_button(view, "Отменить заявку", cancel)
    else:
        pages=max(1,(len(progress.get("checks",()))+11)//12)
        page=max(0,min(page,pages-1))
        body = progress_text(progress,page)
        if pages>1:
            body+=f"\nСтраница требований {page+1}/{pages}"
            navigation(view,page,pages,lambda current,index:promotion_profile(bot,current,scope,page=index),row=1)
        if not progress["reason"] and (not current or current["state"] not in ("pending", "sync")):
            if apply:
                return await submit_dialog(interaction)
            show_button(view, "Подать заявку", submit_dialog, primary=True)
        show_button(view, "Моя заявка", own)
        if progress["blocks"]:
            from .discipline_discord import my_sanctions
            show_button(view,"Мои взыскания",lambda current:my_sanctions(bot,current,scope))
    show_button(view, "Назад", back)
    card=embed("МОЯ ЗАЯВКА" if status else "ПОВЫШЕНИЕ",body)
    if status and current:
        snapshot=await bot.call("promotion_snapshot",scope[0],current["id"])
        old=snapshot["current_rank"] if snapshot else None
        card.add_field(name="Текущий → целевой",value=f"{rank_title(config,old)} → {rank_title(config,current['rank'])}")
        if progress["required"]:
            card.add_field(name="Мероприятия",value=f"{progress['count']}/{progress['required']}")
        card.add_field(name="Проверка",value=STATUS[current["state"]])
    await wizard_reply(interaction,None,view,embed=card)


class PromotionButton(discord.ui.DynamicItem[discord.ui.Button], template=r"cramer:p:(?P<key>[a-z]+):(?P<id>[0-9]+)"):
    def __init__(self, key, number):
        self.key, self.number = key, number
        label = {"check": "Проверить условия", "recommend": "Рекомендовать", "accept": "Принять", "reject": "Отказать"}
        super().__init__(discord.ui.Button(label=label[key], custom_id=f"cramer:p:{key}:{number}",
                  style=discord.ButtonStyle.danger if key == "reject" else discord.ButtonStyle.secondary))

    @classmethod
    async def from_custom_id(cls, interaction, item, match: re.Match[str]):
        return cls(match["key"], int(match["id"]))

    async def callback(self, interaction):
        from .discord_response import report_error
        try:
            await review_promotion(interaction.client, interaction, self.number, self.key)
        except Exception as error:
            await report_error(interaction, error)


async def promotion_context(bot, interaction, number, right):
    guild = interaction.guild
    if guild is None:
        raise ValueError("Заявка доступна только в закрытом канале сервера.")
    actor, config = await authorized(bot, guild, interaction.user.id, "promotion", right,
                                       context=(interaction.channel_id, ("review",)))
    row = await bot.call("promotion", guild.id, number)
    if (interaction.message and interaction.message.id != row["message"]) or row["member"] == actor.id:
        raise ValueError("Откройте действующую карточку другого участника.")
    if row["state"] != "pending":
        raise ValueError("По этой заявке уже принято решение.")
    target = await guild.fetch_member(row["member"])
    return actor, config, row, target


async def review_promotion(bot, interaction, number, action):
    if action in ("check", "recommend"):
        await acknowledge(interaction)
    right = {"check": "reviewers", "recommend": "recommend", "accept": "approve", "reject": "approve"}[action]
    actor, config, row, target = await promotion_context(bot, interaction, number, right)
    guild = interaction.guild
    if action == "check":
        progress = await bot.call("people_progress", guild.id, target.id, roles_of(target))
        body = progress_text(progress)
        if row["recommended"]:
            body += f"\nРекомендация: <@{row['recommended']}>"
        return await wizard_reply(interaction, None, embed=embed("ПРОВЕРКА УСЛОВИЙ", body))
    if action == "recommend":
        await bot.call("promotion_decide", guild.id, number, actor.id, action)
        await try_promotion_card(bot, guild, number)
        return await wizard_reply(interaction, "Рекомендация сохранена.")

    origin = (guild.id, actor.id)
    target_rank=rank_row(config,row["rank"])
    catalog_revision=catalog_of(config)["revision"]
    setting_revision=config["revision"]
    manual=[item for item in target_rank["rules"] if item["kind"]=="manual" and item.get("enabled",True)] if target_rank else []
    image_count = sum(item.get("evidence", "").endswith("image") for item in manual) if action == "accept" else 0
    upload = None
    if image_count:
        if image_count > 10:
            raise ValueError("Discord принимает не более десяти файлов в форме.")
        upload = discord.ui.FileUpload(min_values=image_count, max_values=image_count)

    async def submit(current, detail, answers="", duties=""):
        if not manual or not catalog_revision:
            duties=answers or duties
            answers=""
        assert_person(current, origin)
        await acknowledge(current)
        fresh, config, row, target = await promotion_context(bot, current, number, right)
        async with bot.event_lock(("personnel", guild.id, target.id)):
            if action == "accept":
                if catalog_of(config)["revision"]!=catalog_revision or config["revision"]!=setting_revision:
                    raise ValueError("Требования изменились. Откройте решение заново.")
                if catalog_revision and row["recommended"]:
                    recommender=await guild.fetch_member(row["recommended"])
                    if not roles_of(recommender).intersection(config["recommend"]):
                        raise ValueError("Рекомендующий больше не имеет нужной роли.")
                plan = await promotion_plan(guild, fresh, target, config, row, duties)
                if manual and catalog_revision:
                    lines=answers.splitlines()
                    if len(lines)!=len(manual):
                        raise ValueError("Введите по одному подтверждению для каждого условия.")
                    evidence={}
                    for index,(rule,answer) in enumerate(zip(manual,lines)):
                        value=answer.strip()
                        mode=rule.get("evidence","check").removesuffix("_image")
                        if mode=="image" and value=="-":
                            evidence[str(index)]=True
                        elif mode=="check" and value.casefold()=="да":
                            evidence[str(index)]=True
                        elif mode=="number" and value.isascii() and value.isdecimal() and len(value)<=9:
                            evidence[str(index)]=int(value)
                        elif mode=="text" and value:
                            evidence[str(index)]=value
                        else:
                            raise ValueError(f"Проверьте формат подтверждения для условия {index+1}.")
                    plan["evidence"]=evidence
                proof = []
                if upload is not None:
                    from .evidence import MAX_BYTES
                    files = upload.values
                    if len(files) != image_count or sum(item.size for item in files) > MAX_BYTES:
                        raise ValueError("Прикрепите все скриншоты общим размером до 4 МБ.")
                    proof = [await item.read() for item in files]
                await bot.call("promotion_decide", guild.id, number, fresh.id, "accept", detail,
                               plan=plan, roles=roles_of(target), **({"proof": proof} if upload else {}))
                try:
                    await synchronize_promotion(bot, guild, number)
                except (discord.HTTPException, OSError, ValueError):
                    LOG.warning("Назначение ранга будет сверено повторно")
            else:
                await bot.call("promotion_decide", guild.id, number, fresh.id, "reject", detail)
        await try_promotion_card(bot, guild, number)
        result = await bot.call("promotion", guild.id, number)
        await wizard_reply(current, STATUS[result["state"]])

    fields = [("Подтвердите ручные условия" if action == "accept" else "Причина отказа", "", 550, True)]
    choices=list(DIRECTIONS.items())[1:] if action=="accept" and target_rank and target_rank["duties"] else None
    checklist=CRITERIA.get(row["rank"]) if action=="accept" and not catalog_revision else None
    if action=="accept" and manual and catalog_revision:
        fields.append(("Доказательства · по строке на условие","",3500,True))
    modal = Form("Решение по повышению",fields,submit,choices=choices,checklist=checklist)
    if upload is not None:
        modal.add_item(discord.ui.Label(text="Скриншоты в порядке условий", component=upload,
                                      description="Для условия только со скриншотом введите - в строке ответа."))
    await interaction.response.send_modal(modal)


async def promotion_plan(guild, actor, candidate, config, row, duties):
    if candidate.id == guild.owner_id or candidate.guild_permissions.administrator:
        raise ValueError("Этот участник защищён иерархией.")
    if actor.id != guild.owner_id and candidate.top_role >= actor.top_role:
        raise ValueError("Участник выше или равен вам в иерархии.")
    new = row["rank"]
    actor_roles = roles_of(actor)
    target=rank_row(config,new)
    if target is None or target["archived"]:
        raise ValueError("Целевой ранг недоступен.")
    needs_leader=any(rule["kind"]=="leader" and rule.get("enabled",True) for rule in target["rules"])
    if needs_leader and (not actor_roles.intersection(config["leaders"]) or
            "catalog" not in config and config["ranks"]["9"] not in actor_roles):
        raise ValueError("Решение должен подтвердить Лидер.")
    previous = roles_of(candidate)
    role = target["role"]
    represented=matching_ranks(config,previous)
    if len(represented)!=1 or (next_rank(config,represented[0]) or {}).get("id")!=new or not target["application"]:
        raise ValueError("Текущий ранг изменился или требуется сверка.")
    old={rank_row(config,represented[0])["role"]}
    changes = {role}
    if target["duties"]:
        selected = {"коллер": {"caller"}, "рекрут": {"recruiter"}, "оба": {"caller", "recruiter"}}.get(duties.casefold()) or ({"caller","recruiter"} if duties=="both" else {duties} if duties in ("caller","recruiter") else None)
        requested = {"caller", "recruiter"} if row["direction"] == "both" else {row["direction"]}
        if not selected or not selected <= requested or not actor_roles.intersection(config["duties"]):
            raise ValueError("Одобрите запрошенные обязанности уполномоченной ролью.")
        changes.update(config[key] for key in selected)
    by_id = {current.id: current for current in await guild.fetch_roles()}
    for key in old | changes:
        validate_role_assignment(by_id.get(key), guild, actor)
    return {"remove": sorted(old), "add": sorted(changes), "protected": sorted(set(config["ranks"].values()) | {config["caller"], config["recruiter"]}),
            "before": sorted(previous), "family": config["family"], "target": role, "revision": config["revision"],
            "catalog_revision":catalog_of(config)["revision"],"leader":needs_leader,"duties":target["duties"]}


async def synchronize_promotion(bot, guild, number):
    row = await bot.call("promotion", guild.id, number)
    if row["state"] != "sync":
        return
    plan = json.loads(row["plan"])
    candidate = await guild.fetch_member(row["member"])
    actual = roles_of(candidate)
    removed, added = set(plan["remove"]), set(plan["add"])
    if added <= actual and not removed & actual and plan["family"] in actual:
        return await bot.call("promotion_synced", guild.id, number, actual)
    before = set(plan["before"])
    controlled = set(plan["protected"])
    if (actual ^ before) & (controlled - removed - added) or plan["family"] not in actual:
        return await bot.call("promotion_synced", guild.id, number, actual, conflict=True)
    actor, config = await authorized(bot, guild, row["reviewer"], "promotion", "approve")
    if (plan.get("leader",row["rank"]==5) and not roles_of(actor).intersection(config["leaders"])
            or plan.get("duties",row["rank"]==6) and not roles_of(actor).intersection(config["duties"])):
        raise ValueError("У ответственного больше нет права на утверждение.")
    if candidate.id==guild.owner_id or candidate.guild_permissions.administrator:
        return await bot.call("promotion_synced",guild.id,number,actual,conflict=True)
    altered=plan["revision"]!=config["revision"] or plan.get("catalog_revision",0)!=catalog_of(config)["revision"]
    by_id = {role.id: role for role in await guild.fetch_roles()}
    for role in added | removed:
        validate_role_assignment(by_id.get(role), guild, actor)
    progress = await bot.call("people_progress", guild.id, candidate.id, before)
    if altered or progress["reason"]:
        # Roll back only the managed role changes made by this intent. Leave external roles alone.
        for role in removed - actual:
            await candidate.add_roles(by_id[role], reason="Cramer · восстановление исходного ранга")
        for role in (added - before) & actual:
            await candidate.remove_roles(by_id[role], reason="Cramer · восстановление исходного ранга")
        return await bot.call("promotion_synced", guild.id, number, before, conflict=True)
    for role in added - actual:
        await candidate.add_roles(by_id[role], reason="Cramer · одобренное повышение")
    for role in removed & actual:
        await candidate.remove_roles(by_id[role], reason="Cramer · обновление ранга")
    verified = await guild.fetch_member(candidate.id)
    await bot.call("promotion_synced", guild.id, number, roles_of(verified))


async def deliver_promotion(bot, guild, number):
    row = await bot.call("promotion", guild.id, number)
    config = await bot.call("people_config", guild.id, "promotion")
    if not config["enabled"]:
        return
    channel = await checked_channel(guild, config["review"], closed=True)
    snapshot=await bot.call("promotion_snapshot",guild.id,number)
    old=snapshot["current_rank"] if snapshot else None
    target_rank=rank_row(config,row["rank"])
    manual=[item["title"] for item in target_rank["rules"] if item["kind"] in ("manual","recommend","leader")
            and item.get("enabled",True)] if target_rank else []
    needs_recommendation=target_rank and any(item["kind"]=="recommend" and item.get("enabled",True)
                                            for item in target_rank["rules"])
    card = embed("ПОВЫШЕНИЕ ПРИНЯТО" if row["state"]=="accepted" else "ЗАЯВКА НА ПОВЫШЕНИЕ",
        f"<@{row['member']}> · {STATUS[row['state']]}\n{escaped(rank_title(config,old),80)} → "
        f"**{escaped(rank_title(config,row['rank']),80)}**\n{escaped(row['reason'])}")
    if row["state"]=="pending":
        target=await guild.fetch_member(row["member"])
        progress=await bot.call("people_progress",guild.id,target.id,roles_of(target))
        if progress["required"]:
            card.add_field(name="Мероприятий",value=f"{progress['count']}/{progress['required']}")
        card.add_field(name="Блокирующих взысканий",value=str(progress["blocks"]) if progress["blocks"] else "Нет")
        if manual:
            card.add_field(name="Ручные условия",value="\n".join("• "+escaped(item,85) for item in manual)[:990],inline=False)
    if row["state"]=="accepted":
        card.add_field(name="Роли",value="Назначение подтверждено Discord")
        card.add_field(name="Новый отсчёт",value="С момента назначения")
    if row["direction"]:
        card.add_field(name="Направление", value=DIRECTIONS[row["direction"]], inline=False)
    if row["recommended"]:
        card.add_field(name="Рекомендация", value=f"<@{row['recommended']}>")
    if row["reviewer"]:
        card.add_field(name="Ответственный", value=f"<@{row['reviewer']}>")
        if row["decision"]:
            card.add_field(name="Решение", value=escaped(row["decision"], 550), inline=False)
    card.timestamp = discord.utils.utcnow()
    view = None
    if row["state"] == "pending":
        view = SafeView(timeout=None)
        for key in ("check", "recommend", "accept", "reject"):
            if key != "recommend" or needs_recommendation and not row["recommended"]:
                view.add_item(PromotionButton(key, number))
    original = None
    if row["message"] and row["channel"] == channel.id:
        try:
            original = await channel.fetch_message(row["message"])
        except discord.NotFound:
            pass
    if original is None and row["message"] and row["channel"] != channel.id:
        try:
            old = await checked_channel(guild,row["channel"],closed=True)
            await old.get_partial_message(row["message"]).edit(view=None,allowed_mentions=QUIET)
        except discord.NotFound:
            pass
    if original is None and hasattr(channel,"history"):
        marker=f"cramer:p:check:{number}"
        async for prior in channel.history(limit=35):
            if (prior.author.id==bot.user.id and any(component.custom_id==marker for component_row in prior.components
                    for component in component_row.children if hasattr(component,"custom_id"))):
                original=prior
                break
    if original:
        message = await original.edit(embed=card, view=view, allowed_mentions=QUIET)
    else:
        message = await channel.send(embed=card, view=view, allowed_mentions=QUIET, nonce=f"cp:{guild.id}:{number}"[-25:])
    await bot.call("promotion_link", guild.id, number, channel.id, message.id, snapshot=row)


async def try_promotion_card(bot, guild, number):
    try:
        async with bot.event_lock(("promotion-card", guild.id, number)):
            await deliver_promotion(bot, guild, number)
    except (discord.HTTPException, OSError, ValueError):
        LOG.warning("Карточка повышения ожидает сверки")


async def observe_rank(bot, before, after):
    if after.bot or after.pending or not await bot.call("guild_enabled", after.guild.id):
        return
    config = await bot.call("people_config", after.guild.id, "promotion")
    if not config["enabled"]:
        return
    if await bot.call("rank_operation",after.guild.id):
        return
    pending = await bot.call("promotion_current", after.guild.id, after.id)
    if pending and pending["state"] == "sync":
        return
    old, current = rank_for(config, roles_of(before)), rank_for(config, roles_of(after))
    if old != current:
        if current and config["family"] in roles_of(after):
            await bot.call("people_baseline", after.guild.id, after.id, current,
                           config["ranks"][str(current)], int(time.time()))
        else:
            await bot.call("people_rank_lost", after.guild.id, after.id)


async def maintenance(bot, guild, now):
    from .publication_discord import reconcile_publications
    from .rc12_discord import reconcile_rank_operations
    await reconcile_rank_operations(bot,guild)
    await bot.call("sanctions_expire", guild.id, now)
    await bot.call("leave_expire", guild.id, now)
    from .leave_discord import notify_leave, sync_leave_roles
    await notify_leave(bot, guild)
    try:
        await sync_leave_roles(bot, guild, now)
    except (discord.HTTPException, OSError):
        LOG.warning("Не удалось сверить роли отпуска на сервере %s", guild.id)
    from .voice_audit import flush_voice_logs
    await flush_voice_logs(bot, guild)
    from .discipline_discord import deliver_discipline_notifications
    await deliver_discipline_notifications(bot, guild)
    for row in await bot.call("promotion_queue", guild.id):
        if row["state"] == "sync":
            try:
                async with bot.event_lock(("personnel", guild.id, row["member"])):
                    await synchronize_promotion(bot, guild, row["id"])
            except (discord.HTTPException, OSError, ValueError):
                LOG.warning("Назначение ранга ожидает Discord")
        if row["changed"] is None or row["state"] == "sync":
            await try_promotion_card(bot, guild, row["id"])
    await reconcile_publications(bot, guild)
    for row in await bot.call("people_audit_pending", guild.id):
        try:
            config = await bot.call("people_config", guild.id, row["area"])
            if config["audit"] != row["channel"]:
                await bot.call("people_audit_delivered", guild.id, row["id"], 0)
                continue
            channel = await checked_channel(guild, row["channel"], closed=True)
            text = f"Действие: {row['action']}\nВремя: <t:{row['stamp']}:F>"
            if row["actor"]:
                text += f"\nОтветственный: <@{row['actor']}>"
            if row["member"]:
                text += f"\nУчастник: <@{row['member']}>"
            if row["detail"]:
                from .discord_logs import log_text
                text += "\n" + log_text(row["detail"])[:650]
            card=embed("ЖУРНАЛ",text)
            card.timestamp=datetime.fromtimestamp(row["stamp"],timezone.utc)
            marker=f"Cramer · запись {row['id']}"
            card.set_footer(text=marker)
            message=None
            async for prior in channel.history(limit=100,after=datetime.fromtimestamp(row["stamp"]-2,timezone.utc)):
                if prior.author.id==bot.user.id and any(item.footer.text==marker for item in prior.embeds):
                    message=prior
                    break
            if message is None:
                message = await channel.send(embed=card,allowed_mentions=QUIET,nonce=f"ca:{row['id']}")
            await bot.call("people_audit_delivered", guild.id, row["id"], message.id)
        except (discord.HTTPException, OSError, ValueError):
            LOG.warning("Запись закрытого журнала ожидает доставки")
