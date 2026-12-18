"""Mobile financial workflows with issuer and guild checks at every step."""
from uuid import uuid4

import discord

from .discord_response import committed
from .control import SafeView, SafeModal, ConfirmView, add_button, wizard_reply
from .capt_discord import FINANCE_STATES, finance_authorize


class FinanceSession:
    def __init__(self,bot,interaction):
        self.bot=bot
        self.guild=interaction.guild_id
        self.actor=interaction.user.id

    async def check(self,interaction):
        await finance_authorize(self.bot,interaction,self.guild,self.actor)


class InputForm(SafeModal):
    def __init__(self,title,fields,callback):
        super().__init__(title=title)
        self.callback=callback
        self.fields={}
        for key,label,default,limit in fields:
            widget=discord.ui.TextInput(label=label,default=default,max_length=limit)
            self.fields[key]=widget
            self.add_item(widget)

    async def on_submit(self,interaction):
        await self.callback(interaction,**{key:field.value for key,field in self.fields.items()})


def player_search(rows,query):
    words=query.casefold().split()
    return [row for row in rows if all(word in f"{row['nickname']} {row['static_id']}".casefold() for word in words)]


def selected_page(previous, visible, picked):
    return (previous-{p["member"] for p in visible})|{int(value) for value in picked}


class Calculator(FinanceSession):
    def __init__(self,bot,interaction):
        super().__init__(bot,interaction)
        self.operation=uuid4().hex
        self.parameters=dict(amount="1000000",percent="35",comment="Премия")
        self.members=set()
        self.query=""
        self.page=0
        self.revision=0

    async def show(self,interaction):
        await self.check(interaction)
        rows=await self.bot.call("payout_candidates",self.guild)
        available={r["member"] for r in rows}
        cfg=(await self.bot.call("settings",self.guild)).get("finance",{})
        excluded=set(cfg.get("exclude_users",()))
        import json
        excluded_roles=set(cfg.get("exclude_roles",()))
        defaults={r["member"] for r in rows if r["member"] not in excluded
                  and not excluded_roles.intersection(map(int,json.loads(r["roles"])))}
        self.members.intersection_update(available)
        filtered=player_search(rows,self.query)
        pages=max(1,(len(filtered)+19)//20)
        self.page=min(self.page,pages-1)
        visible=filtered[self.page*20:(self.page+1)*20]
        self.revision+=1
        revision=self.revision
        view=SafeView(timeout=180)

        async def check(current):
            await self.check(current)
            if revision!=self.revision:
                raise ValueError("Это меню устарело. Используйте последнее сообщение.")

        if visible:
            select=discord.ui.Select(placeholder="Получатели на этой странице",min_values=0,max_values=len(visible),options=[
                discord.SelectOption(label=(p["nickname"] or "Без имени")[:100],value=str(p["member"]),
                    description=("Static ID "+p["static_id"] if p["static_id"] else "Static ID отсутствует")[:100],
                    default=p["member"] in self.members) for p in visible])
            async def changed(current):
                await check(current)
                self.members=selected_page(self.members,visible,select.values)
                await self.show(current)
            select.callback=changed
            view.add_item(select)

        def turn(delta):
            async def change(current):
                await check(current)
                self.page=max(0,min(pages-1,self.page+delta))
                await self.show(current)
            return change

        async def parameters(current):
            await check(current)
            async def apply(submit,**values):
                await check(submit)
                self.parameters.update(values)
                await self.show(submit)
            await current.response.send_modal(InputForm("Параметры выплаты",(
                ("amount","Общая сумма",self.parameters["amount"],25),
                ("percent","Процент",self.parameters["percent"],12),
                ("comment","Причина",self.parameters["comment"],500)),apply))

        async def search(current):
            await check(current)
            async def apply(submit,query):
                await check(submit)
                self.query="" if query=="*" else query
                self.page=0
                await self.show(submit)
            await current.response.send_modal(InputForm("Поиск получателей",(
                ("query","Ник или Static ID (* — все)",self.query or "*",65),),apply))

        def all_members(select_all):
            async def change(current):
                await check(current)
                self.members=defaults.copy() if select_all else set()
                await self.show(current)
            return change

        for label,fn in (("‹",turn(-1)),("›",turn(1)),("Поиск",search),("Параметры",parameters),
                         ("Выбрать всех",all_members(True)),("Снять выбор",all_members(False))):
            add_button(view,label,fn)

        if self.members:
            try:
                params=dict(self.parameters,members=sorted(self.members))
                result=await self.bot.call("payout_preview",self.guild,**params)
            except ValueError as error:
                result=None
                details=str(error)
            else:
                details=summary(result)
                if result["problems"]:
                    details+="\n"+"\n".join(result["problems"][:5])
                else:
                    async def export(current):
                        from .finance_rc4 import statement
                        await check(current)
                        item=await self.bot.call("payout_action",self.guild,self.actor,"quick_export",
                            operation=self.operation,digest=result["digest"],parameters=params)
                        await statement(self.bot,current,self.guild,self.actor,"calculator",item,include_file=True)
                    add_button(view,"Сформировать TXT",export,discord.ButtonStyle.success)
        else:
            details="Укажите параметры и выберите получателей."

        async def history(current):
            await check(current)
            await self.history(current)
        async def back(current):
            from .finance_rc4 import finance_back
            await check(current)
            await finance_back(self.bot,current,self.guild,self.actor)
        add_button(view,"Назад",back)
        await wizard_reply(interaction,f"**Калькулятор выплат** · Страница {self.page+1}/{pages} · Выбрано {len(self.members)}\n"+details,view)

    async def history(self,interaction,offset=0):
        await self.check(interaction)
        rows=await self.bot.call("payout_history",self.guild,offset)
        view=SafeView(timeout=180)
        if rows:
            select=discord.ui.Select(placeholder="Открыть операцию",options=[
                discord.SelectOption(label=f"{r['comment']}"[:100],value=str(r["id"]),
                    description=f"{FINANCE_STATES[r['state']]} · {r['total']} $") for r in rows[:25]])
            async def opened(current):
                await self.history_item(current,int(select.values[0]))
            select.callback=opened
            view.add_item(select)

        def turn(delta):
            async def move(current):
                await self.history(current,max(0,offset+delta))
            return move

        if offset:
            add_button(view,"‹",turn(-25))
        if len(rows)>25:
            add_button(view,"›",turn(25))
        async def back(current):
            await self.check(current)
            await Calculator(self.bot,current).show(current)
        add_button(view,"Новый расчёт",back)
        await wizard_reply(interaction,"**История самостоятельных выплат**"+("" if rows else " · Записей нет."),view)

    async def history_item(self,interaction,number):
        from .service_discord import send_private_file
        await self.check(interaction)
        item=await self.bot.call("payout_record",self.guild,number)
        state=item["state"]
        view=SafeView(timeout=180)
        def perform(key):
            async def command(current):
                await self.check(current)
                async def commit(confirmed,reason=""):
                    await self.check(confirmed)
                    result=await self.bot.call("payout_action",self.guild,self.actor,key,number=number,reason=reason)
                    committed(confirmed)
                    if key=="export":
                        await wizard_reply(confirmed,"Повторный TXT. Не импортируйте его повторно." if result["repeated"]
                                           else "Ведомость экспортирована. Перевод не выполнен.")
                        await send_private_file(confirmed,result["snapshot"]["text"],"payout.txt")
                    else:
                        await self.history_item(confirmed,number)
                if key in ("pay","cancel"):
                    await current.response.send_modal(InputForm("Подтверждение выплаты",(
                        ("reason","Причина или подтверждение перевода","",500),),commit))
                elif key=="approve":
                    await wizard_reply(current,"Утвердить сохранённую ведомость?",ConfirmView(self.actor,commit,private_update=True))
                else:
                    await commit(current)
            return command
        for key,label,states in (
            ("approve","Утвердить",("draft",)),("export","Скачать TXT",("approved","exported","paid")),
            ("pay","Подтвердить оплату",("exported",)),("cancel","Отменить",("draft","approved","exported"))):
            if state in states:
                add_button(view,label,perform(key))
        add_button(view,"К истории",self.history)
        await wizard_reply(interaction,f"**Выплата · {FINANCE_STATES[state]}** · <t:{item['stamp']}:d> · "
                           f"<@{item['actor']}>\n"+summary(item["snapshot"]),view)


def summary(result):
    return (f"{result['amount']} $ × {result['percent']}% · {discord.utils.escape_markdown(result['comment'])}\n"
            f"Фонд {result['fund']} $ · Каждому {result['each']} $ · Перечень {len(result['recipients'])}\n"
            f"Остаток фонда {result['fund_remainder']} $ · Остаток общей суммы {result['remainder']} $")


def txt_preview(text):
    return "\n".join(text.splitlines()[:9]).replace("`","ˋ")[:800]


async def rate_form(bot,interaction):
    session=FinanceSession(bot,interaction)
    async def owner(current):
        if (current.guild_id,current.user.id)!=(session.guild,session.actor):
            raise ValueError("Откройте собственное меню.")
        await session.check(current)
        await bot.require_owner(session.actor)
    await owner(interaction)
    enabled=await bot.call("settings",session.guild)
    from .control import card
    from .finance_rc4 import finance_back
    view=SafeView(timeout=900)
    picker=discord.ui.Select(placeholder="Индивидуальные ставки",options=[
        discord.SelectOption(label="Сохранить индивидуальные ставки",value="keep",default=True),
        discord.SelectOption(label="Заменить индивидуальные ставки",value="override")])
    choice={"include":False}
    async def select(current):
        await owner(current)
        choice["include"]=picker.values[0]=="override"
        picker.options[0].default=not choice["include"]
        picker.options[1].default=choice["include"]
        await wizard_reply(current,None,view,embed=card("ГЛОБАЛЬНЫЕ СТАВКИ",
            "Индивидуальные ставки будут заменены." if choice["include"] else "Индивидуальные ставки будут сохранены."))
    picker.callback=select
    view.add_item(picker)

    async def fields(current):
        await owner(current)
        include=choice["include"]
        async def preview(submitted,rate,damage):
            await owner(submitted)
            from .capt_results import combat_number
            kill,hit=combat_number(rate),combat_number(damage)
            plan=await bot.call("capt_rate_preview",session.guild,kill,include,hit)
            from .rate_preview import amount, event_lines, summary_lines
            from zoneinfo import ZoneInfo
            from datetime import datetime

            zone=ZoneInfo(enabled["zone"])
            lines=[]
            for event, captions in event_lines(plan):
                title=discord.utils.escape_markdown(event["title"])[:120]
                date=datetime.fromtimestamp(event["starts"],zone).strftime("%d.%m.%Y %H:%M")
                lines.extend((f"**{title}** · {date}", *captions))
                for player in event["players"]:
                    name=discord.utils.escape_markdown(player["name"])[:70]
                    lines.append(f"• {name} · {player['kills']} к. / {player['damage']} ур. · "
                                 f"{amount(player['before'])} → {amount(player['after'])} $")
                lines.append("")
            for item in plan["exclusions"]:
                lines.append(f"↳ {discord.utils.escape_markdown(item['title'])[:110]} · {item['reason']}")
            pages=[[]]
            length=0
            for line in lines:
                if length+len(line)>2200:
                    pages.append([])
                    length=0
                pages[-1].append(line)
                length+=len(line)+1
            state={"done":False,"page":0}
            confirmation=SafeView(timeout=900)

            async def draw(current):
                description="\n".join(filter(None,summary_lines(plan)))
                description+="\n\n"+"\n".join(pages[state["page"]])
                embed=card("ПРЕДПРОСМОТР ГЛОБАЛЬНЫХ СТАВОК",description)
                if len(pages)>1:
                    embed.set_footer(text=f"Страница {state['page']+1} из {len(pages)}")
                    previous.disabled=state["page"]==0
                    following.disabled=state["page"]==len(pages)-1
                await wizard_reply(current,None,confirmation,embed=embed)

            async def apply(confirmed):
                await owner(confirmed)
                if state["done"]:
                    return
                state["done"]=True
                try:
                    changed=await bot.call("capt_rate_apply",session.guild,session.actor,kill,digest=plan["digest"],
                        overrides=include,reason="Изменены глобальные ставки",damage_rate=hit)
                except Exception:
                    state["done"]=False
                    raise
                committed(confirmed)
                confirmation.stop()
                bot.dirty.update(row["event"] for row in changed["events"])
                await finance_back(bot,confirmed,session.guild,session.actor)

            async def cancel(current):
                await owner(current)
                if state["done"]:
                    return
                state["done"]=True
                confirmation.stop()
                await finance_back(bot,current,session.guild,session.actor)

            add_button(confirmation,"Подтвердить",apply,discord.ButtonStyle.success)
            add_button(confirmation,"Отмена",cancel)
            if len(pages)>1:
                def turn(step):
                    async def move(current):
                        await owner(current)
                        if not state["done"]:
                            state["page"]=max(0,min(len(pages)-1,state["page"]+step))
                            await draw(current)
                    return move
                previous=add_button(confirmation,"‹",turn(-1),row=1)
                following=add_button(confirmation,"›",turn(1),row=1)
            await draw(submitted)
        await current.response.send_modal(InputForm("Глобальные ставки",(
            ("rate","За килл",str(enabled["capt_rate"]),10),("damage","За 500 урона",str(enabled["capt_damage_rate"]),10)),preview))
    async def back(current):
        await finance_back(bot,current,session.guild,session.actor)
    add_button(view,"Изменить ставки",fields,discord.ButtonStyle.primary)
    add_button(view,"Назад",back)
    await wizard_reply(interaction,None,view,embed=card("ГЛОБАЛЬНЫЕ СТАВКИ",
                       f"За килл {enabled['capt_rate']:,} $ · За 500 урона {enabled['capt_damage_rate']:,} $"))
