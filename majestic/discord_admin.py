"""Private Discord administration using native components and fresh authorization."""
from datetime import datetime, timezone
from uuid import uuid4

import discord

from .control import SafeModal, SafeView, add_button, card, wizard_reply
from .discord_response import acknowledge, committed

ROUTES=(("membership_log","Логи входов и выходов"),("public","Панель подачи заявок"),
        ("review","Активные заявки"),("recruitment_log","Логи рекрутинга"))


async def authorize(bot,interaction,scope,*,owner=False):
    if (interaction.guild_id,interaction.user.id)!=scope:
        raise ValueError("Откройте собственное меню администрирования.")
    await bot.require_guild(scope[0])
    if owner:
        await bot.require_owner(scope[1])
    elif await bot.tier(interaction)<3:
        raise ValueError("Настройки доступны администраторам Cramer.")


async def settings_menu(bot,interaction):
    scope=(interaction.guild_id,interaction.user.id)
    await authorize(bot,interaction,scope)
    view=SafeView(timeout=600)
    async def channels(current):
        await channels_menu(bot,current,scope)
    async def data(current):
        await data_menu(bot,current,scope)
    add_button(view,"Каналы и права",channels,discord.ButtonStyle.primary)
    add_button(view,"Управление данными",data)
    await wizard_reply(interaction,None,view,embed=card("Настройки","Каналы Discord и управление данными."))


async def channels_menu(bot,interaction,scope):
    from .channels import configured_text_channel
    from .service_discord import install_panel, private_channel
    await authorize(bot,interaction,scope)
    settings=await bot.call("settings",scope[0])
    config=settings.get("recruitment",{})
    existing=await bot.call("discord_routes",scope[0])
    original={key:config.get(key,0) for key in ("public","review")}
    values={key:existing.get(key,original.get(key,0)) for key,_ in ROUTES}
    async def verify(current):
        await authorize(bot,current,scope)
        if values["membership_log"] and not bot.intents.members:
            raise ValueError("Для журнала входов включите Server Members Intent.")
        selected=[value for value in values.values() if value]
        if len(selected)!=len(set(selected)):
            raise ValueError("Выберите отдельные каналы для панели, очереди и журналов.")
        settings=await bot.call("settings",scope[0])
        config=settings.get("recruitment",{})
        access=set(config.get("recruiter_roles",[])+config.get("lead_roles",[])+settings["access"].get("lead",[]))
        for key,caption in ROUTES:
            if not values[key]:
                continue
            channel=await configured_text_channel(bot,current.guild,values[key],caption)
            if key in ("review","recruitment_log"):
                private_channel(channel,current.guild,access,caption)
            if key=="review" and not channel.permissions_for(current.guild.me).attach_files:
                raise ValueError("В очереди заявок боту нужно право прикреплять файлы.")

    view=SafeView(timeout=900)
    async def draw(current,note=""):
        embed=card("Каналы и права","Пустой выбор отключает маршрут."+("\n"+note if note else ""))
        for key,caption in ROUTES:
            embed.add_field(name=caption,value=f"<#{values[key]}>" if values[key] else "Не используется",inline=False)
        await wizard_reply(current,None,view,embed=embed)
    def choose(key,picker):
        async def selected(current):
            await authorize(bot,current,scope)
            identifier=picker.values[0].id if picker.values else 0
            channel=current.guild.get_channel(identifier)
            if identifier and not isinstance(channel,discord.TextChannel):
                raise ValueError("Выберите текстовый канал этого сервера.")
            values[key]=identifier
            picker.default_values=[channel] if channel else []
            await draw(current)
        return selected
    for key,caption in ROUTES:
        channel=interaction.guild.get_channel(values[key])
        picker=discord.ui.ChannelSelect(placeholder=caption,min_values=0,max_values=1,
                    channel_types=[discord.ChannelType.text],default_values=[channel] if channel else [])
        picker.callback=choose(key,picker)
        view.add_item(picker)

    async def check(current):
        await acknowledge(current,update=True)
        await verify(current)
        await draw(current,"Права проверены.")

    async def save(current):
        await acknowledge(current,update=True)
        await verify(current)
        routes={key:values[key] for key in ("membership_log","recruitment_log")}
        await bot.call("save_discord_routes",*scope,[existing,original],routes,{key:values[key] for key in original})
        committed(current)
        await channels_menu(bot,current,scope)

    async def back(current):
        await authorize(bot,current,scope)
        await settings_menu(bot,current)

    async def publish(current):
        await authorize(bot,current,scope)
        await acknowledge(current,update=True)
        await install_panel(bot,current.guild,"recruitment")
        committed(current)
        await draw(current,"Панель подачи заявок опубликована.")

    add_button(view,"Проверить права",check)
    add_button(view,"Сохранить",save,discord.ButtonStyle.primary)
    add_button(view,"Назад",back)
    if original["public"] and original["review"]:
        add_button(view,"Опубликовать панель",publish)
    await draw(interaction)


async def data_menu(bot,interaction,scope):
    await authorize(bot,interaction,scope,owner=True)
    embed=card("Управление данными","")
    embed.add_field(name="Статистика",value="Точечная очистка и полный сброс статистики доступны в Windows.")
    embed.add_field(name="История мероприятий",value="Удаление завершённых и отменённых мероприятий с сохранением выплат.")
    embed.add_field(name="История выплат",value="Закрытая история или очистка с отдельным подтверждением аннулирования.")
    view=SafeView(timeout=900)
    add_button(view,"История мероприятий",lambda current:history_menu(bot,current,scope))
    add_button(view,"Очистить историю выплат",lambda current:finance_modes(bot,current,scope),discord.ButtonStyle.danger)
    add_button(view,"Назад",lambda current:settings_menu(bot,current))
    await wizard_reply(interaction,None,view,embed=embed)


async def history_menu(bot,interaction,scope,page=0):
    await authorize(bot,interaction,scope,owner=True)
    rows=[row for row in await bot.call("event_cards",scope[0],history=True) if row["state"]!="active"]
    rows.reverse()
    view=SafeView(timeout=900)
    if visible:=rows[page*20:(page+1)*20]:
        picker=discord.ui.Select(placeholder="Выбрать завершённое мероприятие",options=[
            discord.SelectOption(label=row["title"][:100],value=str(row["id"]),
                description=datetime.fromtimestamp(row["starts"],timezone.utc).strftime("%d.%m.%Y %H:%M UTC")) for row in visible])
        async def selected(current):
            await deletion_menu(bot,current,scope,int(picker.values[0]))
        picker.callback=selected
        view.add_item(picker)
    if page:
        add_button(view,"‹",lambda current:history_menu(bot,current,scope,page-1))
    if (page+1)*20<len(rows):
        add_button(view,"›",lambda current:history_menu(bot,current,scope,page+1))
    add_button(view,"Назад",lambda current:data_menu(bot,current,scope))
    await wizard_reply(interaction,None,view,embed=card("История мероприятий",
                        "Выберите мероприятие." if rows else "Нет завершённых мероприятий"))


async def deletion_menu(bot,interaction,scope,event):
    await authorize(bot,interaction,scope,owner=True)
    original=await bot.call("event_deletion_preview",scope[0],event)
    view=SafeView(timeout=600)
    async def remove(current):
        await authorize(bot,current,scope,owner=True)
        await acknowledge(current,update=True)
        await bot.call("trash_operation",scope[0],[event],scope[1],"delete",expected=original)
        committed(current)
        await history_menu(bot,current,scope)
    add_button(view,"Удалить, сохранить долг",remove,discord.ButtonStyle.danger)
    add_button(view,"Отмена",lambda current:history_menu(bot,current,scope))
    text=f"**{discord.utils.escape_markdown(original['title'])}**"
    if original["amount"]:
        text+=f"\nНеоплаченные обязательства: {original['amount']:,} $"
    if original["unpriced"]:
        text+="\nЕсть неоплаченные обязательства без рассчитанной суммы."
    text+="\nМероприятие исчезнет из рабочих списков. Финансовые обязательства сохранятся."
    await wizard_reply(interaction,None,view,embed=card("Удалить мероприятие?",text))


async def finance_modes(bot,interaction,scope):
    await authorize(bot,interaction,scope,owner=True)
    view=SafeView(timeout=900)
    add_button(view,"Закрытая история",lambda current:finance_confirmation(bot,current,scope,"closed"))
    add_button(view,"Полная очистка",lambda current:finance_confirmation(bot,current,scope,"full"),discord.ButtonStyle.danger)
    add_button(view,"Назад",lambda current:data_menu(bot,current,scope))
    embed=card("Очистить историю выплат","Активные мероприятия, заявки, настройки и обычная статистика сохраняются.")
    embed.add_field(name="Закрытая история",value="Неоплаченные и зарезервированные обязательства сохраняются.",inline=False)
    embed.add_field(name="Полная очистка финансов",value="Требуется отдельное согласие на аннулирование старых обязательств.",inline=False)
    await wizard_reply(interaction,None,view,embed=embed)


async def finance_confirmation(bot,interaction,scope,mode):
    await authorize(bot,interaction,scope,owner=True)
    plan=await bot.call("finance_cleanup_plan",scope[0],mode)
    receipt=uuid4().hex
    view=SafeView(timeout=600)
    verified=False
    names={"closed":"Закрытая история","reserved":"Резерв / экспорт","due":"Неоплаченные обязательства",
           "draft":"Черновики"}

    async def draw(current):
        embed=card("Подтвердить очистку выплат","Полная очистка финансов" if mode=="full" else "Закрытая история")
        for key,caption in names.items():
            value=plan["categories"].get(key,{"count":0,"amount":0,"unknown":0})
            unknown=f" · без рассчитанной суммы: {value['unknown']}" if value["unknown"] else ""
            embed.add_field(name=caption,value=f"{value['count']} · {value['amount']:,} $"+unknown,inline=False)
        embed.add_field(name="Резервная копия",value="✓ Проверена" if verified else "Ожидает проверки",inline=False)
        final.disabled=not verified
        prepare_button.disabled=verified or not plan["count"]
        await wizard_reply(current,None,view,embed=embed)

    async def backup(current):
        nonlocal verified
        await authorize(bot,current,scope,owner=True)
        await acknowledge(current,update=True)
        await bot.call("prepare_finance_cleanup",*scope,mode,receipt,plan["digest"])
        verified=True
        await draw(current)

    async def confirm(current):
        await authorize(bot,current,scope,owner=True)
        if not verified:
            raise ValueError("Сначала проверьте резервную копию.")
        await current.response.send_modal(FinanceCleanupModal(bot,scope,mode,receipt,plan["digest"]))

    prepare_button=add_button(view,"Проверить резервную копию",backup)
    final=add_button(view,"Очистить",confirm,discord.ButtonStyle.danger)
    add_button(view,"Отмена",lambda current:finance_modes(bot,current,scope))
    await draw(interaction)


class FinanceCleanupModal(SafeModal,title="Подтверждение очистки"):
    def __init__(self,bot,scope,mode,receipt,digest):
        super().__init__()
        self.bot,self.scope,self.mode,self.receipt,self.digest=bot,scope,mode,receipt,digest
        self.phrase=discord.ui.TextInput(placeholder="ОЧИСТИТЬ ВЫПЛАТЫ",max_length=25)
        self.add_item(discord.ui.Label(text="Введите фразу подтверждения",component=self.phrase))
        self.renounce=discord.ui.Checkbox()
        if mode=="full":
            self.add_item(discord.ui.Label(text="Понимаю, что долг будет аннулирован",component=self.renounce))

    async def on_submit(self,interaction):
        await authorize(self.bot,interaction,self.scope,owner=True)
        await acknowledge(interaction,update=True)
        result=await self.bot.call("apply_finance_cleanup",*self.scope,self.mode,self.receipt,self.digest,self.phrase.value,
                                   renounce=bool(self.renounce.value))
        committed(interaction)
        await wizard_reply(interaction,None,embed=card("Финансовая история обновлена",
            f"Записей исключено: {result['count']}. Обновление связанных панелей поставлено в очередь."))
