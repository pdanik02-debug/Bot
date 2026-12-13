"""Private event rosters and permission-checked mobile administration."""
import discord

from .control import SafeView, SafeModal, ConfirmView, add_button, wizard_reply


def roster_identity(player):
    name=player.get("name") or ""
    if name==str(player["member"]):
        name=""
    name=discord.utils.escape_markdown(name.replace("\n"," ")[:42]) if name else "Имя не сохранено"
    static=player.get("static_id")
    return f"{name} | {static if static and static.isascii() and static.isdecimal() else 'Static ID не указан'}"


async def roster(bot,interaction,event,page=0,owner=None):
    scope=(interaction.guild_id,interaction.user.id)
    if owner and owner!=scope:
        raise ValueError("Откройте собственный список.")
    row=await bot.checked_event(interaction,event,active_only=False)
    players=[dict(p) for p in await bot.call("event_detail",event)]
    kills={}
    if row["event_type"]=="capt" and row["state"]=="completed":
        result=await bot.call("capt_detail",scope[0],event)
        kills={p["member"]:p["kills"] for p in result["players"]}
    pages=max(1,(len(players)+13)//14)
    page=max(0,min(page,pages-1))
    view=SafeView(timeout=180)
    def turn(delta):
        async def callback(current):
            await roster(bot,current,event,page+delta,scope)
        return callback
    if page:
        add_button(view,"Назад",turn(-1))
    if page+1<pages:
        add_button(view,"Далее",turn(1))
    details=[]
    for p in players[page*14:page*14+14]:
        member=p["member"]
        hints=(" 👑" if row["organizer"]==member else "")+(" 🟢" if p["ready"] else " ⚪")+(" ✅" if p["present"] else "")
        kill=(" · Киллы: "+str(kills[member]) if kills[member] is not None else " · Киллы не указаны") if member in kills else ""
        details.append(roster_identity(p)+hints+(" · Резерв" if p["reserved"] else "")+kill)
    await wizard_reply(interaction,f"**Состав мероприятия №{event}** · {page+1}/{pages}\n"+
                       ("\n".join(details) or "Список пуст."),view)


def add_roster_button(view,bot,event):
    async def open_roster(interaction):
        await roster(bot,interaction,event)
    add_button(view,"Состав",open_roster,custom_id=f"cramer:roster:{event}")


async def owner_check(bot,interaction,scope):
    if scope!=(interaction.guild_id,interaction.user.id):
        raise ValueError("Откройте собственное меню владельца.")
    await bot.require_guild(scope[0])
    await bot.require_owner(scope[1])


async def owner_menu(bot,interaction):
    from .payout_discord import InputForm, rate_form
    scope=(interaction.guild_id,interaction.user.id)
    await owner_check(bot,interaction,scope)
    view=SafeView(timeout=180)

    async def settings(current):
        await owner_check(bot,current,scope)
        original=(await bot.call("settings",scope[0])).get("finance",{})
        async def submit(confirmed,channel,roles):
            await owner_check(bot,confirmed,scope)
            from .service_discord import install_panel, private_channel
            try:
                identifier=int(channel)
                selected=[int(part) for part in roles.replace(","," ").split()]
            except ValueError:
                raise ValueError("Введите действительные ID канала и ролей.") from None
            guild=confirmed.guild
            fresh={role.id for role in await guild.fetch_roles()}-{guild.id}
            if not selected or not set(selected)<=fresh:
                raise ValueError("Укажите роли этого сервера. Роль @everyone недопустима.")
            channel=guild.get_channel(identifier)
            if not isinstance(channel,discord.TextChannel):
                raise ValueError("Укажите существующий текстовый канал.")
            private_channel(channel,guild,set(selected),"выплат")
            config=original|{"channel":identifier,"roles":list(dict.fromkeys(selected))}
            async with bot.event_lock(("service-settings",scope[0],"finance")):
                await bot.call("save_service_options",scope[0],"finance",config,scope[1],expected=original)
                await install_panel(bot,guild,"finance",options=config)
            await wizard_reply(confirmed,"Финансовая панель настроена и опубликована.")
        await current.response.send_modal(InputForm("Закрытая финансовая панель",(
            ("channel","Discord ID закрытого канала",str(original.get("channel","")),20),
            ("roles","ID финансовых ролей через пробел"," ".join(map(str,original.get("roles",[])))[:500],500)),submit))

    async def review_roles(current):
        await owner_check(bot,current,scope)
        config=await bot.call("settings",scope[0])
        async def submit(confirmed,roles):
            await owner_check(bot,confirmed,scope)
            try:
                values=sorted({int(part) for part in roles.replace(","," ").split()})
            except ValueError:
                raise ValueError("Введите числовые ID ролей или 0 для очистки.") from None
            if values==[0]:
                values=[]
            allowed={r.id for r in await confirmed.guild.fetch_roles()}-{scope[0]}
            if not set(values)<=allowed:
                raise ValueError("Одна из ролей недоступна на этом сервере.")
            await bot.call("update_settings",scope[0],capt_review_roles=values)
            await bot.call("audit",scope[0],None,scope[1],"Обновлены роли проверки каптов через Discord")
            await wizard_reply(confirmed,"Роли проверки обновлены.")
        await current.response.send_modal(InputForm("Роли проверки каптов",(
            ("roles","ID ролей через пробел (0 — очистить)"," ".join(map(str,config["capt_review_roles"])) or "0",500),),submit))

    async def family(current):
        await owner_check(bot,current,scope)
        await family_list(bot,current,scope)

    async def rate(current):
        await owner_check(bot,current,scope)
        await rate_form(bot,current)

    async def event_routes(current):
        await owner_check(bot,current,scope)
        config=await bot.call("settings",scope[0])
        def parse_ids(text):
            values=[int(item) for item in text.replace(","," ").split()]
            return [value for value in dict.fromkeys(values) if value]
        async def save(confirmed,public,capt,family,caller,lead):
            await owner_check(bot,confirmed,scope)
            from .desktop_actions import DesktopActions
            latest=await bot.call("settings",scope[0])
            if any(latest.get(key)!=config.get(key) for key in ("access","channels","family_roles")):
                raise ValueError("Настройки изменились. Откройте меню повторно.")
            try:
                revised=config["channels"]|{"public":int(public),"capt":int(capt)}
                roles={key:parse_ids(value) for key,value in (("family",family),("caller",caller),("lead",lead))}
            except ValueError:
                raise ValueError("Введите Discord ID. Для пустой привязки используйте 0.") from None
            roles.update(admin=config["access"].get("admin",[]),notify=config.get("notification_roles",[]),
                         capt_notify=config.get("capt_notification_roles",[]),
                         statistics=config.get("statistics_roles",[]))
            if any(not 0<=x<2**63 for x in (*revised.values(),*(id for ids in roles.values() for id in ids))):
                raise ValueError("Недопустимый Discord ID.")
            actor=DesktopActions()
            actor.bot=bot
            await confirmed.response.defer(ephemeral=True,thinking=True)
            result=await actor.apply_routes(confirmed.guild,confirmed.user,revised,roles)
            await wizard_reply(confirmed,"Каналы и роли сохранены. "+" ".join(result["warnings"]))
        def render_ids(values):
            return " ".join(map(str,values)) or "0"
        await current.response.send_modal(InputForm("Каналы и доступ",(
            ("public","ID канала обычных сборов",str(config["channels"].get("public",0)),20),
            ("capt","ID канала каптов",str(config["channels"].get("capt",0)),20),
            ("family","ID ролей семьи",render_ids(config.get("family_roles",[])),500),
            ("caller","ID ролей коллеров",render_ids(config["access"].get("caller",[])),500),
            ("lead","ID ролей руководства",render_ids(config["access"].get("lead",[])),500)),save))

    async def recruitment(current):
        await owner_check(bot,current,scope)
        original=(await bot.call("settings",scope[0])).get("recruitment",{})
        async def save(confirmed,public,review,reviewers,grants,voice):
            await owner_check(bot,confirmed,scope)
            from .channels import configured_text_channel
            from .desktop_actions import DesktopActions
            from .service_discord import review_channel, install_panel
            try:
                config=original|{"public":int(public),"review":int(review),
                    "recruiter_roles":[int(r) for r in reviewers.replace(","," ").split()],
                    "grant_roles":[int(r) for r in grants.replace(","," ").split()]}
                voice_id=int(voice)
            except ValueError:
                raise ValueError("Нужны действительные ID каналов и ролей Discord.") from None
            config["waiting_voice" if original.get("interview_voice_1") else "voice"]=voice_id
            if not isinstance(confirmed.guild.get_channel(voice_id),(discord.VoiceChannel,discord.StageChannel)):
                raise ValueError("Не найден голосовой канал ожидания.")
            actor=DesktopActions()
            actor.bot=bot
            await confirmed.response.defer(ephemeral=True,thinking=True)
            await configured_text_channel(bot,confirmed.guild,config["public"],"recruitment")
            await review_channel(bot,confirmed.guild,config)
            await actor.apply_service_options(confirmed.guild,confirmed.user,"recruitment",config,expected=original)
            await install_panel(bot,confirmed.guild,"recruitment",options=config)
            await wizard_reply(confirmed,"Настройки рекрутинга сохранены, панель опубликована.")
        await current.response.send_modal(InputForm("Настройки рекрутинга",(
            ("public","ID канала подачи",str(original.get("public","")),20),
            ("review","ID закрытого канала проверки",str(original.get("review","")),20),
            ("reviewers","ID ролей рекрутеров"," ".join(map(str,original.get("recruiter_roles",[]))),500),
            ("grants","ID ролей для принятого игрока"," ".join(map(str,original.get("grant_roles",[]))),500),
            ("voice","ID голосового канала ожидания",str(original.get("waiting_voice") or original.get("voice","")),20)),save))

    add_button(view,"Состав семьи",family)
    add_button(view,"Панель выплат",settings)
    add_button(view,"Роли проверки",review_roles)
    add_button(view,"Ставка каптов",rate)
    add_button(view,"Каналы и доступ",event_routes)
    add_button(view,"Рекрутинг",recruitment)
    await wizard_reply(interaction,"**Центр управления владельца**\n"
                       "/сбор · /капт · /управление · /статистика · /рекрутер",view)


async def family_list(bot,interaction,scope,page=0,query=""):
    from .payout_discord import InputForm
    await owner_check(bot,interaction,scope)
    rows=await bot.call("directory",scope[0])
    rows=[r for r in rows if query.casefold() in f"{r['nickname'] or r['name']} {r['static_id'] or ''}".casefold()]
    pages=max(1,(len(rows)+19)//20)
    page=max(0,min(page,pages-1))
    view=SafeView(timeout=180)
    if rows:
        select=discord.ui.Select(placeholder="Открыть участника",options=[
            discord.SelectOption(label=(r["nickname"] or r["name"] or "Без имени")[:100], value=str(r["member"]),
                description=f"Static ID {r['static_id'] or 'не указан'}") for r in rows[page*20:(page+1)*20]])
        async def choose(current):
            await family_member(bot,current,scope,int(select.values[0]))
        select.callback=choose
        view.add_item(select)
    def turn(delta):
        async def move(current):
            await family_list(bot,current,scope,page+delta,query)
        return move
    async def search(current):
        await owner_check(bot,current,scope)
        async def apply(submitted,term):
            await family_list(bot,submitted,scope,0,"" if term=="*" else term)
        await current.response.send_modal(InputForm("Поиск участника",(("term","Ник или Static ID (* — все)",query or "*",65),),apply))
    if page:
        add_button(view,"Назад",turn(-1))
    if page+1<pages:
        add_button(view,"Далее",turn(1))
    add_button(view,"Поиск",search)
    await wizard_reply(interaction,f"**Состав семьи** · {len(rows)} записей · {page+1}/{pages}",view)


async def family_member(bot,interaction,scope,member_id):
    from .payout_discord import InputForm
    await owner_check(bot,interaction,scope)
    rows=await bot.call("directory",scope[0],member=member_id)
    if not rows:
        raise ValueError("Участник не входит в состав семьи.")
    p=rows[0]
    view=SafeView(timeout=150)
    async def edit(current):
        await owner_check(bot,current,scope)
        async def apply(submitted,nick,static):
            await owner_check(bot,submitted,scope)
            await bot.call("save_family_identity",scope[0],member_id,scope[1],nick,static)
            await family_member(bot,submitted,scope,member_id)
        await current.response.send_modal(InputForm("Личное дело",(
            ("nick","Игровой ник",p["nickname"] or p["name"],80),
            ("static","Static ID",p["static_id"] or "",32)),apply))

    async def manage_roles(current):
        await owner_check(bot,current,scope)
        from .desktop_actions import DesktopActions
        guild=current.guild
        member=await guild.fetch_member(member_id)
        baseline={r.id for r in member.roles if r.is_assignable()}
        async def apply(submitted,role_id):
            await owner_check(bot,submitted,scope)
            sign=role_id[:1]
            number=role_id[1:]
            if sign not in "+-" or not number.isascii() or not number.isdecimal():
                raise ValueError("Используйте +ID для назначения или -ID для снятия.")
            role=guild.get_role(int(number))
            if not role or not role.is_assignable():
                raise ValueError("Эта роль недоступна боту.")
            target=baseline|{role.id} if sign=="+" else baseline-{role.id}
            async def execute(confirmed):
                await owner_check(bot,confirmed,scope)
                agent=DesktopActions()
                agent.bot=bot
                await agent.apply_family_roles(guild,confirmed.user,member_id,baseline,target)
                await wizard_reply(confirmed,"Изменение роли подтверждено Discord.")
            await wizard_reply(submitted,f"{'Назначить' if sign=='+' else 'Снять'} роль {role.name}?",
                               ConfirmView(scope[1],execute))
        await current.response.send_modal(InputForm("Роли участника",(("role_id","Роль: +Discord ID или -Discord ID","",22),),apply))

    async def back(current):
        await family_list(bot,current,scope)
    add_button(view,"Изменить личное дело",edit)
    add_button(view,"Назначить / снять роль",manage_roles)
    add_button(view,"К списку",back)
    await wizard_reply(interaction,f"**{roster_identity(dict(p)|{'name':p['nickname'] or p['name']})}** · {p['rank'] or 'Без ранга'}",view)
