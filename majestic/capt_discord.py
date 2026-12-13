"""Discord capture dialogs and fresh authorization for persistent components."""
import discord

from .capt_results import OUTCOMES
from .control import SafeModal, SafeView, add_button, reply, wizard_reply


async def reviewer(bot, interaction):
    if interaction.guild is None or interaction.user.bot or interaction.user.pending:
        raise ValueError("Действие доступно участнику сервера.")
    await bot.require_guild(interaction.guild_id)
    settings = await bot.call("settings", interaction.guild_id)
    roles = set(settings["capt_review_roles"]) - {interaction.guild_id}
    member = await interaction.guild.fetch_member(interaction.user.id)
    if not roles.intersection(role.id for role in member.roles) and member.id != await bot.system_owner_id():
        raise ValueError("Требуется настроенная роль проверки каптов.")


async def finish_menu(bot, interaction, event, *, historical=False):
    if historical:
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
            if historical:
                await reviewer(bot,current)
                await current.response.send_modal(CaptEdit(bot,event["id"],"outcome",0,value=outcome))
            else:
                row = await bot.checked_event(current,event["id"],manage=True)
                if not await bot.can_manage(current,row["organizer"]):
                    raise ValueError("Завершить капт может его коллер или руководство.")
                await bot.call("finish_capt",current.guild_id,event["id"],current.user.id,outcome)
                bot.dirty.add(event["id"])
                await wizard_reply(current,"Исход сохранён. Приём киллов открыт.")
        return run
    for outcome,title in OUTCOMES.items():
        add_button(view,title,choose(outcome),discord.ButtonStyle.success if outcome=="win" else discord.ButtonStyle.danger)
    await wizard_reply(interaction,"Выберите итог капта. Отмена не считается поражением.",view)


class CaptEdit(SafeModal):
    def __init__(self,bot,event,action,revision,*,member=None,value=None,entry_revision=None):
        titles = {"submit":"Указать киллы","correct":"Исправить киллы","rate":"Изменить ставку",
                  "reopen":"Возобновить приём","unlock":"Открыть ввод игроку","outcome":"Подтвердить исторический исход"}
        super().__init__(title=titles[action])
        self.entry_revision = entry_revision
        self.bot,self.event,self.action,self.revision,self.member,self.value = bot,event,action,revision,member,value
        self.number = None
        self.reason = None
        if action in ("submit","correct","rate"):
            self.number = discord.ui.TextInput(label="Ставка за килл" if action=="rate" else "Киллы",max_length=10,
                                               default=str(value) if value is not None else None)
            self.add_item(self.number)
        if action != "submit":
            self.reason = discord.ui.TextInput(label="Причина", style=discord.TextStyle.paragraph,max_length=500)
            self.add_item(self.reason)

    async def on_submit(self, interaction):
        bot,event,action = self.bot,self.event,self.action
        await bot.checked_event(interaction,event,active_only=False)
        if action != "submit":
            await reviewer(bot,interaction)
        elif interaction.user.bot or interaction.user.pending:
            raise ValueError("Действие доступно участнику сервера.")
        value = self.value
        if self.number:
            raw = self.number.value.strip()
            if not raw.isascii() or not raw.isdecimal():
                raise ValueError("Введите целое неотрицательное число.")
            value = int(raw)
        reason = self.reason.value if self.reason else ""
        if action == "outcome":
            await bot.call("finish_capt",interaction.guild_id,event,interaction.user.id,value,historical=True,reason=reason)
        else:
            await bot.call("capt_change",interaction.guild_id,event,interaction.user.id,action,expected=self.revision,
                           member=interaction.user.id if action=="submit" else self.member,value=value,reason=reason,
                           entry_revision=self.entry_revision)
        bot.dirty.add(event)
        if action == "submit":
            await bot.personal_status(interaction,event,"Киллы сохранены.")
        else:
            await wizard_reply(interaction,"Изменение сохранено.")


class CaptTarget(SafeModal,title="Выбрать игрока по Discord ID"):
    identifier = discord.ui.TextInput(label="Discord ID",max_length=20)

    def __init__(self,bot,event,action,revision):
        super().__init__()
        self.bot,self.event,self.action,self.revision = bot,event,action,revision

    async def on_submit(self, interaction):
        await reviewer(self.bot,interaction)
        row = await self.bot.call("capt_detail",interaction.guild_id,self.event)
        raw = self.identifier.value.strip()
        player = next((p for p in row["players"] if str(p["member"]) == raw),None)
        if not player or row["revision"] != self.revision:
            raise ValueError("Игрок недоступен или данные изменились. Откройте меню заново.")
        view = SafeView(timeout=120)
        owner = (interaction.guild_id,interaction.user.id)

        async def edit(current):
            if owner != (current.guild_id,current.user.id):
                raise ValueError("Откройте собственное меню.")
            await reviewer(self.bot,current)
            await current.response.send_modal(CaptEdit(self.bot,self.event,self.action,self.revision,
                                                       member=player["member"],value=player["kills"]))
        add_button(view,"Открыть форму",edit)
        await wizard_reply(interaction,f"Игрок: <@{player['member']}>.",view)


async def manage_results(bot, interaction, event):
    await reviewer(bot,interaction)
    row = await bot.call("capt_detail",interaction.guild_id,event)
    if not row["outcome"]:
        return await finish_menu(bot,interaction,row,historical=True)
    owner = (interaction.guild_id,interaction.user.id)
    view = SafeView(timeout=180)

    def action(key):
        async def run(current):
            if owner != (current.guild_id,current.user.id):
                raise ValueError("Откройте собственное меню.")
            await reviewer(bot,current)
            if key in ("correct","unlock"):
                await current.response.send_modal(CaptTarget(bot,event,key,row["revision"]))
            elif key in ("rate","reopen"):
                await current.response.send_modal(CaptEdit(bot,event,key,row["revision"],value=row["rate"]))
            else:
                await bot.call("capt_change",current.guild_id,event,current.user.id,key,expected=row["revision"])
                bot.dirty.add(event)
                await wizard_reply(current,"Результаты утверждены. Приём закрыт.")
        return run
    if row["sheet_state"] == "paid":
        add_button(view,"Корректировка после оплаты",action("correct"))
    elif not row["sheet_state"]:
        if row["approved"]:
            add_button(view,"Возобновить приём",action("reopen"))
        else:
            add_button(view,"Исправить киллы",action("correct"))
            add_button(view,"Открыть ввод игроку",action("unlock"))
            add_button(view,"Утвердить результаты",action("approve"),discord.ButtonStyle.success)
        add_button(view,"Изменить ставку",action("rate"))
    missing = sum(p["kills"] is None for p in row["players"])
    await wizard_reply(interaction,f"{OUTCOMES[row['outcome']]} · Не указали киллы: {missing}.",view)


class CaptView(SafeView):
    def __init__(self,bot,event,*,disabled=False):
        super().__init__(timeout=None)

        async def submit(interaction):
            await bot.checked_event(interaction,event,active_only=False)
            row = await bot.call("capt_detail",interaction.guild_id,event)
            player = next((p for p in row["players"] if p["member"]==interaction.user.id),None)
            if not player or player["locked"] or row["approved"] or not row["outcome"] or row["sheet_state"]:
                raise ValueError("Проверьте фактическую отметку и доступность приёма результатов.")
            await interaction.response.send_modal(CaptEdit(bot,event,"submit",row["revision"],value=player["kills"],entry_revision=player["entry_revision"]))

        async def manage(interaction):
            await manage_results(bot,interaction,event)

        add_button(self,"Указать киллы",submit,discord.ButtonStyle.primary,custom_id=f"cramer:capt:{event}:kills")
        self.children[-1].disabled = disabled
        add_button(self,"Управление результатами",manage,custom_id=f"cramer:capt:{event}:manage")


class CaptFinanceForm(SafeModal,title="Дневные ведомости каптов"):
    date_or_sheet = discord.ui.TextInput(label="Дата ГГГГ-ММ-ДД или номер ведомости",max_length=20)
    event_ids = discord.ui.TextInput(label="Номера каптов через запятую",required=False,max_length=700)

    def __init__(self,bot):
        super().__init__()
        self.bot = bot

    async def on_submit(self,interaction):
        from .service_discord import permission
        await permission(self.bot,interaction,"finance")
        guild,actor = interaction.guild_id,interaction.user.id
        raw = self.date_or_sheet.value.strip()
        if raw.isascii() and raw.isdecimal() and int(raw)<2**63:
            return await capt_finance_panel(self.bot,interaction,int(raw))
        ids = self.event_ids.value.replace(","," ").split()
        if not ids:
            rows,sheets = await self.bot.call("capt_day",guild,raw)
            lines = [f"№{row['id']} · {discord.utils.escape_markdown(row['title'][:60])} · "
                     f"{OUTCOMES.get(row['outcome'],'Нет исхода')}" for row in rows[:14]]
            lines.extend(f"Ведомость №{sheet['id']} · {FINANCE_STATES[sheet['state']]}" for sheet in sheets[:8])
            return await wizard_reply(interaction,"\n".join(lines)[:1750] or "За эту дату каптов нет.")
        if any(not value.isascii() or not value.isdecimal() or int(value)>=2**63 for value in ids):
            raise ValueError("Укажите числовые номера каптов.")
        events = [int(value) for value in ids]
        result = await self.bot.call("capt_preview",guild,raw,events)
        if result["problems"]:
            raise ValueError("\n".join(result["problems"][:6]))
        from .control import ConfirmView
        async def confirm(current):
            await finance_authorize(self.bot,current,guild,actor)
            saved = await self.bot.call("capt_sheet_action",guild,actor,"draft",day=raw,events=events,digest=result["digest"])
            await capt_finance_panel(self.bot,current,saved["id"])
        preview = result["text"]
        attachment_notice = "\nПолный файл доступен после утверждения ведомости." if len(preview)>1350 else ""
        await wizard_reply(interaction,f"К выплате: {result['total']:,} $. Создать черновик?\n"
                           f"```\n{preview[:1350]}```{attachment_notice}",ConfirmView(actor,confirm))


FINANCE_STATES = {"draft":"Черновик","approved":"Утверждена","exported":"Экспортирована",
                  "paid":"Оплачена","cancelled":"Отменена"}


async def finance_authorize(bot,interaction,guild,actor):
    if (interaction.guild_id,interaction.user.id)!=(guild,actor):
        raise ValueError("Откройте собственную ведомость.")
    from .service_discord import permission
    await permission(bot,interaction,"finance")
    member = await interaction.guild.fetch_member(actor)
    config = (await bot.call("settings",guild)).get("finance",{})
    if not (set(config.get("roles",[]))-{guild}).intersection(role.id for role in member.roles):
        raise ValueError("Финансовая роль Discord недоступна.")


class CaptSheetDecision(SafeModal,title="Подтверждение действия"):
    reason = discord.ui.TextInput(label="Основание или подтверждение перевода",max_length=500)

    def __init__(self,bot,guild,actor,sheet,action):
        super().__init__()
        self.context = bot,guild,actor,sheet,action

    async def on_submit(self, interaction):
        bot,guild,actor,sheet,action = self.context
        await finance_authorize(bot,interaction,guild,actor)
        saved = await bot.call("capt_sheet_action",guild,actor,action,sheet=sheet,reason=self.reason.value)
        await wizard_reply(interaction,f"Ведомость №{sheet} · {FINANCE_STATES[saved['state']]}.")


async def capt_finance_panel(bot,interaction,sheet):
    from .service_discord import send_private_file
    guild,actor = interaction.guild_id,interaction.user.id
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
    await wizard_reply(interaction,f"Ведомость №{sheet} · {FINANCE_STATES[state]} · {saved['snapshot']['total']:,} $. "
                       "Экспорт не переводит деньги.",view)
