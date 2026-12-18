"""Private finance views attached to the persistent finance entry point."""
import io
from datetime import datetime,timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import discord

from .capt_discord import finance_authorize
from .discord_response import committed
from .control import ConfirmView, SafeView, add_button, card, wizard_reply
from .payout_discord import Calculator, InputForm, rate_form


LABELS={"exported":"Ожидает оплаты","paid":"Оплачена","cancelled":"Отменена",
        "draft":"Черновик","approved":"Подготовлена"}


def finance_view(bot, *, persistent=False, scope=None):
    view=SafeView(timeout=None if persistent else 1800)
    for key,label in (("events","Выплаты за МП"),("capt","Капт"),("calc","Калькулятор"),
                      ("history","История"),("settings","Настройки")):
        async def open_section(current,key=key):
            guild,actor=scope or (current.guild_id,current.user.id)
            if persistent:
                from .service_discord import validate_panel
                await validate_panel(bot,current,"finance")
            await finance_authorize(bot,current,guild,actor)
            if key=="events":
                await event_list(bot,current,guild,actor)
            elif key=="capt":
                zone=ZoneInfo((await bot.call("settings",guild))["zone"])
                await capt_list(bot,current,guild,actor,datetime.now(zone).date().isoformat())
            elif key=="calc":
                await Calculator(bot,current).show(current)
            elif key=="history":
                from .service_discord import finance_history
                await finance_history(bot,current,guild,actor)
            else:
                await rate_form(bot,current)
        add_button(view,label,open_section,custom_id=f"cramer:finance:{key}" if persistent else None)
    return view


async def finance_back(bot,interaction,guild,actor):
    await finance_authorize(bot,interaction,guild,actor)
    await wizard_reply(interaction,None,finance_view(bot,scope=(guild,actor)),embed=card("ФИНАНСЫ",""))


async def event_list(bot,interaction,guild,actor,page=0,*,archived=False):
    await finance_authorize(bot,interaction,guild,actor)
    rows=await bot.call("discord_regular_dues",guild,page*20,archived=archived)
    zone=ZoneInfo((await bot.call("settings",guild))["zone"])
    view=SafeView(timeout=1800)
    if rows:
        select=discord.ui.Select(placeholder="Мероприятие",options=[
            discord.SelectOption(label=r["title"][:100],value=str(r["id"]),
                description=datetime.fromtimestamp(r["starts"],zone).strftime("%d.%m · %H:%M")) for r in rows[:20]])
        async def selected(current):
            await finance_authorize(bot,current,guild,actor)
            await EventPayout(bot,guild,actor,int(select.values[0]),archived=archived).show(current)
        select.callback=selected
        view.add_item(select)
    def turn(target):
        async def go(current):
            await event_list(bot,current,guild,actor,target,archived=archived)
        return go
    if page:
        add_button(view,"‹",turn(page-1))
    if len(rows)>20:
        add_button(view,"›",turn(page+1))
    async def back(current):
        if archived:
            await event_list(bot,current,guild,actor)
        else:
            await finance_back(bot,current,guild,actor)
    if not archived and await bot.call("discord_regular_dues",guild,archived=True):
        async def obligations(current):
            await event_list(bot,current,guild,actor,archived=True)
        add_button(view,"Обязательства до сброса",obligations)
    async def history(current):
        from .service_discord import finance_history
        await finance_history(bot,current,guild,actor)
    add_button(view,"История выплат",history)
    add_button(view,"Назад",back)
    title="ОБЯЗАТЕЛЬСТВА ДО СБРОСА" if archived else "ВЫПЛАТЫ ЗА МП"
    await wizard_reply(interaction,None,view,embed=card(title,"Выберите мероприятие." if rows else
                                                    "Нет доступных выплат."))


class EventPayout:
    def __init__(self,bot,guild,actor,event,*,archived=False):
        self.bot,self.guild,self.actor,self.event=bot,guild,actor,event
        self.archived=archived
        self.members=None
        self.params=None
        self.operation=uuid4().hex

    async def show(self,interaction,page=0,*,selecting=False):
        bot,guild,actor=self.bot,self.guild,self.actor
        await finance_authorize(bot,interaction,guild,actor)
        title,players=await bot.call("settlement_players",guild,self.event,archived=self.archived)
        if self.members is None:
            self.members={p["member"] for p in players if p["selected"]}
        view=SafeView(timeout=1800)

        async def back(current):
            if selecting:
                await self.show(current)
            else:
                await event_list(bot,current,guild,actor)
        if selecting:
            visible=players[page*20:(page+1)*20]
            if visible:
                picker=discord.ui.Select(placeholder="Получатели",min_values=0,max_values=len(visible),options=[
                    discord.SelectOption(label=p["nickname"][:100],value=str(p["member"]),
                        description=p["static_id"] or p["suggested_static"] or "Без Static ID",
                        default=p["member"] in self.members) for p in visible])
                async def select(current):
                    await finance_authorize(bot,current,guild,actor)
                    self.members=self.members-{p["member"] for p in visible}|{int(v) for v in picker.values}
                    await self.show(current,page,selecting=True)
                picker.callback=select
                view.add_item(picker)
            def turn(target):
                async def go(current):
                    await self.show(current,target,selecting=True)
                return go
            if page:
                add_button(view,"‹",turn(page-1))
            if (page+1)*20<len(players):
                add_button(view,"›",turn(page+1))
        else:
            async def members(current):
                await self.show(current,selecting=True)
            async def parameters(current):
                await finance_authorize(bot,current,guild,actor)
                async def save(submitted,profit,percent):
                    await finance_authorize(bot,submitted,guild,actor)
                    self.params={"profit":profit,"percent":percent}
                    await self.show(submitted)
                profit,percent=(self.params or {}).get("profit",""),(self.params or {}).get("percent","")
                await current.response.send_modal(InputForm("Премия",(("profit","Прибыль",profit,25),
                    ("percent","Процент",percent,12)),save))
            def export(mode):
                async def send(current):
                    await finance_authorize(bot,current,guild,actor)
                    row=await bot.call("settlement_export",guild,actor,self.event,self.operation,
                                       sorted(self.members),mode=mode,archived=self.archived,**(self.params or {}))
                    committed(current)
                    await statement(bot,current,guild,actor,"event",row,include_file=True)
                return send
            add_button(view,"Параметры" if self.params else "Рассчитать премию",parameters,discord.ButtonStyle.primary)
            add_button(view,"TXT без суммы",export("contract"))
            add_button(view,"Получатели",members)
            if self.params:
                add_button(view,"Сформировать TXT",export("premium"),discord.ButtonStyle.success)
        add_button(view,"Назад",back)
        text=f"**{title}** · Получателей: {len(self.members)}"
        if self.params:
            from .payouts import decimal_input
            try:
                profit=decimal_input(self.params["profit"],10**15)
                percent=decimal_input(self.params["percent"],100)
                text+=f"\nФонд {int(profit*percent/100):,} $"
            except ValueError as error:
                text+=f"\n{error}"
        if not self.members:
            text+="\nНет выбранных получателей."
        await wizard_reply(interaction,None,view,embed=card("ВЫПЛАТЫ ЗА МП",text))


async def statement(bot,interaction,guild,actor,source,row,*,include_file=False):
    await finance_authorize(bot,interaction,guild,actor)
    state=row["state"]
    snapshot=row["snapshot"]
    filename={"event":"event.txt","capt":"captures.txt","calculator":"payout.txt"}[source]
    filetext=row.get("file_text",snapshot.get("text",""))
    number=row["id"]
    method={"event":"settlement_action","capt":"capt_sheet_action","calculator":"payout_action"}[source]
    view=SafeView(timeout=1800)

    async def back(current):
        await finance_back(bot,current,guild,actor)

    async def download(current):
        loader={"event":"settlement","capt":"capt_sheet","calculator":"payout_record"}[source]
        await finance_authorize(bot,current,guild,actor)
        fresh=await bot.call(loader,guild,number)
        if fresh["state"] not in ("exported","paid"):
            raise ValueError("Ведомость больше недоступна для скачивания.")
        await statement(bot,current,guild,actor,source,fresh,include_file=True)

    def apply(action):
        async def confirm(current):
            await finance_authorize(bot,current,guild,actor)
            async def commit(submitted):
                await finance_authorize(bot,submitted,guild,actor)
                loader={"event":"settlement","capt":"capt_sheet","calculator":"payout_record"}[source]
                target="paid" if action=="pay" else "cancelled"
                try:
                    if source=="event":
                        fresh=await bot.call(method,guild,actor,number,action)
                    else:
                        field="sheet" if source=="capt" else "number"
                        fresh=await bot.call(method,guild,actor,action,**{field:number})
                except (ValueError,OSError,TimeoutError):
                    fresh=await bot.call(loader,guild,number)
                    if fresh["state"]!=target:
                        raise
                committed(submitted)
                await statement(bot,submitted,guild,actor,source,fresh)
            prompt="Подтвердите фактический перевод." if action=="pay" else "Подтвердите, что деньги не переводились."
            await wizard_reply(current,None,ConfirmView(actor,commit,private_update=True),
                               embed=card("ПОДТВЕРЖДЕНИЕ ОПЛАТЫ" if action=="pay" else "ОТМЕНА ВЫПЛАТЫ",prompt))
        return confirm

    if state in ("exported","paid"):
        add_button(view,"Скачать TXT",download)
    if state=="exported":
        add_button(view,"Оплачено",apply("pay"),discord.ButtonStyle.success)
        add_button(view,"Отменить",apply("cancel"),discord.ButtonStyle.danger)
    add_button(view,"Назад",back)
    total=snapshot.get("total")
    amount=f"{total:,} $" if total is not None else "TXT без суммы"
    description=f"{LABELS.get(state,state)} · {amount}"
    if snapshot.get("title"):
        description+=f"\n{snapshot['title']}"
    file=discord.File(io.BytesIO(filetext.encode("utf-8")),filename=filename) if include_file and filetext else None
    await wizard_reply(interaction,None,view,embed=card("ВЕДОМОСТЬ ВЫПЛАТ",description),file=file)


async def capt_list(bot,interaction,guild,actor,day,selected=frozenset(),page=0,operation=None,*,archived=False):
    await finance_authorize(bot,interaction,guild,actor)
    operation=operation or uuid4().hex
    zone=ZoneInfo((await bot.call("settings",guild))["zone"])
    today=datetime.now(zone).date()
    eligible=await bot.call("discord_capture_dues",guild,day,archived=archived)
    selected=set(selected)&{r["id"] for r in eligible}
    view=SafeView(timeout=1800)
    visible=eligible[page*20:(page+1)*20]
    async def open_day(current, value, chosen=frozenset(), index=0):
        await capt_list(bot,current,guild,actor,value,chosen,index,operation if value==day else None,archived=archived)
    if visible:
        picker=discord.ui.Select(placeholder="Капты",min_values=0,max_values=len(visible),options=[
            discord.SelectOption(label=row["title"][:100],value=str(row["id"]),default=row["id"] in selected,
                description=f"{datetime.fromtimestamp(row['starts'],zone):%H:%M} · {row['amount']:,} $")
            for row in visible])
        async def pick(current):
            await open_day(current,day,selected-{r["id"] for r in visible}|{int(v) for v in picker.values},page)
        picker.callback=pick
        view.add_item(picker)
    def select_day(value):
        async def show(current):
            await open_day(current,value)
        return show
    add_button(view,"Сегодня",select_day(today.isoformat()),row=1)
    add_button(view,"Вчера",select_day((today-timedelta(days=1)).isoformat()),row=1)
    async def date_form(current):
        await finance_authorize(bot,current,guild,actor)
        async def submit(submitted,stamp):
            await open_day(submitted,stamp)
        await current.response.send_modal(InputForm("Дата каптов",(("stamp","ГГГГ-ММ-ДД",day,10),),submit))
    add_button(view,"Выбрать дату",date_form,row=1)
    if eligible:
        async def all_events(current):
            if len(eligible)>100:
                raise ValueError("Выберите до ста каптов.")
            await open_day(current,day,{r["id"] for r in eligible},page)
        add_button(view,"Выбрать все",all_events,row=2)
    if page:
        async def prev(current):
            await open_day(current,day,selected,page-1)
        add_button(view,"‹",prev,row=2)
    if (page+1)*20<len(eligible):
        async def next_page(current):
            await open_day(current,day,selected,page+1)
        add_button(view,"›",next_page,row=2)
    text=f"{day} · Выбрано {len(selected)}"
    if selected:
        result=await bot.call("capt_preview",guild,day,sorted(selected),archived=archived)
        text+=f" · {result['total']:,} $"
        if result["problems"]:
            text+="\n"+"\n".join(result["problems"][:5])
        else:
            async def export(current):
                await finance_authorize(bot,current,guild,actor)
                row=await bot.call("capt_sheet_action",guild,actor,"quick_export",day=day,events=sorted(selected),
                                   digest=result["digest"],operation=operation,archived=archived)
                committed(current)
                await statement(bot,current,guild,actor,"capt",row,include_file=True)
            add_button(view,"Сформировать TXT",export,discord.ButtonStyle.success,row=3)
    async def history(current):
        from .service_discord import finance_history
        await finance_history(bot,current,guild,actor)
    async def back(current):
        if archived:
            await capt_list(bot,current,guild,actor,day)
        else:
            await finance_back(bot,current,guild,actor)
    if not archived:
        async def obligations(current):
            await capt_list(bot,current,guild,actor,day,archived=True)
        add_button(view,"Обязательства из архива",obligations,row=4)
    add_button(view,"История выплат",history,row=3)
    add_button(view,"Назад",back,row=3)
    title="ОБЯЗАТЕЛЬСТВА ЗА КАПТЫ" if archived else "ВЫПЛАТЫ ЗА КАПТЫ"
    await wizard_reply(interaction,None,view,embed=card(title,text if eligible else f"Нет доступных выплат.\n{day}"))
