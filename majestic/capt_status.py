"""Fresh, private capture controls. The public message has no marking actions."""
import time

import discord

from .control import SafeView, add_button, card, wizard_reply


def status_model(event,config,lineup,member,now,marked=None):
    base=[row for row in lineup if not row["reserved"]]
    reserve=[row for row in lineup if row["reserved"]]
    player=next((row for row in lineup if row["member"]==member),None)
    modern=config.get("rc4_finish_minutes") in (5,10)
    opening=event["starts"]-(300 if modern else config.get("check_before",15)*60)
    ending=config.get("auto_finish_due") if modern else None
    text=[]
    if event["state"]=="cancelled":
        return "Капт отменён",["Действия недоступны."],()
    if event["state"]=="completed":
        return "Капт завершён",["✅ Фактическая явка подтверждена" if player and player["present"]
                               else "Фактическая явка не подтверждена"],()
    registration=not config.get("closed") and (not config.get("closes") or now<config["closes"])
    if player is None:
        return "Ты не записан",[f"Свободных мест: {max(0,config['capacity']-len(base))}"],("join",) if registration else ()
    if player["reserved"]:
        if player["ready"]:
            return "🟢 Готов в резерве",["Ожидай свободного места. Готовность не считается явкой."],("leave",)
        position=next(i for i,row in enumerate(reserve,1) if row["member"]==member)
        return "Резерв",[f"Позиция в резерве: {position}","Подтверди готовность, чтобы занять освободившееся место."],("ready","leave")
    if player["present"]:
        if marked:
            text.append(f"Отметился <t:{marked}:t>")
        return "✅ Фактическая явка подтверждена",text,("leave",)
    if now<opening:
        return "Основной состав",[f"Отметки откроются <t:{opening}:t>."],("leave",)
    if ending and now>=ending:
        return "Окно отметок закрыто",["Отметиться больше нельзя."],("leave",)
    return "Основной состав",[f"Отметки до <t:{ending}:t>." if ending else f"Отметки открыты с <t:{opening}:t>."],("check","leave")


async def personal_capture(bot,interaction,number,*,owner=None,notice=None,action=None):
    from .discord_response import acknowledge, committed

    scope=(interaction.guild_id,interaction.user.id)
    if owner and scope!=owner:
        raise ValueError("Откройте собственную карточку.")
    flags=getattr(getattr(interaction,"message",None),"flags",None)
    await acknowledge(interaction,update=bool(getattr(flags,"ephemeral",False)))

    async def state():
        event=await bot.checked_event(interaction,number,active_only=False)
        if event["event_type"]!="capt":
            raise ValueError("Карточка капта недоступна.")
        config=await bot.call("registration",number)
        lineup=await bot.call("event_detail",number)
        stamp=await bot.call("capture_mark_time",scope[0],number,scope[1])
        return event,status_model(event,config,lineup,scope[1],int(time.time()),stamp)

    event,(title,text,actions)=await state()
    if action and action in actions:
        try:
            notice=await bot.player_action(interaction.guild,number,interaction.user,action)
            committed(interaction)
        except ValueError as error:
            notice=str(error)
        event,(title,text,actions)=await state()
    elif action:
        notice="Состав или окно отметок изменились. Показан актуальный статус."
    view=SafeView(timeout=600)
    for key,label,style in (("join","Записаться",discord.ButtonStyle.primary),("ready","Я готов",discord.ButtonStyle.success),
                            ("check","Отметиться",discord.ButtonStyle.success),("leave","Выйти",discord.ButtonStyle.danger)):
        if key in actions:
            async def select(current,key=key):
                await personal_capture(bot,current,number,owner=scope,action=key)
            add_button(view,label,select,style)
    caption=f"{discord.utils.escape_markdown(event['title'])} · <t:{event['starts']}:f>\n**{title}**"
    embed=card("Мой статус","\n".join([caption,*text,*([notice] if notice else [])]))
    if title.startswith(("✅","🟢")):
        embed.color=discord.Color(0x248046)
    await wizard_reply(interaction,None,view if actions else None,embed=embed)


def add_status_button(view,bot,number):
    async def status(interaction):
        await personal_capture(bot,interaction,number)
    add_button(view,"Мой статус",status,custom_id=f"cramer:capt-status:{number}")
