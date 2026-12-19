"""Persistent Discord entry points for finance and recruitment."""
import asyncio
import io
import json
import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import discord
from discord import app_commands
from PIL import Image, UnidentifiedImageError

from .bot import QUIET
from .channels import configured_text_channel
from .control import SafeModal, SafeView, ConfirmView, add_button, card, reply
from .family_features import PHOTO_QUESTION, QUESTIONS, QUESTIONS_PER_STEP

LIMIT = 8 * 1024 * 1024
from .control import wizard_reply

LOG = logging.getLogger(__name__)
STATES = {"pending":"На рассмотрении","processing":"Принятие начато","accepted":"Принят",
          "rejected":"Отказано","interview":"Приглашён на собеседование"}


async def permission(bot, interaction, area, *, reconcile=False):
    guild=interaction.guild
    if guild is None:
        raise ValueError("Действие доступно на сервере Discord.")
    await bot.require_guild(guild.id)
    settings=await bot.call("settings",guild.id)
    options=settings.get(area,{})
    roles={r.id for r in interaction.user.roles}-{guild.id}
    if area=="finance":
        valid=bool(roles.intersection(options.get("roles",[])))
    else:
        valid=bool(roles.intersection(options.get("recruiter_roles",[])+options.get("lead_roles",[])+settings["access"].get("lead",[])))
    if not valid and not (reconcile and interaction.user.id==await bot.system_owner_id()):
        raise ValueError("У вас нет доступа к этой функции.")
    return options


def finance_text(data):
    return (f"**{data['title']}**\nПрибыль: {data['profit']:,} · Процент: {data['percent']}%\n"
            f"Фонд: {data['fund']} · Состав: {data['players']} · Исключено: {len(data['excluded'])}\n"
            f"Получателей: {len(data['recipients'])} · Каждому: {data['each']:,}\n"
            f"Общая выплата: {data['total']:,} · Остаток семье: {data['rest']:,}")


async def send_private_file(interaction,text,filename):
    sender=interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
    await sender(file=discord.File(io.BytesIO(text.encode("utf-8")),filename=filename),ephemeral=True,allowed_mentions=QUIET)


async def confirm_contract(bot, interaction, event, authorize):
    guild, owner = interaction.guild_id, interaction.user.id
    _, players, _ = await bot.call("finance_defaults", guild, event, kind="contract")
    static_ids = {row["member"]: row["suggested_static"] for row in players if row.get("suggested_static")}

    async def export(confirmed):
        if (confirmed.guild_id, confirmed.user.id) != (guild, owner):
            raise ValueError("Откройте собственное меню.")
        await authorize(confirmed)
        data, _ = await bot.call("contract_payout", guild, event, owner, static_ids=static_ids)
        await send_private_file(confirmed, data, f"contract-{event}.txt")

    if not static_ids:
        return await export(interaction)
    rows = [f"<@{member}> · {value}" for member, value in static_ids.items()]
    text = "\n".join(rows[:18])
    if len(rows) > 18:
        text += f"\nИ ещё {len(rows) - 18}. Все значения войдут в TXT."
    from .control import ConfirmView
    await reply(interaction, "Дополнить недостающие Static ID из профилей Discord?\n" + text,
                ConfirmView(owner, export, private_update=True))


class FinanceSearch(SafeModal,title="Поиск мероприятия"):
    query=discord.ui.TextInput(label="Название мероприятия",required=False,max_length=80)

    def __init__(self, bot, action, kind=None):
        super().__init__()
        self.bot, self.action, self.kind = bot, action, kind

    async def on_submit(self, interaction):
        await finance_events_menu(self.bot, interaction, self.action, kind=self.kind, query=self.query.value.strip())


async def finance_events_menu(bot, interaction, action, *, kind=None, query="", page=0, context=None):
    guild, owner = interaction.guild_id, interaction.user.id
    await check_finance(bot, interaction, guild, owner)
    if context is not None and context != (guild, owner):
        raise ValueError("Откройте собственное меню.")
    if action == "correct":
        await bot.require_owner(owner)
    rows, pages = await bot.call("finance_events", guild, query, kind=kind, page=page)
    if page >= pages:
        return await finance_events_menu(bot, interaction, action, kind=kind, query=query, page=pages-1, context=(guild,owner))
    zone = ZoneInfo((await bot.call("settings", guild))["zone"])
    view = SafeView(timeout=180)
    types = discord.ui.Select(placeholder="Тип мероприятия", options=[
        discord.SelectOption(label=label, value=key, default=key == (kind or "all"))
        for key, label in (("all","Все типы"),("regular","Обычные сборы"),("capt","Капты"))])

    async def check(choose):
        await check_finance(bot, choose, guild, owner)
        if (choose.guild_id, choose.user.id) != (guild, owner):
            raise ValueError("Откройте собственное меню.")

    async def filter_type(choose):
        value = types.values[0]
        await finance_events_menu(bot, choose, action, kind=None if value=="all" else value, query=query, context=(guild,owner))

    types.callback = filter_type
    view.add_item(types)
    if rows:
        picker = discord.ui.Select(placeholder="Завершённое мероприятие",options=[
            discord.SelectOption(label=row["title"][:100], value=str(row["id"]),
                description=(f"{'Капт' if row['event_type']=='capt' else 'Сбор'} · "
                    f"{datetime.fromtimestamp(row['completed_at'] or row['starts'],zone):%d.%m %H:%M} · "
                    f"{'состав неизвестен' if not row['frozen'] else str(row['players'])+' чел.'} · "
                    f"{'TXT готов' if row['paid'] else 'без премии'}")[:100])
            for row in rows])

        async def selected(choose):
            await check(choose)
            event = int(picker.values[0])
            if action == "contract":
                return await confirm_contract(bot, choose, event, check)
            _, _, excluded = await bot.call("finance_defaults", guild, event)
            state = {"excluded": excluded}
            if action == "correct":
                state["revision"] = await bot.call("bonus_revision", guild, event)
            await finance_menu(bot, choose, guild, event, owner, action, state)

        picker.callback = selected
        view.add_item(picker)

    def navigate(target):
        async def go(choose):
            await finance_events_menu(bot, choose, action, kind=kind, query=query, page=target, context=(guild,owner))
        return go

    async def search(choose):
        await check(choose)
        await choose.response.send_modal(FinanceSearch(bot, action, kind))

    if page:
        add_button(view,"Назад",navigate(page-1))
    if page+1 < pages:
        add_button(view,"Далее",navigate(page+1))
    add_button(view,"Поиск",search)
    text = f"**Выбор мероприятия** · страница {page+1} из {pages}" if rows else "Завершённые мероприятия не найдены."
    await wizard_reply(interaction,text,view)


async def finance_menu(bot,interaction,guild,event,owner,action,state):
    await check_finance(bot, interaction, guild, owner)
    if interaction.user.id!=owner or interaction.guild_id!=guild:
        raise ValueError("Откройте собственное меню расчёта.")
    if action=="correct":
        await bot.require_owner(owner)
    title, players=await bot.call("finance_lineup",guild,event)
    view=SafeView(timeout=240)
    if "profit" in state:
        try:
            result=await bot.call("bonus_preview",guild,event,state["profit"],state["percent"],state["excluded"])
        except ValueError as error:
            text=str(error)
        else:
            text=finance_text(result)
            # The confirmation belongs to the displayed calculation even if an older selector is still open.
            preview = {key: result[key] for key in ("profit", "percent", "excluded")}
            revision = state.get("revision")
            async def export(confirmed):
                await check_finance(bot, confirmed, guild, owner)
                if (confirmed.guild_id, confirmed.user.id) != (guild, owner):
                    raise ValueError("Это меню принадлежит другому пользователю или серверу.")
                if action=="correct":
                    await bot.require_owner(confirmed.user.id)
                data,_=await bot.call("bonus_export",guild,event,owner,preview["profit"],preview["percent"],
                                     preview["excluded"],correct=action=="correct",expected=revision)
                await send_private_file(confirmed,data["text"],f"bonus-{event}.txt")
            async def confirm(choose):
                await check_finance(bot, choose, guild, owner)
                if (choose.guild_id, choose.user.id) != (guild, owner):
                    raise ValueError("Это меню принадлежит другому пользователю.")
                await wizard_reply(choose,"Подтвердить формирование файла премии?",ConfirmView(owner,export,private_update=True))
            add_button(view,"Подтвердить и сформировать TXT",confirm,discord.ButtonStyle.success)
    else:
        text=f"**{title}** · итоговый состав: {len(players)}\nВведите прибыль и процент."
    async def parameters(choose):
        await check_finance(bot, choose, guild, owner)
        if (choose.guild_id, choose.user.id) != (guild, owner):
            raise ValueError("Это меню принадлежит другому пользователю.")
        await choose.response.send_modal(BonusParameters(bot,guild,event,owner,action,state))
    async def exclusions(choose):
        await check_finance(bot, choose, guild, owner)
        if (choose.guild_id, choose.user.id) != (guild, owner):
            raise ValueError("Это меню принадлежит другому пользователю.")
        await recipients_page(bot,choose,guild,event,owner,action,state,players)
    async def download(choose):
        await check_finance(bot, choose, guild, owner)
        if (choose.guild_id, choose.user.id) != (guild, owner):
            raise ValueError("Откройте собственное меню расчёта.")
        data,_=await bot.call("bonus_export",guild,event,choose.user.id)
        await send_private_file(choose,data["text"],f"bonus-{event}.txt")
    add_button(view,"Изменить параметры",parameters)
    add_button(view,"Изменить получателей",exclusions)
    add_button(view,"Скачать ранее сформированный TXT",download)
    listing="\n".join(f"{'☐' if p['member'] in state['excluded'] else '☑'} {p['nickname']} · {p['static_id'] or 'нет статика'}"
                      for p in players[:15])
    await wizard_reply(interaction,(text+"\n"+listing)[:1800],view)


async def recipients_page(bot, interaction, guild, owner_event, owner, action, state, players, page=0):
    await check_finance(bot, interaction, guild, owner)
    if interaction.user.id != owner or interaction.guild_id != guild:
        raise ValueError("Откройте собственное меню расчёта.")
    pages = (len(players)+24)//25
    if not pages:
        return await wizard_reply(interaction, "Итоговый состав пуст.")
    batch = players[page*25:(page+1)*25]
    view = SafeView(timeout=240)
    picker = discord.ui.Select(placeholder="Участники, получающие премию", min_values=0, max_values=len(batch),
        options=[discord.SelectOption(label=f"{row['nickname']} | {row['static_id'] or 'нет статика'}"[:100],
                 description=row.get("rank"), value=str(row["member"]),
                 default=row["member"] not in state["excluded"]) for row in batch])

    async def select(choose):
        await check_finance(bot, choose, guild, owner)
        if choose.user.id != owner or choose.guild_id != guild:
            raise ValueError("Откройте собственное меню расчёта.")
        selected = set(map(int,picker.values))
        identifiers = {row["member"] for row in batch}
        state["excluded"] = sorted(set(state["excluded"]) - identifiers | (identifiers - selected))
        await recipients_page(bot, choose, guild, owner_event, owner, action, state, players, page)

    picker.callback = select
    view.add_item(picker)
    def navigate(target):
        async def choose(selection):
            await recipients_page(bot, selection, guild, owner_event, owner, action, state, players, target)
        return choose
    if page:
        add_button(view, "‹ Назад", navigate(page-1))
    if page + 1 < pages:
        add_button(view, "Вперёд ›", navigate(page+1))

    async def finish(choose):
        await finance_menu(bot, choose, guild, owner_event, owner, action, state)

    async def manually(choose):
        await check_finance(bot, choose, guild, owner)
        if choose.user.id != owner or choose.guild_id != guild:
            raise ValueError("Откройте собственное меню расчёта.")
        await choose.response.send_modal(BonusExclusions(bot,guild,owner_event,owner,action,state,players))

    add_button(view, "Исключить по ID", manually)
    add_button(view, "Продолжить", finish, discord.ButtonStyle.success)
    await wizard_reply(interaction, f"Получатели премии · {page+1}/{pages} · выбрано {len(players)-len(state['excluded'])}",view)


class BonusParameters(SafeModal,title="Расчёт премии"):
    profit=discord.ui.TextInput(label="Общая прибыль",max_length=16)
    percent=discord.ui.TextInput(label="Процент участникам (0–100)",max_length=10)

    def __init__(self,bot,guild,event,owner,action,state):
        super().__init__()
        self.context=(bot,guild,event,owner,action,state)

    async def on_submit(self,interaction):
        bot,guild,event,owner,action,state=self.context
        await finance_menu(bot,interaction,guild,event,owner,action,state|{"profit":self.profit.value.strip(),
                           "percent":self.percent.value.strip().replace(",",".")})


class BonusExclusions(SafeModal,title="Получатели премии"):
    excluded=discord.ui.TextInput(label="Исключённые Static ID или Discord ID",required=False,
                                  style=discord.TextStyle.paragraph,max_length=3900)

    def __init__(self,bot,guild,event,owner,action,state,players):
        super().__init__()
        self.context=(bot,guild,event,owner,action,state)
        self.players=players
        self.excluded.default=", ".join(p["static_id"] or str(p["member"]) for p in players if p["member"] in state["excluded"])[:3900]

    async def on_submit(self,interaction):
        bot,guild,event,owner,action,state=self.context
        lookup={str(p["member"]):p["member"] for p in self.players}
        lookup.update({p["static_id"]:p["member"] for p in self.players if p["static_id"]})
        values=self.excluded.value.replace(","," ").split()
        if any(value not in lookup for value in values):
            raise ValueError("Указан ID вне итогового состава.")
        await finance_menu(bot,interaction,guild,event,owner,action,state|{"excluded":[lookup[v] for v in values]})


class ServicePanel(SafeView):
    def __init__(self,bot,kind):
        super().__init__(timeout=None)
        if kind != "recruitment":
            raise ValueError("Финансовые операции доступны через /финансы.")
        async def apply(interaction):
            await validate_panel(bot,interaction,"recruitment")
            return await start_application(bot,interaction)

        async def status(interaction):
            await validate_panel(bot,interaction,"recruitment")
            await application_status(bot,interaction)

        add_button(self,"Подать заявку",apply,discord.ButtonStyle.danger,custom_id="cramer:recruitment:apply")
        add_button(self,"Моя заявка",status,custom_id="cramer:recruitment:status")


def require_candidate(guild,member,settings):
    family=set(settings.get("family_roles",()))-{guild}
    if (getattr(member,"bot",False) or getattr(member,"pending",False)
            or family.intersection(role.id for role in getattr(member,"roles",()))):
        raise ValueError("Анкета доступна участникам сервера без семейной роли.")


async def start_application(bot,interaction):
    await bot.require_guild(interaction.guild_id)
    guild,member=interaction.guild_id,interaction.user
    status=await bot.call("recruitment_status",guild,member.id)
    if status and status["status"] in ("pending","interview","processing"):
        return await application_status(bot,interaction)
    settings=await bot.call("settings",guild)
    require_candidate(guild,member,settings)
    questions,answers,version=await bot.call("recruitment_draft",guild,member.id,
                            settings.get("recruitment",{}).get("questions",QUESTIONS),versioned=True)
    if all(q["id"] in answers for q in questions):
        return await application_preview(bot,interaction,version)
    await interaction.response.send_modal(ApplicationStep(bot,questions,answers,version))


async def validate_panel(bot,interaction,kind):
    await bot.require_guild(interaction.guild_id)
    panel=await bot.call("service_panel",interaction.guild_id,kind)
    message=getattr(interaction,"message",None)
    if not panel or message is None or panel["message"]!=message.id or panel["channel"]!=getattr(interaction,"channel_id",getattr(getattr(interaction,"channel",None),"id",None)):
        raise ValueError("Откройте действующую карточку сервера.")


def service_embed(kind, config):
    if kind != "recruitment":
        raise ValueError("Финансовые операции доступны через /финансы.")
    title = "Набор в семью"
    description = config.get("description") or (
        "Хочешь стать частью семьи? Подай заявку.")
    embed=discord.Embed(title=title,description=description,colour=0xd93446)
    embed.add_field(name="Порядок вступления",value="1. Заполни анкету\n2. Прикрепи фото персонажа\n3. Дождись решения рекрутера",inline=False)
    return embed


async def refresh_recruitment_panel(bot,guild):
    """Upgrade only the existing bot-authored panel, without sending a message."""
    saved=await bot.call("service_panel",guild.id,"recruitment")
    if not saved or not bot.user:
        return
    channel=await configured_text_channel(bot,guild,saved["channel"],"recruitment")
    async with bot.event_lock(("service",guild.id,"recruitment")):
        current=await bot.call("service_panel",guild.id,"recruitment")
        if current!=saved:
            return
        message=await channel.fetch_message(saved["message"])
        if message.id!=saved["message"] or message.author.id!=bot.user.id or not any(
                embed.title in ("CRAMER | RECRUITMENT","CRAMER | НАБОР В СЕМЬЮ","Набор в семью") for embed in message.embeds):
            return
        buttons={getattr(component,"custom_id",None) for row in message.components for component in row.children}
        if "cramer:recruitment:apply" not in buttons or any(embed.title=="Набор в семью" for embed in message.embeds):
            return
        config=(await bot.call("settings",guild.id)).get("recruitment",{})
        await message.edit(embed=service_embed("recruitment",config),
                           view=ServicePanel(bot,"recruitment"),allowed_mentions=QUIET)


async def install_panel(bot,guild,kind,*,options=None):
    if kind not in ("recruitment","finance","statistics"):
        raise ValueError("Неизвестная панель.")
    await bot.require_guild(guild.id)
    config = options if options is not None else (await bot.call("settings",guild.id)).get(kind,{})
    identifier=config.get("public" if kind=="recruitment" else "channel")
    channel=await configured_text_channel(bot,guild,identifier,kind)
    if kind=="recruitment":
        await review_channel(bot,guild,config)
        embed,view=service_embed(kind,config),ServicePanel(bot,kind)
    elif kind=="finance":
        from .finance_rc4 import finance_view
        private_channel(channel,guild,set(config.get("roles",[])),"выплат")
        embed,view=card("ФИНАНСЫ",""),finance_view(bot,persistent=True)
    else:
        from .statistics_rc4 import statistics_embed, statistics_view
        embed,view=await statistics_embed(bot,guild.id),statistics_view(bot)
    marker=f"cramer:{kind}:panel"
    async with bot.event_lock(("service",guild.id,kind)):
        await upsert_message(bot,channel,embed,view,marker,
                             await bot.call("service_panel",guild.id,kind),
                             lambda msg: bot.call("service_panel",guild.id,kind,channel.id,msg))


async def upsert_message(bot, channel, embed, view, marker, existing, save, *, file=None):
    try:
        if existing and existing.get("channel")==channel.id and existing.get("message"):
            try:
                await channel.get_partial_message(existing["message"]).edit(embed=embed,view=view,allowed_mentions=QUIET)
                await save(existing["message"])
                return
            except discord.NotFound:
                pass
        async for candidate in channel.history(limit=100):
            components = (child for row in getattr(candidate, "components", ()) for child in row.children)
            panel_button = {"cramer:recruitment:panel":"cramer:recruitment:apply","cramer:finance:panel":"cramer:finance:events",
                            "cramer:statistics:panel":"cramer:statistics:own",
                            "cramer:family_hub:panel":"cramer:hub:stats"}.get(marker)
            same_panel = panel_button and any(getattr(child, "custom_id", "") == panel_button for child in components)
            same_review = marker.startswith("cramer:application:") and any(
                (e.title == embed.title and e.description == embed.description)
                or e.title == f"CRAMER | Заявка №{marker.split(':')[-1]}" for e in candidate.embeds)
            if candidate.author.id==bot.user.id and (same_panel or same_review or any(e.footer.text==marker for e in candidate.embeds)):
                await candidate.edit(embed=embed,view=view,allowed_mentions=QUIET)
                await save(candidate.id)
                break
        else:
            kwargs={"file":file} if file else {}
            from hashlib import blake2b
            nonce=blake2b(f"{channel.id}:{marker}".encode(),digest_size=11).hexdigest()
            msg=await channel.send(embed=embed,view=view,allowed_mentions=QUIET,nonce=nonce,**kwargs)
            await save(msg.id)
        if existing and existing.get("message") and existing.get("channel")!=channel.id:
            old = channel.guild.get_channel(existing["channel"])
            if old:
                try:
                    await old.get_partial_message(existing["message"]).edit(view=None, allowed_mentions=QUIET)
                except discord.HTTPException:
                    LOG.warning("Не удалось отключить предыдущую карточку %s", marker)
    finally:
        if file:
            file.close()


class ApplicationPhoto(SafeModal, title="Фотография игрового персонажа"):
    image = discord.ui.Label(
        text="Изображение персонажа",
        description="PNG, JPG, JPEG или WEBP. Максимум 8 МиБ.",
        component=discord.ui.FileUpload(required=True, min_values=1, max_values=1),
    )

    def __init__(self, bot, guild, owner, version):
        super().__init__()
        self.bot, self.guild, self.owner = bot, guild, owner
        self.version = version

    async def on_submit(self, interaction):
        if (interaction.guild_id, interaction.user.id) != (self.guild, self.owner):
            raise ValueError("Откройте собственную анкету.")
        files = self.image.component.values
        if len(files) != 1:
            raise ValueError("Прикрепите одно изображение персонажа.")
        await submit_application_photo(self.bot, interaction, files[0], expected=self.version)


async def submit_application_photo(bot, interaction, photo, *, expected=None):
    await interaction.response.defer(ephemeral=True,thinking=not getattr(
        getattr(getattr(interaction,"message",None),"flags",None),"ephemeral",False))
    guild=interaction.guild
    await bot.require_guild(guild.id)
    config=(await bot.call("settings",guild.id)).get("recruitment",{})
    await review_channel(bot,guild,config)
    if photo.size>min(LIMIT,guild.filesize_limit):
        raise ValueError("Фотография слишком велика.")
    if expected is None:
        draft = await bot.call("recruitment_draft", guild.id, interaction.user.id, versioned=True)
        if not draft:
            raise ValueError("Сначала заполните анкету.")
        expected = draft[2]
    data=await photo.read()
    filename=await asyncio.to_thread(photo_format,data,photo.filename)
    draft=await bot.call("recruitment_draft",guild.id,interaction.user.id,versioned=True)
    if not draft:
        raise ValueError("Сначала заполните анкету.")
    questions,answers,version=draft
    if version!=expected or any(q["id"] not in answers for q in questions):
        raise ValueError("Сначала заполните анкету и откройте актуальный предпросмотр.")
    version=await bot.call("recruitment_photo",guild.id,interaction.user.id,expected=expected,photo=data,filename=filename)
    await application_preview(bot,interaction,version)


def application_caption(row):
    decision=row.get("decision") or row["status"]
    if decision=="interview":
        if row.get("interview_finished"):
            return "Собеседование завершено · ожидает решения",0x5865f2
        text={"waiting":"Ожидает в голосовом канале","left":"Покинул канал ожидания"}.get(
            row.get("voice"),"Приглашён на собеседование")
        return text,0x5865f2
    return {"pending":("⏳ На рассмотрении",0xe3a143),"processing":("⏳ На рассмотрении",0xe3a143),
            "accepted":("✅ Заявка принята",0x248046),"rejected":("❌ Заявка отклонена",0xda394b),
            "cancelled":("Заявка отменена",0x80848e),"expired":("Заявка закрыта",0x80848e)}[decision]


def application_name(row):
    return f"{discord.utils.escape_markdown(row['nick'])} | {row['static']}"


def answer_fields(questions,answers):
    return [(q["label"],answers.get(q["id"]) or "—",i) for i,q in enumerate(questions)
            if q["id"] not in ("nick","static")]


def answer_pages(fields,limit=3700):
    pages=[[]]
    for field in fields:
        if pages[-1] and sum(len(name)+len(value)+8 for name,value,_ in pages[-1])+len(field[0])+len(field[1])+8>limit:
            pages.append([])
        pages[-1].append(field)
    return pages


async def application_status(bot,interaction):
    await bot.require_guild(interaction.guild_id)
    guild,member=interaction.guild_id,interaction.user.id
    latest=await bot.call("recruitment_status",guild,member)
    view=SafeView(timeout=900)
    async def check(current):
        if (current.guild_id,current.user.id)!=(guild,member):
            raise ValueError("Откройте собственную анкету.")
        await bot.require_guild(guild)
    embed=card("Моя заявка","Нет активной заявки")
    if latest:
        caption,color=application_caption(latest)
        embed.description=f"**{application_name(latest)}**\n{caption}\nПодана <t:{latest['created']}:f>"
        embed.color=discord.Color(color)
        if latest.get("reason"):
            embed.add_field(name="Причина",value=latest["reason"],inline=False)
        if latest["status"]=="interview":
            config=(await bot.call("settings",guild)).get("recruitment",{})
            waiting=config.get("waiting_voice") or config.get("voice")
            if latest["interviewer"]:
                embed.add_field(name="Рекрутер",value=f"<@{latest['interviewer']}>")
            if waiting:
                embed.add_field(name="Канал ожидания",value=f"<#{waiting}>")
        if latest["status"]=="accepted" and latest["actor"]:
            embed.add_field(name="Принял",value=f"<@{latest['actor']}>")
        if latest["status"] in ("pending","interview"):
            async def confirm_cancel(current):
                await check(current)
                async def cancel(confirmed):
                    await check(confirmed)
                    await bot.call("recruitment_action",guild,latest["id"],member,"cancelled","Кандидат отменил подачу")
                    from .discord_response import committed
                    committed(confirmed)
                    await application_status(bot,confirmed)
                await wizard_reply(current,None,ConfirmView(member,cancel,private_update=True),
                                   embed=card("Отмена заявки","Отменить отправленную заявку?"))
            add_button(view,"Отменить заявку",confirm_cancel)
    if not latest or latest["status"] in ("accepted","rejected"):
        async def restart(current):
            await check(current)
            await start_application(bot,current)
        add_button(view,"Подать заявку",restart,discord.ButtonStyle.primary)
    await wizard_reply(interaction,None,view,embed=embed)


async def application_preview(bot,interaction,version,page=0):
    guild,owner=interaction.guild_id,interaction.user.id

    async def checked(current):
        if (current.guild_id,current.user.id)!=(guild,owner):
            raise ValueError("Откройте собственную анкету.")
        await bot.require_guild(guild)
        fresh=await bot.call("recruitment_draft",guild,owner,versioned=True)
        if not fresh or fresh[2]!=version:
            raise ValueError("Черновик изменился. Откройте его через «Подать заявку».")
        return fresh

    questions,answers,_=await checked(interaction)
    photo=await bot.call("recruitment_photo",guild,owner,expected=version)
    name=f"{discord.utils.escape_markdown(answers.get('nick',''))} | {answers.get('static','')}"
    embed=card("Твоя заявка",f"**{'Готова к отправке' if photo else 'Ожидается фотография'}**\n{name}")
    pages=answer_pages(answer_fields(questions,answers))
    total=len(pages)
    page=max(0,min(page,total-1))
    if total>1:
        embed.set_footer(text=f"Страница {page+1}/{total}")
    for name,value,_ in pages[page]:
        embed.add_field(name=name,value=value,inline=False)
    complete=all(q["id"] in answers and (answers[q["id"]] or not q["required"]) for q in questions)
    if photo:
        embed.set_thumbnail(url=f"attachment://{photo[1]}")
    else:
        embed.add_field(name="Последний шаг",value="Прикрепи фото персонажа.",inline=False)
    view=SafeView(timeout=1800)

    async def edit(current):
        await checked(current)
        await current.response.send_modal(ApplicationStep(bot,questions,answers,version,start=pages[page][0][2] if pages[page] else 0))

    async def upload(current):
        await checked(current)
        await current.response.send_modal(ApplicationPhoto(bot,guild,owner,version))

    async def send(current):
        if (current.guild_id,current.user.id)!=(guild,owner):
            raise ValueError("Откройте собственную анкету.")
        await bot.require_guild(guild)
        latest=await bot.call("recruitment_status",guild,owner)
        if latest and latest["status"] in ("pending","interview","processing"):
            return await application_status(bot,current)
        await checked(current)
        if not current.response.is_done():
            await current.response.defer(ephemeral=True,thinking=not getattr(getattr(getattr(current,"message",None),"flags",None),"ephemeral",False))
        settings=await bot.call("settings",guild)
        lookup=getattr(current.guild,"get_member",None)
        candidate=(lookup(owner) if lookup else None) or current.user
        require_candidate(guild,candidate,settings)
        await review_channel(bot,current.guild,settings.get("recruitment",{}))
        try:
            number=await bot.call("recruitment_submit",guild,owner,expected=version)
        except ValueError:
            latest=await bot.call("recruitment_status",guild,owner)
            if latest and latest["status"] in ("pending","interview","processing"):
                return await application_status(bot,current)
            raise
        await deliver_application(bot,current,number)

    def turn(target):
        async def change(current):
            await checked(current)
            await application_preview(bot,current,version,target)
        return change

    async def close(current):
        await checked(current)
        async def discard(confirmed):
            await checked(confirmed)
            await bot.call("cancel_recruitment_draft",guild,owner,version)
            from .discord_response import committed
            committed(confirmed)
            await wizard_reply(confirmed,None,embed=card("Анкета","Черновик отменён. Новую анкету можно открыть через «Подать заявку»."))
        await wizard_reply(current,None,ConfirmView(owner,discard,private_update=True),
                           embed=card("Отменить черновик?","Ответы и фото текущего черновика будут удалены."))

    if complete and photo:
        add_button(view,"Отправить заявку",send,discord.ButtonStyle.success)
    if photo:
        add_button(view,"Изменить анкету",edit)
        add_button(view,"Заменить фото",upload)
    else:
        add_button(view,"Прикрепить фото",upload,discord.ButtonStyle.primary)
        add_button(view,"Изменить",edit)
    add_button(view,"Отмена",close,discord.ButtonStyle.danger)
    if page:
        add_button(view,"‹ Назад",turn(page-1),row=1)
    if page+1<total:
        add_button(view,"Далее ›",turn(page+1),row=1)
    await wizard_reply(interaction,None,view,embed=embed,file=discord.File(io.BytesIO(photo[0]),filename=photo[1]) if photo else None)


async def deliver_application(bot,interaction,number):
    from .discord_response import committed
    committed(interaction)
    guild=interaction.guild
    caption="Заявка успешно отправлена"
    text="**На рассмотрении**\nОтслеживай статус через кнопку «Моя заявка»."
    try:
        async with bot.event_lock(("application",guild.id,number)):
            await publish_review(bot,guild,number)
    except (discord.HTTPException,OSError,ValueError):
        LOG.warning("Доставка сохранённой заявки ожидает повтора",exc_info=True)
        caption="Заявка сохранена"
        text="Обновление карточки ожидается. Повторно отправлять заявку не нужно."
    await wizard_reply(interaction,None,embed=card(caption,text))


class ApplicationStep(SafeModal,title="Анкета на вступление"):
    def __init__(self,bot,questions,answers,version,*,start=None):
        super().__init__()
        self.bot,self.questions,self.answers=bot,questions,answers
        self.version = version
        missing=[i for i,q in enumerate(questions) if q["id"] not in answers]
        self.step=(missing or list(range(len(questions))))[:QUESTIONS_PER_STEP] if start is None else list(range(start,min(start+4,len(questions))))
        for i in self.step:
            q=questions[i]
            self.add_item(discord.ui.TextInput(label=q["label"],placeholder=q.get("hint") or None,required=q["required"],
                 max_length=1000 if q["type"]=="long" else 100,
                 style=discord.TextStyle.paragraph if q["type"]=="long" else discord.TextStyle.short,
                 default=answers.get(q["id"]) or None))

    async def on_submit(self,interaction):
        await self.bot.require_guild(interaction.guild_id)
        data = {}
        for index,item in zip(self.step,self.children):
            q=self.questions[index]
            value=item.value.strip()
            if q["required"] and not value:
                raise ValueError(f"Заполните «{q['label']}».")
            if q["type"]=="number" and value and (not value.isascii() or not value.isdecimal()):
                raise ValueError(f"«{q['label']}» должно содержать цифры.")
            if q["id"]=="nick" and ("|" in value or len(value)>28):
                raise ValueError("Ник должен быть без разделителя | и не длиннее 28 символов.")
            data[q["id"]]=value
        _, saved, version = await self.bot.call("recruitment_draft", interaction.guild_id, interaction.user.id,
                                               answers=data, expected=self.version, versioned=True)
        if all(q["id"] in saved for q in self.questions):
            return await application_preview(self.bot,interaction,version)
        owner=interaction.user.id
        view=SafeView(timeout=1800)
        async def next_step(choose):
            if choose.user.id!=owner or choose.guild_id!=interaction.guild_id:
                raise ValueError("Откройте собственную анкету.")
            draft=await self.bot.call("recruitment_draft",choose.guild_id,owner,versioned=True)
            if not draft or draft[2] != version:
                raise ValueError("Черновик уже изменился. Откройте анкету заново.")
            await choose.response.send_modal(ApplicationStep(self.bot,*draft))
        add_button(view,"Продолжить анкету",next_step,discord.ButtonStyle.primary)
        await wizard_reply(interaction,"Ответы сохранены.",view)


def photo_format(data,filename):
    suffix=filename.rsplit(".",1)[-1].lower()
    if len(data)>LIMIT or suffix not in ("jpg","jpeg","png","webp"):
        raise ValueError("Допустимы PNG, JPG, JPEG, WEBP до 8 МиБ.")
    expected = "jpeg" if suffix == "jpg" else suffix
    try:
        with Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as image:
            if image.width * image.height > 20_000_000 or image.format.lower() != expected:
                raise ValueError("Формат или размер фотографии не поддерживается.")
            image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError):
        raise ValueError("Файл не является допустимым изображением персонажа.") from None
    return "character."+expected



def private_channel(channel, guild, roles, purpose):
    if channel.permissions_for(guild.default_role).view_channel:
        raise ValueError(f"Канал {purpose} должен быть закрыт для @everyone.")
    for target, overwrite in channel.overwrites.items():
        if not overwrite.view_channel or target == guild.me:
            continue
        if isinstance(target, discord.Role) and target.id in roles:
            continue
        if isinstance(target, discord.Member) and (target.id == guild.owner_id or any(role.id in roles for role in target.roles)):
            continue
        raise ValueError(f"Канал {purpose} доступен по лишней привязке: {target}.")


async def review_channel(bot,guild,config):
    channel=await configured_text_channel(bot,guild,config.get("review"),"recruitment_review")
    settings = await bot.call("settings", guild.id)
    roles = set(config.get("recruiter_roles", []) + config.get("lead_roles", []) + settings["access"].get("lead", []))
    private_channel(channel, guild, roles, "рассмотрения заявок")
    if not channel.permissions_for(guild.me).attach_files:
        raise ValueError(f"#{channel.name}: боту необходимо право прикреплять файлы.")
    return channel


def review_embed(row, waiting=None):
    caption,color=application_caption(row)
    embed=discord.Embed(title=application_name(row),description=f"**{caption}**",
        colour=color,timestamp=datetime.fromtimestamp(row.get("invited_at") or row.get("interview_at") or row["created"],timezone.utc))
    embed.add_field(name="Кандидат",value=f"<@{row['member']}>")
    if row["status"]=="interview":
        if inviter:=row.get("invited_by") or row.get("interviewer"):
            embed.add_field(name="Пригласил",value=f"<@{inviter}>")
        if waiting:
            embed.add_field(name="Канал ожидания",value=f"<#{waiting}>")
    if row["status"] in ("pending","interview","processing"):
        for name,value,_ in answer_pages(answer_fields(json.loads(row["questions"]),json.loads(row["answers"])))[0]:
            embed.add_field(name=name,value=value,inline=False)
        embed.set_thumbnail(url="attachment://"+row["filename"])
    elif row["reason"]:
        embed.add_field(name="Причина",value=row["reason"],inline=False)
    return embed


async def publish_review(bot,guild,number):
    row=await bot.call("recruitment_row",guild.id,number)
    if not row:
        raise ValueError("Заявка недоступна.")
    config=(await bot.call("settings",guild.id)).get("recruitment",{})
    active=row["status"] in ("pending","interview","processing") and not row.get("archived")
    if not active and row["channel"] and row["message"]:
        from .reset_discord import deactivate_message
        await deactivate_message(bot,guild,row["channel"],row["message"])
        channel=guild.get_channel_or_thread(row["channel"]) or await guild.fetch_channel(row["channel"])
        if channel.guild.id!=guild.id:
            raise ValueError("Исходный канал заявки недоступен.")
        try:
            message=await channel.fetch_message(row["message"])
        except discord.NotFound:
            await bot.call("recruitment_message",guild.id,number,row["channel"],row["message"])
            return
        if message.author.id==bot.user.id:
            await message.edit(embed=review_embed(row),view=None,attachments=[],allowed_mentions=QUIET)
        await bot.call("recruitment_message",guild.id,number,row["channel"],row["message"])
        return
    channel=await review_channel(bot,guild,config)
    pages=answer_pages(answer_fields(json.loads(row["questions"]),json.loads(row["answers"])))
    view=ReviewPanel(bot,row["status"],extra=len(pages)>1) if active else None
    waiting=config.get("waiting_voice") or config.get("voice")
    attachment=discord.File(io.BytesIO(row["photo"]),filename=row["filename"]) if active else None
    await upsert_message(bot,channel,review_embed(row,waiting),view,f"cramer:application:{number}",row,
                         lambda msg:bot.call("recruitment_message",guild.id,number,channel.id,msg),file=attachment)


async def locate_application(bot,interaction):
    config=await permission(bot,interaction,"recruitment",reconcile=True)
    message=interaction.message
    if not message:
        raise ValueError("Откройте карточку заявки.")
    row = await bot.call("recruitment_by_message", interaction.guild_id, interaction.channel_id, message.id)
    if not row or row["message"]!=message.id or row["channel"]!=interaction.channel_id:
        raise ValueError("Карточка заявки устарела.")
    return config,row


async def decide(bot,interaction,action,reason=""):
    from .discord_response import acknowledge, committed
    await acknowledge(interaction)
    _,row=await locate_application(bot,interaction)
    guild,number,actor=interaction.guild,row["id"],interaction.user.id
    async def authorize():
        config, current = await locate_application(bot, interaction)
        if current["id"] != number:
            raise ValueError("Карточка заявки устарела.")
        return config

    status=await process_application(bot,guild,number,actor,action,reason,authorize=authorize,
                                     on_commit=lambda:committed(interaction))
    title={"interview":"Кандидат приглашён на собеседование","accepted":"Кандидат принят",
           "rejected":"Заявка отклонена"}.get(action,"Решение сохранено")
    await wizard_reply(interaction,None,embed=card(title,f"**{application_name(row)}**\n{status}"))


async def process_application(bot, guild, number, actor, action, reason="", *, authorize, on_commit=lambda:None):
    async with bot.event_lock(("application", guild.id, number)):
        config = await authorize()
        row = await bot.call("recruitment_row", guild.id, number)
        if not row or action not in ("accepted", "rejected", "interview", "pending", "finish_interview", "archive", "delete"):
            raise ValueError("Заявка или действие недоступны.")
        if action in ("finish_interview", "archive", "delete"):
            await bot.call("recruitment_lifecycle", guild.id, number, actor, action)
            on_commit()
            if action == "delete":
                return "Заявка удалена из списка. История решений сохранена."
        if action == "pending":
            await bot.call("recruitment_action", guild.id, number, actor, action)
        if action=="accepted":
            if row["status"] not in ("pending","interview","processing"):
                raise ValueError("Заявка уже рассмотрена.")
            member=await guild.fetch_member(row["member"])
            me=guild.me
            if me is None:
                raise ValueError("Discord ещё загружает сведения о правах бота.")
            wanted=config.get("grant_roles",[])
            roles=[guild.get_role(identifier) for identifier in wanted]
            if not roles or any(not role or role.is_default() or role.managed or role>=me.top_role for role in roles):
                raise ValueError("Проверьте настроенные роли выдачи и их положение ниже роли бота.")
            existing = {role.id for role in member.roles}
            missing = [role for role in roles if role.id not in existing]
            if missing and not me.guild_permissions.manage_roles:
                raise ValueError("Боту требуется право «Управлять ролями».")
            from .discord_profiles import parse_nickname
            entered_nick, entered_id, _ = parse_nickname(row["nick"])
            nickname = f"{entered_nick if entered_id else row['nick']} | {row['static']}"
            recovering = row["status"] == "processing" and row["actor"] != actor
            if recovering:
                await bot.require_owner(actor)
            await bot.call("recruitment_action", guild.id, number, actor, "claim", recover=recovering)
            try:
                if missing:
                    await member.add_roles(*missing, reason="Решение по заявке на вступление")
            except discord.HTTPException as error:
                raise ValueError(f"Discord не подтвердил выдачу всех ролей (HTTP {error.status}). "
                                 "При повторе будут выданы только недостающие роли.") from error
            nickname_warning = ""
            if member.nick != nickname:
                if member.id == guild.owner_id:
                    nickname_warning = "Ник владельца Discord-сервера оставлен прежним."
                elif member.top_role >= me.top_role or not me.guild_permissions.manage_nicknames or len(nickname)>32:
                    nickname_warning = "Ник не изменён. Проверьте длину, права и иерархию."
                else:
                    try:
                        await member.edit(nick=nickname, reason="Решение по заявке на вступление")
                    except discord.HTTPException as error:
                        nickname_warning = f"Discord не подтвердил смену ника (HTTP {error.status})."
            await bot.call("recruitment_action", guild.id, number, actor, "accepted",roles=[role.id for role in missing])
            on_commit()
            if nickname_warning:
                await bot.call("audit", guild.id, None, actor, f"Заявка №{number} · роли выданы. {nickname_warning}")
            try:
                refreshed = await guild.fetch_member(member.id)
                await bot.update_member_profiles(guild, members=[refreshed])
            except (discord.HTTPException, OSError):
                LOG.warning("Заявка %s сохранена, профиль обновится при синхронизации", number)
        else:
            if action == "interview" and row["status"] != "pending":
                raise ValueError("Приглашение недоступно для текущего состояния заявки.")
        text = {"accepted": "Ваша заявка принята.", "rejected": f"Заявка отклонена. Причина: {reason}"}.get(action)
        status = "Статус заявки сохранён."
        if action == "accepted" and nickname_warning:
            status += " Роли назначены. " + nickname_warning
        if action == "interview":
            if row.get("interview_finished"):
                raise ValueError("Собеседование по этой заявке уже завершено.")
            from .interviews import invitation
            candidate = guild.get_member(row["member"]) or await guild.fetch_member(row["member"])
            text, status = await invitation(bot, guild, candidate, config)
            if row["status"] == "pending":
                await bot.call("recruitment_action", guild.id, number, actor, action, reason)
                on_commit()
        elif action == "rejected":
            await bot.call("recruitment_action", guild.id, number, actor, action, reason)
            on_commit()
        if text:
            try:
                target = guild.get_member(row["member"]) or await bot.fetch_user(row["member"])
                await target.send(text, allowed_mentions=QUIET)
            except (discord.HTTPException, OSError):
                await bot.call("audit", guild.id, None, actor, f"Рекрутинг · заявка №{number} · личное сообщение недоступно")
                status += " Личное сообщение недоступно."
        try:
            await publish_review(bot,guild,number)
        except (discord.HTTPException, OSError, ValueError):
            LOG.warning("Статус заявки %s сохранён, обновление карточки ожидает повтора", number)
            return status + " Обновление карточки ожидается."
    return status


class RejectApplication(SafeModal,title="Отклонение заявки"):
    reason=discord.ui.TextInput(label="Причина отказа",style=discord.TextStyle.paragraph,max_length=1000)

    def __init__(self,bot):
        super().__init__()
        self.bot=bot

    async def on_submit(self,interaction):
        await decide(self.bot,interaction,"rejected",self.reason.value.strip())


class ReviewPanel(SafeView):
    def __init__(self, bot, state="pending", *, extra=True):
        super().__init__(timeout=None)
        async def accept(interaction):
            await decide(bot,interaction,"accepted")
        async def reject(interaction):
            await locate_application(bot,interaction)
            await interaction.response.send_modal(RejectApplication(bot))
        async def interview(interaction):
            await decide(bot,interaction,"interview")
        add_button(self,"Принять",accept,discord.ButtonStyle.success,custom_id="cramer:apply:accept")
        if state == "pending":
            add_button(self,"Собеседование",interview,custom_id="cramer:apply:interview")
        if state != "processing":
            add_button(self,"Отказать",reject,discord.ButtonStyle.danger,custom_id="cramer:apply:reject")
        if extra:
            async def answers(interaction):
                _,row=await locate_application(bot,interaction)
                pages=answer_pages(answer_fields(json.loads(row["questions"]),json.loads(row["answers"])))
                owner=interaction.user.id
                async def show(current,index):
                    if current.user.id!=owner or current.guild_id!=row["guild"]:
                        raise ValueError("Откройте собственную карточку.")
                    await permission(bot,current,"recruitment")
                    if not await bot.call("recruitment_row",row["guild"],row["id"]):
                        raise ValueError("Заявка недоступна.")
                    view=SafeView(timeout=900)
                    embed=card(application_name(row),"Ответы анкеты")
                    for title,value,_ in pages[index]:
                        embed.add_field(name=title,value=value,inline=False)
                    if index:
                        add_button(view,"‹",lambda target:show(target,index-1))
                    if index+1<len(pages):
                        add_button(view,"›",lambda target:show(target,index+1))
                    await wizard_reply(current,None,view,embed=embed)
                await show(interaction,0)
            add_button(self,"Все ответы",answers,custom_id="cramer:apply:answers")


async def check_finance(bot, interaction, guild, actor):
    from .capt_discord import finance_authorize
    return await finance_authorize(bot, interaction, guild, actor)


async def old_finance_panel(bot, guild):
    saved = await bot.call("service_panel", guild.id, "finance")
    if not saved or not saved.get("channel") or not saved.get("message"):
        raise ValueError("Сохранённого ID старой панели нет. Проверьте сообщение вручную в Discord.")
    try:
        channel = await configured_text_channel(bot, guild, saved["channel"], "finance")
        remote = await channel.fetch_message(saved["message"])
    except discord.HTTPException:
        raise ValueError("Не удалось проверить старую панель. Проверьте её вручную в Discord.") from None
    if not (bot.user and remote.author.id == bot.user.id and remote.id == saved["message"]
            and remote.channel.id == saved["channel"] and remote.guild and remote.guild.id == guild.id
            and len(remote.embeds) == 1 and remote.embeds[0].title == "CRAMER | FINANCE"
            and (remote.embeds[0].footer.text == "cramer:finance:panel" or
                 any(getattr(child,"custom_id",None) == "cramer:finance:find"
                     for row in remote.components for child in row.children))):
        raise ValueError("Сообщение не совпало с сохранённой панелью. Проверьте его вручную в Discord.")
    return remote


async def finance_history(bot, interaction, guild, actor, page=0):
    from .capt_discord import FINANCE_STATES, capt_finance_panel
    from .payout_discord import Calculator
    await check_finance(bot, interaction, guild, actor)
    rows = await bot.call("finance_history", guild, page)
    view = SafeView(timeout=180)
    labels = {"event":"МП","bonus":"Премия за сбор", "contract":"Контракт", "capt":"Капты", "calculator":"Калькулятор"}
    if rows:
        zone=ZoneInfo((await bot.call("settings",guild))["zone"])
        def description(row):
            amount=f"{row['amount']:,} $" if row["amount"] is not None else "TXT без суммы"
            return f"{amount} · {FINANCE_STATES.get(row['state'],row['state'])}"
        select = discord.ui.Select(placeholder="Источник выплаты", options=[
            discord.SelectOption(label=f"{labels[row['source']]} · {row['title']} · {datetime.fromtimestamp(row['stamp'],zone):%d.%m %H:%M}"[:100],
                                 value=str(index), description=description(row))
            for index,row in enumerate(rows[:12])])
        async def open_row(current):
            await check_finance(bot,current,guild,actor)
            row = rows[int(select.values[0])]
            from .finance_rc4 import statement
            sources={"event":"settlement","capt":"capt_sheet","calculator":"payout_record"}
            source=row["source"]
            if source in sources and row["state"] in ("exported","paid","cancelled"):
                item=await bot.call(sources[source],guild,row["number"])
                return await statement(bot,current,guild,actor,source,item)
            if source=="capt":
                return await capt_finance_panel(bot,current,row["number"])
            if source=="calculator":
                return await Calculator(bot,current).history_item(current,row["number"])
            actions=SafeView(timeout=180)
            async def download(next_interaction):
                await check_finance(bot,next_interaction,guild,actor)
                data=await bot.call("legacy_finance_file",guild,source,row["number"],row["revision"])
                await send_private_file(next_interaction,data,"payment.txt")
            async def back_to_history(next_interaction):
                await finance_history(bot,next_interaction,guild,actor,page)
            add_button(actions,"Скачать TXT",download)
            add_button(actions,"Назад",back_to_history)
            await wizard_reply(current, f"**{row['title']}** · {labels[source]} · "
                               f"{description(row)} · <t:{row['stamp']}:f>", actions)
        select.callback = open_row
        view.add_item(select)
    def turn(target):
        async def go(current):
            await finance_history(bot,current,guild,actor,target)
        return go
    if page:
        add_button(view, "‹ Назад", turn(page-1))
    if len(rows) > 12:
        add_button(view, "Далее ›", turn(page+1))
    async def back(current):
        await finance_home(bot,current,guild,actor)
    add_button(view, "Финансы", back)
    await wizard_reply(interaction,None,view,embed=card("История выплат",
        f"Страница {page+1}" if page or len(rows)>12 else "" if rows else "Записей нет."))


async def finance_home(bot, interaction, guild, actor):
    from .finance_rc4 import finance_back
    config=await check_finance(bot,interaction,guild,actor)
    if not config.get("channel") or interaction.channel_id!=config["channel"]:
        raise ValueError("Откройте /финансы в настроенном закрытом канале.")
    private_channel(interaction.channel,interaction.guild,set(config.get("roles",[])),"выплат")
    await finance_back(bot,interaction,guild,actor)


def register_services(bot):
    @bot.tree.command(name="финансы",description="Закрытое меню выплат Cramer")
    @app_commands.guild_only()
    async def finance(interaction:discord.Interaction):
        await finance_home(bot,interaction,interaction.guild_id,interaction.user.id)

    @bot.tree.command(name="анкета_фото",description="Прикрепить фото и открыть приватный предпросмотр анкеты")
    @app_commands.guild_only()
    async def application_photo(interaction:discord.Interaction, фото:discord.Attachment):
        await submit_application_photo(bot, interaction, фото)

    @bot.tree.command(name="рекрутер",description="Личная статистика или сводка руководства")
    @app_commands.guild_only()
    async def recruit_stats(interaction:discord.Interaction, все:bool=False):
        from .workspace import month_window
        options=await permission(bot,interaction,"recruitment")
        roles={r.id for r in interaction.user.roles}
        if все and not roles.intersection(options.get("lead_roles",[])) and await bot.tier(interaction)<2:
            raise ValueError("Сводка доступна руководству.")
        settings=await bot.call("settings",interaction.guild_id)
        start,end=month_window(settings["zone"])
        rows=await bot.call("recruiter_stats",interaction.guild_id,start,end)
        await reply(interaction,"\n".join(f"<@{r['member']}> · принято {r['accepted']} · отказано {r['rejected']} · "
                    f"собеседования {r['interviews']} · остались {r['retained']}"
                    for r in rows if все or r["member"]==interaction.user.id)[:1800] or "Активности за текущий месяц нет.")

    @bot.tree.command(name="премия_исправить",description="Открыть исправление расчёта премии")
    @app_commands.guild_only()
    async def correct_bonus(interaction:discord.Interaction):
        await bot.require_owner(interaction.user.id)
        await wizard_reply(interaction,"Откройте /финансы → Исправить премию в закрытом канале выплат.")
