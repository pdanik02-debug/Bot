"""Persistent Discord entry points for finance and recruitment."""
import asyncio
import io
import json
import logging
from datetime import datetime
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
                description=(f"№{row['id']} · {'Капт' if row['event_type']=='capt' else 'Сбор'} · "
                    f"{datetime.fromtimestamp(row['completed_at'] or row['starts'],zone):%d.%m.%Y} · "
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
                 description=f"Discord ID {row['member']}", value=str(row["member"]),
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
            status=await bot.call("recruitment_status",interaction.guild_id,interaction.user.id)
            if status and status["status"] in ("pending","interview","processing"):
                return await application_status(bot,interaction)
            settings=await bot.call("settings",interaction.guild_id)
            draft=await bot.call("recruitment_draft",interaction.guild_id,interaction.user.id,
                                 settings.get("recruitment",{}).get("questions",QUESTIONS), versioned=True)
            questions, answers, version = draft
            if all(q["id"] in answers for q in questions):
                return await application_preview(bot,interaction,version)
            await interaction.response.send_modal(ApplicationStep(bot,*draft))

        async def status(interaction):
            await validate_panel(bot,interaction,"recruitment")
            await application_status(bot,interaction)

        add_button(self,"Подать заявку",apply,discord.ButtonStyle.danger,custom_id="cramer:recruitment:apply")
        add_button(self,"Моя заявка",status,custom_id="cramer:recruitment:status")


async def validate_panel(bot,interaction,kind):
    await bot.require_guild(interaction.guild_id)
    panel=await bot.call("service_panel",interaction.guild_id,kind)
    if not panel or not interaction.message or panel["message"]!=interaction.message.id:
        raise ValueError("Откройте действующую карточку сервера.")


def service_embed(kind, config):
    if kind != "recruitment":
        raise ValueError("Финансовые операции доступны через /финансы.")
    title = "CRAMER | RECRUITMENT"
    description = config.get("description") or (
        "Хочешь стать частью семьи? Заполни анкету. Фотография игрового персонажа обязательна.")
    embed=discord.Embed(title=title,description=description,colour=0xd93446)
    embed.add_field(name="Порядок вступления",value="Заполните анкету и приложите фото → рассмотрение рекрутером → решение.",inline=False)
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
                embed.title=="CRAMER | RECRUITMENT" for embed in message.embeds):
            return
        buttons={getattr(component,"custom_id",None) for row in message.components for component in row.children}
        if "cramer:recruitment:apply" not in buttons or "cramer:recruitment:status" in buttons:
            return
        config=(await bot.call("settings",guild.id)).get("recruitment",{})
        await message.edit(embed=service_embed("recruitment",config),
                           view=ServicePanel(bot,"recruitment"),allowed_mentions=QUIET)


async def install_panel(bot,guild,kind,*,options=None):
    if kind != "recruitment":
        raise ValueError("Финансовые операции доступны через /финансы.")
    await bot.require_guild(guild.id)
    config = options if options is not None else (await bot.call("settings",guild.id)).get(kind,{})
    identifier=config.get("public")
    channel=await configured_text_channel(bot,guild,identifier,kind)
    await review_channel(bot,guild,config)
    embed = service_embed(kind, config)
    marker=f"cramer:{kind}:panel"
    async with bot.event_lock(("service",guild.id,kind)):
        await upsert_message(bot,channel,embed,ServicePanel(bot,kind),marker,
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
            panel_button = {"cramer:recruitment:panel": "cramer:recruitment:apply"}.get(marker)
            same_panel = panel_button and any(getattr(child, "custom_id", "") == panel_button for child in components)
            same_review = marker.startswith("cramer:application:") and any(
                e.title == embed.title for e in candidate.embeds)
            if candidate.author.id==bot.user.id and (same_panel or same_review or any(e.footer.text==marker for e in candidate.embeds)):
                await candidate.edit(embed=embed,view=view,allowed_mentions=QUIET)
                await save(candidate.id)
                break
        else:
            kwargs={"file":file} if file else {}
            msg=await channel.send(embed=embed,view=view,allowed_mentions=QUIET,**kwargs)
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
    await interaction.response.defer(ephemeral=True,thinking=True)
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


async def application_status(bot,interaction):
    await bot.require_guild(interaction.guild_id)
    latest=await bot.call("recruitment_status",interaction.guild_id,interaction.user.id)
    description="Отправленных заявок пока нет."
    if latest:
        description=f"Заявка №{latest['id']} · {STATES.get(latest['status'],latest['status'])}"
        if latest["reason"] and latest["status"]=="rejected":
            description+=f"\nПричина: {latest['reason'][:500]}"
    await wizard_reply(interaction,None,embed=card("МОЯ ЗАЯВКА",description))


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
    embed=card("ТВОЯ ЗАЯВКА","Фото прикреплено." if photo else "Прикрепите обязательную фотографию персонажа.")
    total=max(1,(len(questions)+3)//4)
    page=min(page,total-1)
    embed.set_footer(text=f"Страница {page+1}/{total}")
    for q in questions[page*4:(page+1)*4]:
        embed.add_field(name=q["label"][:256],value=(answers.get(q["id"]) or "—")[:1000],inline=False)
    complete=all(q["id"] in answers and (answers[q["id"]] or not q["required"]) for q in questions)
    if photo:
        embed.set_image(url=f"attachment://{photo[1]}")
    view=SafeView(timeout=420)

    async def edit(current):
        await checked(current)
        await current.response.send_modal(ApplicationStep(bot,questions,answers,version,start=page*4))

    async def upload(current):
        await checked(current)
        await current.response.send_modal(ApplicationPhoto(bot,guild,owner,version))

    async def send(current):
        await checked(current)
        await current.response.defer(ephemeral=True,thinking=not getattr(getattr(getattr(current,"message",None),"flags",None),"ephemeral",False))
        config=(await bot.call("settings",guild)).get("recruitment",{})
        await review_channel(bot,current.guild,config)
        number=await bot.call("recruitment_submit",guild,owner,expected=version)
        await deliver_application(bot,current,number)

    def turn(target):
        async def change(current):
            await checked(current)
            await application_preview(bot,current,version,target)
        return change

    async def close(current):
        await checked(current)
        await wizard_reply(current,None,embed=card("АНКЕТА","Черновик сохранён. Продолжите через «Подать заявку»."))

    if complete and photo:
        add_button(view,"Отправить заявку",send,discord.ButtonStyle.success)
    add_button(view,"Изменить",edit)
    add_button(view,"Заменить фото" if photo else "Прикрепить фото",upload,discord.ButtonStyle.primary)
    add_button(view,"Отмена",close,discord.ButtonStyle.danger)
    if page:
        add_button(view,"‹ Назад",turn(page-1),row=1)
    if page+1<total:
        add_button(view,"Далее ›",turn(page+1),row=1)
    await wizard_reply(interaction,None,view,embed=embed,file=discord.File(io.BytesIO(photo[0]),filename=photo[1]) if photo else None)


async def deliver_application(bot,interaction,number):
    guild=interaction.guild
    try:
        async with bot.event_lock(("application",guild.id,number)):
            await publish_review(bot,guild,number)
    except (discord.HTTPException,OSError,ValueError):
        LOG.warning("Заявка %s сохранена, доставка рекрутерам ожидает повтора",number)
        return await wizard_reply(interaction,None,embed=card("ТВОЯ ЗАЯВКА",f"Заявка №{number} сохранена. Доставка рекрутерам ожидает повтора."))
    await wizard_reply(interaction,None,embed=card("ТВОЯ ЗАЯВКА",f"Заявка №{number} передана рекрутерам."))


class ApplicationStep(SafeModal,title="Анкета кандидата"):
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
            return await application_preview(self.bot,interaction,version,self.step[0]//4)
        owner=interaction.user.id
        view=SafeView(timeout=300)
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


def review_embed(row):
    answers=json.loads(row["answers"])
    caption = ("Собеседование завершено · ждёт решения" if row["status"] == "interview"
               and row.get("interview_finished") else STATES[row["status"]])
    body=[f"**{caption}** · <@{row['member']}>"]
    body.extend(f"**{q['label']}:** {answers[q['id']][:300]}" for q in json.loads(row["questions"]) if answers.get(q["id"]))
    if row["reason"]:
        body.append(f"**Причина:** {row['reason']}")
    embed=discord.Embed(title=f"CRAMER | Заявка №{row['id']}",description="\n".join(body)[:4096],colour=0xff5365)
    embed.set_image(url="attachment://"+row["filename"])
    return embed


async def publish_review(bot,guild,number):
    row=await bot.call("recruitment_row",guild.id,number)
    if not row:
        raise ValueError("Заявка недоступна.")
    config=(await bot.call("settings",guild.id)).get("recruitment",{})
    channel=await review_channel(bot,guild,config)
    view=ReviewPanel(bot, row["status"]) if row["status"] in ("pending","interview","processing") and not row.get("archived") else None
    attachment=discord.File(io.BytesIO(row["photo"]),filename=row["filename"])
    await upsert_message(bot,channel,review_embed(row),view,f"cramer:application:{number}",row,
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
    await interaction.response.defer(ephemeral=True,thinking=True)
    _,row=await locate_application(bot,interaction)
    guild,number,actor=interaction.guild,row["id"],interaction.user.id
    async def authorize():
        config, current = await locate_application(bot, interaction)
        if current["id"] != number:
            raise ValueError("Карточка заявки устарела.")
        return config

    status = await process_application(bot, guild, number, actor, action, reason, authorize=authorize)
    await reply(interaction, status)


async def process_application(bot, guild, number, actor, action, reason="", *, authorize):
    async with bot.event_lock(("application", guild.id, number)):
        config = await authorize()
        row = await bot.call("recruitment_row", guild.id, number)
        if not row or action not in ("accepted", "rejected", "interview", "pending", "finish_interview", "archive", "delete"):
            raise ValueError("Заявка или действие недоступны.")
        if action in ("finish_interview", "archive", "delete"):
            await bot.call("recruitment_lifecycle", guild.id, number, actor, action)
            if action == "delete":
                return "Заявка удалена из списка. История решений сохранена."
        if action == "pending":
            await bot.call("recruitment_action", guild.id, number, actor, action)
        if action=="accepted":
            if row["status"] not in ("pending","interview","processing"):
                raise ValueError("Заявка уже рассмотрена.")
            member=await guild.fetch_member(row["member"])
            me=guild.me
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
                    await member.add_roles(*missing, reason=f"Cramer: заявка {number}")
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
                        await member.edit(nick=nickname, reason=f"Cramer: заявка {number}")
                    except discord.HTTPException as error:
                        nickname_warning = f"Discord не подтвердил смену ника (HTTP {error.status})."
            await bot.call("recruitment_action", guild.id, number, actor, "accepted")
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
        elif action == "rejected":
            await bot.call("recruitment_action", guild.id, number, actor, action, reason)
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
            return status + " Карточка обновится после восстановления доступа."
    return status


class RejectApplication(SafeModal,title="Отклонение заявки"):
    reason=discord.ui.TextInput(label="Причина отказа",style=discord.TextStyle.paragraph,max_length=1000)

    def __init__(self,bot):
        super().__init__()
        self.bot=bot

    async def on_submit(self,interaction):
        await decide(self.bot,interaction,"rejected",self.reason.value.strip())


class ReviewPanel(SafeView):
    def __init__(self, bot, state="pending"):
        super().__init__(timeout=None)
        async def accept(interaction):
            await decide(bot,interaction,"accepted")
        async def reject(interaction):
            await locate_application(bot,interaction)
            await interaction.response.send_modal(RejectApplication(bot))
        async def interview(interaction):
            await decide(bot,interaction,"interview")
        add_button(self,"Принять",accept,discord.ButtonStyle.success,custom_id="cramer:apply:accept")
        if state != "processing":
            add_button(self,"Отказать",reject,discord.ButtonStyle.danger,custom_id="cramer:apply:reject")
        if state == "pending":
            add_button(self,"Вызвать на собеседование",interview,custom_id="cramer:apply:interview")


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
    labels = {"bonus":"Премия за сбор", "contract":"Контракт", "capt":"Капты", "calculator":"Калькулятор"}
    if rows:
        select = discord.ui.Select(placeholder="Источник выплаты", options=[
            discord.SelectOption(label=f"{labels[row['source']]} · №{row['number']} · {row['title']}"[:100],
                                 value=str(index), description=FINANCE_STATES.get(row["state"],row["state"]))
            for index,row in enumerate(rows[:12])])
        async def open_row(current):
            await check_finance(bot,current,guild,actor)
            row = rows[int(select.values[0])]
            if row["source"] == "capt":
                return await capt_finance_panel(bot,current,row["number"])
            if row["source"] == "calculator":
                return await Calculator(bot,current).history_item(current,row["number"])
            await wizard_reply(current, f"**{labels[row['source']]}** · мероприятие №{row['number']} · "
                               f"{row['state']} · <t:{row['stamp']}:f> · автор <@{row['actor']}>", view)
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
    await wizard_reply(interaction, "**История выплат** · " + (f"Страница {page+1}" if rows else "Записей нет."), view)


async def finance_home(bot, interaction, guild, actor):
    from .payout_discord import Calculator, rate_form
    from .capt_discord import CaptFinanceForm
    config = await check_finance(bot,interaction,guild,actor)
    if not config.get("channel") or interaction.channel_id != config["channel"]:
        raise ValueError("Откройте /финансы в настроенном закрытом канале выплат.")
    private_channel(interaction.channel,interaction.guild,set(config.get("roles",[])),"выплат")
    view = SafeView(timeout=180)
    def general(action):
        async def open_events(current):
            await finance_events_menu(bot,current,action,context=(guild,actor))
        return open_events
    async def day(current):
        await check_finance(bot,current,guild,actor)
        await current.response.send_modal(CaptFinanceForm(bot))
    async def calculator(current):
        await check_finance(bot,current,guild,actor)
        await Calculator(bot,current).show(current)
    async def history(current):
        await finance_history(bot,current,guild,actor)
    async def settings(current):
        await check_finance(bot,current,guild,actor)
        await rate_form(bot,current)
    async def retire(current):
        await check_finance(bot,current,guild,actor)
        await bot.require_owner(actor)
        verified = await old_finance_panel(bot,current.guild)
        async def confirm(confirmed):
            await check_finance(bot,confirmed,guild,actor)
            await bot.require_owner(actor)
            message = await old_finance_panel(bot,confirmed.guild)
            if message.id != verified.id or message.channel.id != verified.channel.id:
                raise ValueError("Сохранённая панель изменилась. Повторите проверку.")
            try:
                await message.delete()
            except discord.HTTPException:
                raise ValueError("Discord не подтвердил удаление. Проверьте панель вручную.") from None
            await bot.call("audit",guild,None,actor,f"Снята прежняя финансовая панель №{message.id}")
            await wizard_reply(confirmed,"Старая финансовая панель снята.")
        await wizard_reply(current, f"Снять старую панель из канала <#{verified.channel.id}>? "
                           f"Сообщение №{verified.id}.", ConfirmView(actor,confirm,private_update=True))
    add_button(view,"Премия за сбор",general("bonus"))
    add_button(view,"Контрактные выплаты",general("contract"))
    add_button(view,"Дневные выплаты каптов",day)
    add_button(view,"Калькулятор выплат",calculator)
    add_button(view,"История выплат",history)
    if actor == await bot.system_owner_id():
        add_button(view,"Настройки ставок",settings)
        add_button(view,"Исправить премию",general("correct"))
        if await bot.call("service_panel",guild,"finance"):
            add_button(view,"Снять старую панель",retire)
    rate = (await bot.call("settings",guild)).get("capt_rate")
    text = "**Финансы Cramer**"
    if rate is not None:
        text += f" · Глобальная ставка капта: {rate:,} $"
    await wizard_reply(interaction,text,view)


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
