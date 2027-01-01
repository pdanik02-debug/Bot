"""Section panels use the same command handlers and authority as the existing bot."""

import discord


INBOX = {"discipline_new":"Подать обращение", "discipline_mine":"Мои обращения",
         "finance_new":"Сообщить о проблеме", "finance_mine":"Мои обращения по выплатам"}
ACTIONS = {
    **INBOX,
    "apply": "Подать заявку", "application_status": "Мои заявки", "rules": "Правила",
    "leave_new": "Оформить отпуск", "leave_mine": "Мои отпуска", "leave_cancel": "Отменить заявку",
    "event_join": "Записаться", "event_mine": "Мои записи",
    "promotion_info": "Мои требования", "promotion_status": "Мой статус", "promotion_apply": "Подать на рассмотрение",
    "cases": "Мои взыскания", "appeal": "Подать апелляцию", "cases_history": "История решений",
    "payments": "Моя ведомость", "payments_history": "История выплат",
}
SECTIONS = {
    "Заявки": ("Заявки на вступление", "Ознакомьтесь с правилами и заполните анкету.",
               ("apply", "application_status", "rules")),
    "Отпуска": ("Заявка на отпуск", "Выберите даты отпуска или проверьте решение по своей заявке.",
               ("leave_new", "leave_mine", "leave_cancel")),
    "Мероприятия": ("Мероприятия семьи", "Выберите сбор или капт. Отменить запись можно в «Моих записях».",
                   ("upcoming", "event_join", "event_mine")),
    "Повышения": ("Повышения и должности", "Проверьте требования к следующему рангу и статус заявки.",
                 ("promotion_info", "promotion_status", "promotion_apply")),
    "Дисциплина": ("Дисциплина и апелляции", "Откройте своё дело для просмотра материалов и обжалования решения.",
                  ("cases", "appeal", "cases_history", "discipline_new", "discipline_mine")),
    "Финансы": ("Мои начисления и выплаты", "Посмотрите начисления, ожидающие выплаты и историю расчётов.",
               ("payments", "payments_history", "finance_new", "finance_mine")),
}


def preset(name):
    title, description, actions = SECTIONS[name]
    return {"title": title, "description": description, "color": 0x6943D7,
            "buttons": [{"adapter": key, "label": ACTIONS[key] if key != "upcoming" else "Посмотреть события"}
                        for key in actions]}


async def invoke_section(bot, interaction, adapter, authorize):
    from .control import wizard_reply
    scope = interaction.guild_id, interaction.user.id
    if adapter in INBOX:
        from .request_discord import support_menu
        topic, mode = adapter.split("_")
        return await support_menu(bot,interaction,topic,authorize,mine=mode=="mine")
    if adapter in ("apply", "application_status", "rules"):
        from .service_discord import start_application, application_status
        if adapter == "apply":
            return await start_application(bot, interaction)
        if adapter == "application_status":
            return await application_status(bot, interaction)
        description = (await bot.call("settings", scope[0])).get("recruitment", {}).get("description")
        if not description:
            return await wizard_reply(interaction, "Условия набора ещё не заполнены в настройках рекрутинга.")
        return await wizard_reply(interaction, None, embed=discord.Embed(title="Условия набора", description=description))
    if adapter in ("leave_new", "leave_mine", "leave_cancel"):
        from .leave_discord import leave_menu
        return await leave_menu(bot, interaction, entry=adapter, authorize=authorize)
    if adapter in ("event_join", "event_mine"):
        return await event_picker(bot, interaction, scope, adapter == "event_mine", authorize)
    if adapter in ("promotion_status", "promotion_info", "promotion_apply"):
        from .personnel_discord import promotion_profile
        return await promotion_profile(bot, interaction, scope, status=adapter == "promotion_status",
                                       apply=adapter == "promotion_apply", authorize=authorize)
    if adapter in ("cases", "appeal", "cases_history"):
        from .discipline_discord import my_sanctions
        return await my_sanctions(bot, interaction, scope, history=adapter == "cases_history",
                                  appealing=adapter == "appeal")
    if adapter in ("payments", "payments_history"):
        from .personal_finance import show_payments
        return await show_payments(bot, interaction, *scope, mode="paid" if adapter == "payments_history" else "home")
    raise ValueError("Действие панели недоступно.")


async def event_picker(bot, interaction, scope, mine, authorize, page=0, notice=""):
    from .control import SafeView, add_button, wizard_reply, card

    async def verify(current):
        if (current.guild_id, current.user.id) != scope:
            raise ValueError("Откройте свой список мероприятий.")
        if authorize:
            await authorize(current)

    def visible(current, event):
        channel = current.guild.get_channel_or_thread(event["channel"])
        return channel is not None and channel.permissions_for(current.user).view_channel

    from .personnel_discord import acknowledge
    await acknowledge(interaction)
    rows = [event for event in await bot.call("panel_events", *scope, mine) if visible(interaction,event)]
    page = min(max(0, page), max(0, (len(rows) - 1) // 5))
    view = SafeView(timeout=300)
    lines = [notice] if notice else []
    for index, row in enumerate(rows[page*5:page*5+5]):
        kind = "Капт" if row["event_type"] == "capt" else "Сбор"
        title = discord.utils.escape_markdown(row["title"][:80])
        label = ("Резерв" if row["reserved"] else "Состав") if mine else f'{row["registered"]}/{row["capacity"]}'
        lines.append(f'**{index+1}. {kind} · {title}**\n<t:{row["starts"]}:f> · {label} · Организатор <@{row["organizer"]}>')

        async def choose(clicked, event=row):
            await verify(clicked)
            if not visible(clicked, event):
                raise ValueError("Нет доступа к каналу мероприятия.")
            confirm = SafeView(timeout=180)
            async def submit(current):
                await acknowledge(current)
                await verify(current)
                member = await current.guild.fetch_member(scope[1])
                if member.bot or member.pending or member.is_timed_out():
                    raise ValueError("Действие недоступно.")
                latest = await bot.call("panel_events", *scope, mine)
                target = next((item for item in latest if item["id"] == event["id"]), None)
                if not target or target["revision"] != event["revision"] or not visible(current,target):
                    return await event_picker(bot,current,scope,mine,authorize,page,"Список изменился. Проверьте данные.")
                result = await bot.player_action(current.guild, event["id"], member, "leave" if mine else "join")
                await event_picker(bot,current,scope,mine,authorize,page,result)

            async def back(current):
                await verify(current)
                await event_picker(bot,current,scope,mine,authorize,page)

            add_button(confirm, "Отменить запись" if mine else "Записаться", submit,
                       discord.ButtonStyle.danger if mine else discord.ButtonStyle.primary)
            add_button(confirm, "Назад", back)
            text = f'<t:{event["starts"]}:f> · {event["place"]}\n{event["description"]}'
            await wizard_reply(clicked, None, confirm, embed=card(event["title"], text))

        add_button(view, str(index + 1), choose, row=0)
    for caption, target in (("Назад",page-1),("Далее",page+1)):
        if 0 <= target*5 < len(rows):
            async def turn(current, position=target):
                await verify(current)
                await event_picker(bot,current,scope,mine,authorize,position)
            add_button(view,caption,turn,row=1)
    if not rows:
        lines.append("Активных записей нет." if mine else "Нет открытых мероприятий для записи.")
    await wizard_reply(interaction, None, view if rows else None,
                       embed=card("Мои записи" if mine else "Запись на мероприятие", "\n\n".join(lines)))
