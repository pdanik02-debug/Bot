"""Discord capture dialogs and fresh authorization for persistent components."""
import discord

from .capt_results import OUTCOMES, capt_payment, combat_number
from .discord_response import committed
from .control import SafeModal, SafeView, add_button, card, reply, wizard_reply


async def reviewer(bot, interaction):
    if interaction.guild is None or interaction.user.bot or interaction.user.pending:
        raise ValueError("Действие доступно участнику сервера.")
    await bot.require_guild(interaction.guild_id)
    settings = await bot.call("settings", interaction.guild_id)
    roles = set(settings["capt_review_roles"]) - {interaction.guild_id}
    member = await interaction.guild.fetch_member(interaction.user.id)
    if not roles.intersection(role.id for role in member.roles) and member.id != await bot.system_owner_id():
        raise ValueError("Требуется настроенная роль проверки каптов.")


async def capt_administrator(bot,interaction):
    await reviewer(bot,interaction)
    if interaction.user.id!=await bot.system_owner_id() and await bot.tier(interaction)<2:
        raise ValueError("Действие с результатами капта доступно руководству.")


async def finish_menu(bot, interaction, event, *, historical=False):
    registration=await bot.call("registration",event["id"])
    modern=registration.get("rc4_finish_minutes") in (5,10)
    rc5=registration.get("rc5_event")
    if rc5:
        await capt_administrator(bot,interaction)
    elif historical and not modern:
        await reviewer(bot, interaction)
    else:
        if not await bot.can_manage(interaction, event["organizer"]):
            raise ValueError("Завершить капт может его коллер или руководство.")
    token = (interaction.guild_id,interaction.user.id)
    view = SafeView(timeout=160)

    def choose(outcome):
        async def run(current):
            if token != (current.guild_id,current.user.id):
                raise ValueError("Откройте собственное меню.")
            if modern:
                row=await bot.checked_event(current,event["id"],manage=True,active_only=not historical)
                if rc5:
                    await capt_administrator(bot,current)
                elif not await bot.can_manage(current,row["organizer"]):
                    raise ValueError("Исход выбирает организатор или руководство.")
                await current.response.defer()
                await bot.call("finish_capt",current.guild_id,event["id"],current.user.id,outcome,
                               historical=historical,reason="Выбор исхода после таймера" if historical else "")
                committed(current)
                bot.dirty.add(event["id"])
                return await manage_results(bot,current,event["id"])
            if historical:
                await reviewer(bot,current)
                await current.response.send_modal(CaptEdit(bot,event["id"],"outcome",0,value=outcome))
            else:
                row = await bot.checked_event(current,event["id"],manage=True)
                if not await bot.can_manage(current,row["organizer"]):
                    raise ValueError("Завершить капт может его коллер или руководство.")
                await CaptCompletion(bot,current,event["id"],outcome).show(current)
        return run
    for outcome,title in OUTCOMES.items():
        add_button(view,title,choose(outcome),discord.ButtonStyle.success if outcome=="win" else discord.ButtonStyle.danger)
    await wizard_reply(interaction,None,view,embed=card("ЗАВЕРШЕНИЕ КАПТА","Выберите победу или поражение."))


class CombatInput(SafeModal,title="Результат игрока"):
    kills=discord.ui.TextInput(label="Киллы",required=False,max_length=7)
    damage=discord.ui.TextInput(label="Урон",required=False,max_length=10)

    def __init__(self,session,member,player,page):
        super().__init__()
        self.session,self.member,self.page=session,member,page
        self.revision=session.revision
        self.kills.default=str(player["kills"]) if player["kills"] else None
        self.damage.default=str(player["damage"]) if player["damage"] else None

    async def on_submit(self,interaction):
        await self.session.check(interaction,self.revision)
        self.session.entries[self.member]=(combat_number(self.kills.value,1_000_000),combat_number(self.damage.value))
        await self.session.show(interaction,self.page)


class CaptCompletion:
    def __init__(self,bot,interaction,event,outcome):
        self.bot,self.event,self.outcome=bot,event,outcome
        self.scope=interaction.guild_id,interaction.user.id
        self.entries={}
        self.revision=0
        self.finished=False

    async def check(self,interaction,revision):
        if (interaction.guild_id,interaction.user.id)!=self.scope or self.finished or revision!=self.revision:
            raise ValueError("Откройте актуальное меню завершения капта.")
        row=await self.bot.checked_event(interaction,self.event,manage=True)
        if not await self.bot.can_manage(interaction,row["organizer"]):
            raise ValueError("Завершить капт может его коллер или руководство.")
        if self.finished or revision!=self.revision:
            raise ValueError("Меню капта уже изменилось.")

    async def show(self,interaction,page=0,*,summary=False):
        guild,actor=self.scope
        revision=self.revision
        await self.check(interaction,revision)
        result=await self.bot.call("capt_finish_preview",guild,self.event,self.outcome,self.entries)
        if revision!=self.revision:
            return
        self.revision+=1
        revision=self.revision
        players=result["players"]
        pages=max(1,(len(players)+4)//5)
        page=min(page,pages-1)
        visible=players[page*5:(page+1)*5]
        totals=f"Киллы {sum(p['kills'] for p in players)} · Урон {sum(p['damage'] for p in players):,} · Выплаты {result['total']:,} $"
        embed=card("ПРЕДПРОСМОТР ВЫПЛАТ" if summary else "РЕЗУЛЬТАТЫ ИГРОКОВ",
                   f"{OUTCOMES[self.outcome]} · Отметились {len(players)} · Страница {page+1}/{pages}\n"
                   f"{totals}\nПустые поля считаются нулём.")
        for player in visible:
            embed.add_field(name=player["name"][:150],inline=False,
                            value=f"Static ID: {player['static_id'] or 'нет'} · Киллы {player['kills']} · "
                                  f"Урон {player['damage']:,} · {player['amount']:,} $")
        view=SafeView(timeout=480)

        def turn(target,preview=summary):
            async def move(current):
                await self.check(current,revision)
                await self.show(current,target,summary=preview)
            return move

        if visible and not summary:
            select=discord.ui.Select(placeholder="Выбрать игрока", options=[
                discord.SelectOption(label=p["name"][:100],description=f"Static ID: {p['static_id'] or 'нет'}",
                                     value=str(p["member"])) for p in visible])
            async def edit(current):
                await self.check(current,revision)
                player=next(p for p in visible if str(p["member"])==select.values[0])
                await current.response.send_modal(CombatInput(self,player["member"],player,page))
            select.callback=edit
            view.add_item(select)
        if page:
            add_button(view,"‹ Назад",turn(page-1))
        if page+1<pages:
            add_button(view,"Далее ›",turn(page+1))
        if summary:
            async def finish(current):
                await self.check(current,revision)
                self.finished=True
                try:
                    await self.bot.call("complete_capt_results",guild,self.event,actor,self.outcome,self.entries,digest=result["digest"])
                except (ValueError,OSError):
                    self.finished=False
                    raise
                self.bot.dirty.add(self.event)
                await wizard_reply(current,"Капт завершён. Результаты сохранены, публичная карточка обновляется.",
                                   embed=card("КАПТ ЗАВЕРШЁН",f"{OUTCOMES[self.outcome]} · {totals}"))
            add_button(view,"Изменить",turn(page,False))
            add_button(view,"Подтвердить завершение",finish,discord.ButtonStyle.success)
        else:
            add_button(view,"Предпросмотр выплат",turn(page,True),discord.ButtonStyle.primary)
            async def outcome(current):
                await self.check(current,revision)
                self.finished=True
                row=await self.bot.checked_event(current,self.event,manage=True)
                await finish_menu(self.bot,current,row)
            add_button(view,"К выбору исхода",outcome)
        await wizard_reply(interaction,None,view,embed=embed)


class CaptEdit(SafeModal):
    def __init__(self,bot,event,action,revision,*,member=None,value=None,entry_revision=None, current_damage=None):
        titles = {"submit":"Указать киллы","correct":"Исправить киллы","rate":"Изменить ставку",
                  "reopen":"Возобновить приём","global_rate":"Вернуть глобальную ставку","unlock":"Открыть ввод игроку","outcome":"Подтвердить исторический исход"}
        super().__init__(title=titles[action])
        self.entry_revision = entry_revision
        self.bot,self.event,self.action,self.revision,self.member,self.value = bot,event,action,revision,member,value
        self.number = None
        self.reason = None
        self.damage = None
        if action in ("submit","correct","rate"):
            self.number = discord.ui.TextInput(label="Ставка за килл" if action=="rate" else "Киллы",max_length=10,
                                               default=str(value) if value is not None else None)
            self.add_item(self.number)
            if action in ("submit","correct","rate"):
                self.number.required = action=="rate"
                self.damage=discord.ui.TextInput(label="Ставка за 500 урона" if action=="rate" else "Урон",
                                                required=False,max_length=10,default=str(current_damage) if current_damage is not None else None)
                self.add_item(self.damage)
        if action != "submit":
            self.reason = discord.ui.TextInput(label="Причина (необязательно)", style=discord.TextStyle.paragraph,
                                               max_length=500,required=False)
            self.add_item(self.reason)

    async def on_submit(self, interaction):
        bot,event,action = self.bot,self.event,self.action
        await bot.checked_event(interaction,event,active_only=False)
        if action != "submit":
            config=await bot.call("registration",event)
            if config.get("rc5_event"):
                await capt_administrator(bot,interaction)
            elif action!="correct" or (await bot.checked_event(interaction,event,active_only=False))["organizer"]!=interaction.user.id:
                await reviewer(bot,interaction)
        elif interaction.user.bot or interaction.user.pending:
            raise ValueError("Действие доступно участнику сервера.")
        value = self.value
        if self.number:
            raw = self.number.value.strip()
            value=combat_number(raw,1_000_000_000 if action=="rate" else 1_000_000)
        reason = self.reason.value if self.reason else ""
        await interaction.response.defer(ephemeral=True,thinking=not getattr(
            getattr(getattr(interaction,"message",None),"flags",None),"ephemeral",False))
        if action == "outcome":
            await bot.call("finish_capt",interaction.guild_id,event,interaction.user.id,value,historical=True,reason=reason or "Исторический исход подтверждён")
        else:
            fields={}
            if self.damage:
                detail=await bot.call("capt_detail",interaction.guild_id,event)
                if detail["damage_rate"] is not None:
                    if action=="rate":
                        if self.damage.value.strip():
                            fields["damage_rate"]=combat_number(self.damage.value)
                    else:
                        fields["damage"]=combat_number(self.damage.value)
                elif self.damage.value.strip():
                    raise ValueError("Для исторического капта действует прежняя формула выплат.")
            await bot.call("capt_change",interaction.guild_id,event,interaction.user.id,action,expected=self.revision,
                           member=interaction.user.id if action=="submit" else self.member,value=value,reason=reason,
                           entry_revision=self.entry_revision,**fields)
        bot.dirty.add(event)
        if action == "submit":
            saved=await bot.call("capt_detail",interaction.guild_id,event)
            p=next(p for p in saved["players"] if p["member"]==interaction.user.id)
            await wizard_reply(interaction,None,embed=card("МОЙ РЕЗУЛЬТАТ",
                f"Киллы {p['kills']} · Урон {p['damage'] or 0} · Предварительно {p['amount']:,} $"))
        else:
            await wizard_reply(interaction,"Изменение сохранено.")


async def capt_target(bot,interaction,event,action,revision,owner,query="",page=0):
    from .payout_discord import InputForm
    if (interaction.guild_id,interaction.user.id)!=owner:
        raise ValueError("Откройте собственное меню.")
    event_row=await bot.checked_event(interaction,event,active_only=False)
    if action!="correct" or event_row["organizer"]!=interaction.user.id:
        await reviewer(bot,interaction)
    row=await bot.call("capt_detail",interaction.guild_id,event)
    if row["revision"]!=revision:
        raise ValueError("Капт изменился. Откройте проверку результатов снова.")
    players=[p for p in row["players"] if (action!="unlock" or p["locked"]) and
             query.casefold() in f"{p['name']} {p['historic_static']} {p['live_static']}".casefold()]
    pages=max(1,(len(players)+19)//20)
    page=max(0,min(page,pages-1))
    view=SafeView(timeout=160)
    if players:
        selection=discord.ui.Select(placeholder="Выберите участника",options=[
            discord.SelectOption(label=(p["name"] or "Имя не сохранено")[:100],value=str(p["member"]),
                description=f"Static ID {p['historic_static'] or p['live_static'] or 'не указан'} · "
                            f"Киллы: {p['kills'] if p['kills'] is not None else 'не указаны'}")
            for p in players[page*20:(page+1)*20]])
        async def choose(current):
            if (current.guild_id,current.user.id)!=owner:
                raise ValueError("Откройте собственное меню.")
            if action!="correct" or event_row["organizer"]!=current.user.id:
                await reviewer(bot,current)
            player=next(p for p in players if str(p["member"])==selection.values[0])
            await current.response.send_modal(CaptEdit(bot,event,action,revision,member=player["member"],value=player["kills"]))
        selection.callback=choose
        view.add_item(selection)
    def navigate(delta):
        async def turn(current):
            await capt_target(bot,current,event,action,revision,owner,query,page+delta)
        return turn
    if page:
        add_button(view,"‹",navigate(-1))
    if page+1<pages:
        add_button(view,"›",navigate(1))
    async def search(current):
        if (current.guild_id,current.user.id)!=owner:
            raise ValueError("Откройте собственное меню.")
        await reviewer(bot,current)
        async def apply(confirmed,term):
            await capt_target(bot,confirmed,event,action,revision,owner,"" if term=="*" else term)
        await current.response.send_modal(InputForm("Поиск участника",(("term","Ник или Static ID (* — все)",query or "*",60),),apply))
    async def back(current):
        if (current.guild_id,current.user.id)!=owner:
            raise ValueError("Откройте собственное меню.")
        await manage_results(bot,current,event)
    add_button(view,"Поиск",search)
    add_button(view,"К результатам",back)
    await wizard_reply(interaction,f"**Участники капта** · {len(players)} · {page+1}/{pages}",view)


async def manage_results(bot, interaction, event):
    await bot.checked_event(interaction,event,active_only=False)
    row = await bot.call("capt_detail",interaction.guild_id,event)
    if row.get("rc5_event"):
        await capt_administrator(bot,interaction)
    else:
        await reviewer(bot,interaction)
    if not row["outcome"]:
        return await finish_menu(bot,interaction,row,historical=True)
    owner = (interaction.guild_id,interaction.user.id)
    view = SafeView(timeout=180)

    def action(key):
        async def run(current):
            if owner != (current.guild_id,current.user.id):
                raise ValueError("Откройте собственное меню.")
            latest=await bot.checked_event(current,event,active_only=False)
            if row.get("rc5_event"):
                await capt_administrator(bot,current)
            elif key=="approve":
                await reviewer(bot,current)
                if await bot.tier(current)<2 and current.user.id!=await bot.system_owner_id():
                    raise ValueError("Утверждение доступно руководству.")
            elif key not in ("correct","close_intake") or latest["organizer"]!=current.user.id:
                await reviewer(bot,current)
            if key in ("correct","unlock"):
                await capt_target(bot,current,event,key,row["revision"],owner)
            elif key in ("rate","reopen","global_rate"):
                await current.response.send_modal(CaptEdit(bot,event,key,row["revision"],value=row["rate"]))
            else:
                await current.response.defer()
                await bot.call("capt_change",current.guild_id,event,current.user.id,key,expected=row["revision"])
                bot.queue_card(event)
                await manage_results(bot,current,event)
        return run
    if row["sheet_state"] == "paid":
        add_button(view,"Корректировка после оплаты",action("correct"))
    elif not row["sheet_state"]:
        add_button(view,"Исправить результат",action("correct"))
        if row["approved"]:
            if not row.get("rc5_event") or row["outcome"]=="win":
                add_button(view,"Возобновить приём",action("reopen"))
        elif row["rc4_review"] and not row["intake_closed"]:
            add_button(view,"Закрыть приём",action("close_intake"),discord.ButtonStyle.primary)
        else:
            if not row["rc4_review"]:
                add_button(view,"Открыть ввод игроку",action("unlock"))
            add_button(view,"Утвердить результат",action("approve"),discord.ButtonStyle.success)
        add_button(view,"Изменить ставку",action("rate"))
        if row["individual"]:
            add_button(view,"Вернуть глобальную ставку",action("global_rate"))
    elif row["sheet_state"] in ("approved","exported"):
        async def settlement(current):
            await finance_authorize(bot,current,*owner)
            await capt_finance_panel(bot,current,row["sheet_id"])
        add_button(view,"Ведомость выплат",settlement)

    async def view_players(current):
        from .discord_roster import roster
        await (capt_administrator(bot,current) if row.get("rc5_event") else reviewer(bot,current))
        await roster(bot,current,event,owner=owner)
    add_button(view,"Посмотреть результаты",view_players)

    if interaction.user.id==await bot.system_owner_id():
        async def remove(current):
            from .discord_roster import owner_check
            from .payout_discord import InputForm
            await owner_check(bot,current,owner)
            bound=await bot.call("capt_blocking_sheets",owner[0],[event])
            async def approve(submitted,reason):
                await owner_check(bot,submitted,owner)
                from .capt_results import reason_text
                reason_text(reason)
                await bot.call("trash_operation",owner[0],[event],owner[1],"delete",cancel_sheets=bound,reason=reason)
                await wizard_reply(submitted,"Капт удалён из истории. Финансовый снимок оплаченного капта сохранён.")
            caption="Отменить ведомости "+", ".join(map(str,bound))+" и удалить" if bound else "Удалить капт из истории"
            await current.response.send_modal(InputForm(caption[:45],(("reason",
                "Причина (связанный TXT станет недействительным)" if bound else "Причина удаления","",500),),approve))
        add_button(view,"Удалить из истории",remove,discord.ButtonStyle.danger)
    missing = sum(p["kills"] is None for p in row["players"])
    state="Утверждено" if row["approved"] else "Приём закрыт" if row["intake_closed"] else "Приём открыт"
    await wizard_reply(interaction,None,view,embed=card("РЕЗУЛЬТАТЫ КАПТА",
        f"{row['title']} · {OUTCOMES[row['outcome']]} · {state}\nСдали {len(row['players'])-missing}/{len(row['players'])}"))


class CaptView(SafeView):
    def __init__(self,bot,event,*,disabled=False):
        super().__init__(timeout=None)

        async def submit(interaction):
            await bot.checked_event(interaction,event,active_only=False)
            row = await bot.call("capt_detail",interaction.guild_id,event)
            player = next((p for p in row["players"] if p["member"]==interaction.user.id),None)
            if not player or player["locked"] or row["approved"] or row["intake_closed"] or not row["outcome"] or row["sheet_state"]:
                raise ValueError("Проверьте фактическую отметку и доступность приёма результатов.")
            await interaction.response.send_modal(CaptEdit(bot,event,"submit",row["revision"],value=player["kills"],entry_revision=player["entry_revision"],current_damage=player["damage"]))

        async def manage(interaction):
            await manage_results(bot,interaction,event)

        async def own(interaction):
            await bot.checked_event(interaction,event,active_only=False)
            row=await bot.call("capt_detail",interaction.guild_id,event)
            player=next((p for p in row["players"] if p["member"]==interaction.user.id),None)
            if not player:
                raise ValueError("Фактическая отметка не найдена.")
            text="Результат ещё не указан." if player["kills"] is None else (
                f"Киллы {player['kills']} · Урон {player['damage'] or 0} · {player['amount']:,} $")
            await wizard_reply(interaction,None,embed=card("МОЙ РЕЗУЛЬТАТ",text))

        add_button(self,"Внести результат",submit,discord.ButtonStyle.primary,custom_id=f"cramer:capt:{event}:kills")
        self.children[-1].disabled = disabled
        add_button(self,"Мой результат",own,custom_id=f"cramer:capt:{event}:own")
        add_button(self,"Управление",manage,custom_id=f"cramer:capt:{event}:manage")


class CaptFinanceForm(SafeModal,title="Дневные ведомости каптов"):
    date_or_sheet = discord.ui.TextInput(label="Дата ГГГГ-ММ-ДД или номер ведомости",max_length=20)
    event_ids = discord.ui.TextInput(label="Номера каптов через запятую",required=False,max_length=700)

    def __init__(self,bot):
        super().__init__()
        self.bot = bot

    async def on_submit(self,interaction):
        guild,actor=interaction.guild_id,interaction.user.id
        await finance_authorize(self.bot,interaction,guild,actor)
        raw=self.date_or_sheet.value.strip()
        if raw.isascii() and raw.isdecimal() and int(raw)<2**63:
            return await capt_finance_panel(self.bot,interaction,int(raw))
        ids=self.event_ids.value.replace(","," ").split()
        if not ids:
            return await capt_day_menu(self.bot,interaction,raw,guild,actor)
        if any(not value.isascii() or not value.isdecimal() or int(value)>=2**63 for value in ids):
            raise ValueError("Укажите числовые номера каптов.")
        await preview_day(self.bot,interaction,raw,guild,actor,[int(value) for value in ids])


async def capt_day_menu(bot,interaction,day,guild,actor,selected=frozenset(),page=0):
    from .payout_discord import InputForm
    await finance_authorize(bot,interaction,guild,actor)
    rows,sheets=await bot.call("capt_day",guild,day)
    view=SafeView(timeout=180)
    pages=max(1,(len(rows)+14)//15)
    page=max(0,min(page,pages-1))
    visible=rows[page*15:(page+1)*15]
    payable=[r for r in visible if r["approved"] and not r["legacy_paid"] and not r["sheet_state"]]
    if payable:
        pick=discord.ui.Select(placeholder="Выберите капты на странице",min_values=0,max_values=len(payable),
            options=[discord.SelectOption(label=r["title"][:100],value=str(r["id"]),
                    description=f"{OUTCOMES.get(r['outcome'],'Нет исхода')} · {r['rate']} $",default=r["id"] in selected)
                     for r in payable])
        async def selection(current):
            chosen=(selected-{r["id"] for r in payable})|{int(value) for value in pick.values}
            await capt_day_menu(bot,current,day,guild,actor,chosen,page)
        pick.callback=selection
        view.add_item(pick)
    def navigate(delta):
        async def turn(current):
            await capt_day_menu(bot,current,day,guild,actor,selected,page+delta)
        return turn
    if page:
        add_button(view,"‹",navigate(-1))
    if page+1<pages:
        add_button(view,"›",navigate(1))
    if selected:
        async def preview(current):
            await finance_authorize(bot,current,guild,actor)
            await preview_day(bot,current,day,guild,actor,sorted(selected))
        add_button(view,"Предпросмотр",preview,discord.ButtonStyle.success)
    if sheets:
        async def open_sheet(current):
            await finance_authorize(bot,current,guild,actor)
            async def opened(submitted,number):
                await finance_authorize(bot,submitted,guild,actor)
                if not number.isascii() or not number.isdecimal():
                    raise ValueError("Введите номер ведомости.")
                await capt_finance_panel(bot,submitted,int(number))
            await current.response.send_modal(InputForm("Открыть ведомость",(("number","Номер",str(sheets[0]["id"]),18),),opened))
        add_button(view,"Открыть ведомость",open_sheet)
    lines=[f"{r['title']} · <t:{r['starts']}:t> · {OUTCOMES.get(r['outcome'],'Без исхода')}"+
           (" · в ведомости" if r["sheet_id"] else "")
           for r in visible]
    summary=", ".join(f"<t:{r['stamp']}:t> {FINANCE_STATES[r['state']]}" for r in sheets[:8])
    await wizard_reply(interaction,f"**Капты за {day}** · {page+1}/{pages} · Выбрано {len(selected)}\n"+
                       ("\n".join(lines) or "Мероприятий нет.")+(f"\nВедомости: {summary}" if summary else ""),view)


async def preview_day(bot,interaction,day,guild,actor,events):
    from .control import ConfirmView
    result=await bot.call("capt_preview",guild,day,events)
    if result["problems"]:
        view=SafeView(timeout=180)
        async def refresh(current):
            await finance_authorize(bot,current,guild,actor)
            await current.response.defer(ephemeral=True,thinking=True)
            projects=await bot.call("capt_day",guild,day)
            identifiers={p["member"] for r in projects[0] if r["id"] in events for p in r["players"]}
            profiles=[]
            for identifier in identifiers:
                try:
                    profiles.append(await current.guild.fetch_member(identifier))
                except discord.NotFound:
                    continue
            await bot.update_member_profiles(current.guild,members=profiles)
            await preview_day(bot,current,day,guild,actor,events)
        async def back(current):
            await capt_day_menu(bot,current,day,guild,actor,frozenset(events))
        add_button(view,"Синхронизировать профили",refresh)
        add_button(view,"Назад",back)
        return await wizard_reply(interaction,"\n".join(result["problems"][:8]),view)
    async def confirm(current):
        await finance_authorize(bot,current,guild,actor)
        saved=await bot.call("capt_sheet_action",guild,actor,"draft",day=day,events=events,digest=result["digest"],
                             operation=f"discord-{interaction.id}")
        await capt_finance_panel(bot,current,saved["id"])
    preview=result["text"][:1300]
    await wizard_reply(interaction,f"К выплате: {result['total']:,} $. Создать черновик?\n"
                       f"```\n{preview}```",ConfirmView(actor,confirm,private_update=True))


FINANCE_STATES = {"draft":"Черновик","approved":"Утверждена","exported":"Экспортирована",
                  "paid":"Оплачена","cancelled":"Отменена"}


async def finance_authorize(bot,interaction,guild,actor):
    if (interaction.guild_id,interaction.user.id)!=(guild,actor):
        raise ValueError("Откройте собственную ведомость.")
    if not guild or interaction.guild is None or interaction.guild.id != guild:
        raise ValueError("Финансы доступны на сервере Discord.")
    await bot.require_guild(guild)
    try:
        member = await interaction.guild.fetch_member(actor)
    except discord.HTTPException:
        raise ValueError("Discord не подтвердил финансовую роль. Повторите позже.") from None
    config = (await bot.call("settings",guild)).get("finance",{})
    if not (set(config.get("roles",[]))-{guild}).intersection(role.id for role in member.roles):
        raise ValueError("У вас нет доступа к финансам. Финансовая роль Discord недоступна.")
    return config


class CaptSheetDecision(SafeModal,title="Подтверждение действия"):
    reason = discord.ui.TextInput(label="Основание или подтверждение перевода",max_length=500)

    def __init__(self,bot,guild,actor,sheet,action):
        super().__init__()
        self.context = bot,guild,actor,sheet,action

    async def on_submit(self, interaction):
        bot,guild,actor,sheet,action = self.context
        await finance_authorize(bot,interaction,guild,actor)
        saved = await bot.call("capt_sheet_action",guild,actor,action,sheet=sheet,reason=self.reason.value)
        await wizard_reply(interaction,f"Ведомость · {FINANCE_STATES[saved['state']]}.")


async def capt_finance_panel(bot,interaction,sheet):
    from .service_discord import send_private_file
    guild,actor = interaction.guild_id,interaction.user.id
    await finance_authorize(bot,interaction,guild,actor)
    saved = await bot.call("capt_sheet",guild,sheet)
    view = SafeView(timeout=180)
    def action(key):
        async def run(current):
            await finance_authorize(bot,current,guild,actor)
            if key in ("pay","cancel"):
                await current.response.send_modal(CaptSheetDecision(bot,guild,actor,sheet,key))
                return
            result = await bot.call("capt_sheet_action",guild,actor,key,sheet=sheet)
            if key=="export":
                await wizard_reply(current,"Повторный TXT. Не оплачивайте его повторно." if result["repeated"] else
                                   "TXT экспортирован. Перевод не выполнен.")
                await send_private_file(current,result["file_text"],f"capt-{sheet}.txt")
            else:
                await capt_finance_panel(bot,current,sheet)
        return run
    state = saved["state"]
    if state=="draft":
        add_button(view,"Утвердить ведомость",action("approve"),discord.ButtonStyle.success)
    if state in ("approved","exported","paid"):
        add_button(view,"Скачать TXT",action("export"))
    if state=="exported":
        add_button(view,"Подтвердить оплату",action("pay"),discord.ButtonStyle.danger)
    if state in ("draft","approved","exported"):
        add_button(view,"Отменить ведомость",action("cancel"))
    await wizard_reply(interaction,f"Ведомость · {FINANCE_STATES[state]} · {saved['snapshot']['total']:,} $. "
                       "Экспорт не переводит деньги.",view)
