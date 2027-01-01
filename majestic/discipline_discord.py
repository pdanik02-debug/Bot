"""Private discipline panels and resource-transfer workflows."""
from io import BytesIO
from uuid import uuid4

import discord

from .control import QUIET, SafeView, add_button, wizard_reply
from .personnel import clean_text, sanction_terms
from .personnel_discord import (Form, acknowledge, assert_person, authorized, check_family, checked_channel, embed,
    escaped, is_family, roles_of, search_form, show_button)

CASE_STATUS = {"active": "Активно", "removed": "Снято руководством", "expired": "Истекло",
               "fulfilled": "Снято после подтверждённой передачи"}
CLAIM_STATUS = {"pending": "На проверке", "approved": "Подтверждено", "rejected": "Отклонено", "closed": "Закрыто"}


def case_text(case):
    terms = case["terms"]
    text = (f"**{terms['title']}** · {CASE_STATUS[case['state']]}\n"
            f"Причина: {escaped(case['reason'], 400)}\n"
            f"Выдано: <t:{case['stamp']}:d> · До: " + (f"<t:{case['ends']}:d>" if case["ends"] else "Бессрочно"))
    if terms["early"]:
        text += f"\nПодтверждено: {case['confirmed']}/{terms['amount']} · {escaped(terms['resource'], 80)}"
    if case["state"] == "active" and terms["blocks"]:
        text += "\nБлокирует повышение"
    return text


def add_picker(view, placeholder, rows, label, callback, *, row=0):
    if not rows:
        return
    select = discord.ui.Select(placeholder=placeholder, row=row, options=[
        discord.SelectOption(label=label(item)[:100], value=str(index)) for index, item in enumerate(rows)])

    async def choose(current):
        await callback(current, rows[int(select.values[0])])

    select.callback = choose
    view.add_item(select)


def paging(view, offset, more, action, *, row=1):
    async def earlier(current):
        await action(current, max(0, offset - 8))

    async def later(current):
        await action(current, offset + 8)

    if offset:
        show_button(view, "Предыдущая", earlier, row=row)
    if more:
        show_button(view, "Далее", later, row=row)


def decimal_entry(text, label):
    if not text.isascii() or not text.isdecimal() or len(text) > 10:
        raise ValueError(f"{label} · введите целое неотрицательное число.")
    return int(text)


async def my_sanctions(bot, interaction, scope, *, history=False, offset=0, appealing=False):
    await check_family(bot, interaction, scope)
    await bot.call("sanctions_expire", scope[0])
    records = await bot.call("sanctions", *scope, active=not history, offset=offset)
    view = SafeView(timeout=900)

    async def select(current, record):
        await personal_sanction(bot, current, scope, record["id"], history, offset)

    async def change(current):
        await my_sanctions(bot, current, scope, history=not history)

    async def back(current):
        from .personnel_discord import personal_profile
        await personal_profile(bot, current, scope)

    async def turn(current, position):
        await my_sanctions(bot, current, scope, history=history, offset=position, appealing=appealing)

    add_picker(view, "Выбрать дело для апелляции" if appealing else "Открыть взыскание", records[:8], lambda row: f"{row['terms']['title']} · {CASE_STATUS[row['state']]}", select)
    paging(view, offset, len(records)>8, turn)
    show_button(view, "Активные" if history else "История", change, row=2)
    show_button(view, "Назад", back, row=2)
    description = f"Страница {offset//8+1}\n" + "\n".join(
        f"• {row['terms']['title']} · {CASE_STATUS[row['state']]} · <t:{row['stamp']}:d>" for row in records[:8])
    if not records:
        description = "История пуста." if history else "Активных взысканий нет."
    if appealing and records:
        description = "Откройте дело. Если доступно обжалование, выберите подачу апелляции.\n" + description
    await wizard_reply(interaction, None, view, embed=embed("МОИ ВЗЫСКАНИЯ", description))


async def personal_sanction(bot, interaction, scope, number, history, offset):
    await check_family(bot, interaction, scope)
    await bot.call("sanctions_expire", scope[0])
    case = await bot.call("sanction", scope[0], number)
    if case["member"] != scope[1]:
        raise ValueError("Взыскание принадлежит другому участнику.")
    config = await bot.call("people_config", scope[0], "discipline")
    claims = await bot.call("sanction_claims", scope[0], sanction=number)
    view = SafeView(timeout=900)

    async def claim(clicked, kind):
        assert_person(clicked, scope)

        async def submit(current, note, value="", evidence=None):
            await check_family(bot, current, scope, fresh=True)
            count = decimal_entry(value, "Количество") if kind == "transfer" else 0
            await bot.call("sanction_claim", scope[0], number, scope[1], kind, count, note, evidence=evidence)
            await personal_sanction(bot, current, scope, number, history, offset)

        fields = [("Комментарий" if kind == "transfer" else "Причина апелляции", "", 550, kind == "appeal")]
        if kind == "transfer":
            remaining=case["terms"]["amount"]-case["confirmed"]
            fields.insert(0,("Количество", "", 10, True))
            upload = discord.ui.FileUpload(min_values=1, max_values=1)

            async def reordered(current, value, note):
                from .evidence import MAX_BYTES
                await check_family(bot, current, scope, fresh=True)
                if len(upload.values) != 1:
                    raise ValueError("Прикрепите скриншот передачи.")
                attachment = upload.values[0]
                if attachment.size > MAX_BYTES or attachment.content_type not in ("image/png", "image/jpeg"):
                    raise ValueError("Прикрепите скриншот PNG или JPEG до 4 МБ.")
                await current.response.defer(ephemeral=True)
                await submit(current, note, value, await attachment.read())
            remaining=f"Осталось подтвердить: {remaining} · {case['terms']['resource']}"
            modal=Form("Передал ресурсы",fields,reordered)
            modal.inputs[0].placeholder=remaining[:100]
            modal.add_item(discord.ui.Label(text="Скриншот передачи на склад", component=upload))
        else:
            modal=Form("Обжалование взыскания",fields,submit)
        await clicked.response.send_modal(modal)

    async def transfer(current):
        await claim(current, "transfer")

    async def appeal(current):
        await claim(current, "appeal")

    async def back(current):
        await my_sanctions(bot, current, scope, history=history, offset=offset)

    if config["enabled"] and case["state"] == "active":
        if case["terms"]["early"]:
            show_button(view, "Передал ресурсы", transfer, primary=True)
        if config["appeals"] and not any(row["kind"] == "appeal" and row["state"] == "pending" for row in claims):
            show_button(view, "Обжаловать", appeal)
    async def archive(current):
        await my_sanctions(bot,current,scope,history=True)

    show_button(view, "История", archive)
    show_button(view, "Назад", back)
    content = case_text(case) + f"\nОтветственный: <@{case['actor']}>"
    if case["decision"]:
        content += f"\nРешение: {escaped(case['decision'], 350)}"
    for row in claims[:5]:
        label = "Апелляция" if row["kind"] == "appeal" else f"Передача · {row['amount']}"
        content += f"\n{label} · {CLAIM_STATUS[row['state']]}"
        if row["decision"]:
            content += " · " + escaped(row["decision"], 160)
    await wizard_reply(interaction, None, view, embed=embed("МОИ ВЗЫСКАНИЯ", content))


async def staff_access(bot, interaction, scope, right=None):
    assert_person(interaction, scope)
    contexts = ("panel", "review") if right in (None, "verify", "appeal") else ("panel",)
    if right is None:
        settings = await bot.call("people_config", scope[0], "discipline")
        if not settings["enabled"]:
            raise ValueError("Функция отключена в настройках этого сервера.")
        actor = await interaction.guild.fetch_member(scope[1])
        right = next((key for key in ("issue", "remove", "verify", "appeal")
                      if roles_of(actor).intersection(settings[key])), None)
        if right is None:
            raise ValueError("У вас нет доступа к закрытой панели.")
    actor, config = await authorized(bot, interaction.guild, scope[1], "discipline", right,
                                    context=(interaction.channel_id, contexts))
    await checked_channel(interaction.guild, interaction.channel_id, closed=True)
    return actor, config



def persistent_discipline_view(bot):
    from .service_discord import validate_panel

    async def open_panel(interaction):
        await validate_panel(bot, interaction, "discipline")
        await discipline_panel(bot, interaction, (interaction.guild_id, interaction.user.id))

    view = SafeView(timeout=None)
    add_button(view, "Открыть дисциплину", open_panel, custom_id="cramer:discipline:open")
    return view


async def discipline_panel(bot, interaction, scope, *, mode="active", member=None, offset=0):
    actor, config = await staff_access(bot, interaction, scope)
    await bot.call("sanctions_expire", scope[0])
    view = SafeView(timeout=900)

    async def active(current):
        await discipline_panel(bot, current, scope, member=member)

    async def history(current):
        await discipline_panel(bot, current, scope, mode="history", member=member)

    async def search(current):
        assert_person(current, scope)

        async def apply(submitted, query):
            await discipline_targets(bot, submitted, scope, query, mode="view")

        await search_form(current, apply)

    async def issue(current):
        await discipline_targets(bot, current, scope, "", mode="issue")

    async def review(current):
        await discipline_panel(bot, current, scope, mode="claims", member=member)

    async def turn(current, position):
        await discipline_panel(bot, current, scope, mode=mode, member=member, offset=position)

    if mode == "claims":
        kinds=[kind for kind,right in (("transfer","verify"),("appeal","appeal"))
               if roles_of(actor).intersection(config[right])]
        records = await bot.call("sanction_claims", scope[0], pending=True, offset=offset, kinds=kinds)

        async def select(current, record):
            await review_claim(bot, current, scope, record)

        add_picker(view, "Открыть отчёт", records[:8],
                   lambda row: "Апелляция" if row["kind"] == "appeal" else f"Передача · {row['amount']}", select)
        lines = [("Апелляция" if row["kind"] == "appeal" else f"Передача · {row['amount']}") +
                 f" · <@{row['member']}>" for row in records[:8]]
    else:
        records = await bot.call("sanctions", scope[0], member, active=mode == "active", offset=offset)

        async def select(current, record):
            await staff_case(bot, current, scope, record["id"])

        add_picker(view, "Открыть взыскание", records[:8], lambda row: row["terms"]["title"], select)
        lines = [f"<@{row['member']}> · {row['terms']['title']} · {CASE_STATUS[row['state']]}" for row in records[:8]]
    paging(view, offset, len(records)>8, turn)
    for title, callback, row in (("Активные", active, 2), ("Проверить передачу", review, 2), ("История", history, 2),
                                 ("Поиск", search, 3), ("Выдать взыскание", issue, 3)):
        show_button(view, title, callback, row=row, primary=title=="Выдать взыскание")
    heading = {"active": "Активные", "history": "История", "claims": "Ожидают проверки"}[mode]
    counts=await bot.call("discipline_counts",scope[0],member)
    card=embed("ДИСЦИПЛИНА",f"<@{member}>" if member else "")
    card.add_field(name="Активные",value=str(counts["active"]))
    card.add_field(name="На проверке",value=str(counts["pending"]))
    card.add_field(name="Участники с активными взысканиями" if mode=="active" else heading,
                   value="\n".join(lines) or "Записей пока нет.",inline=False)
    await wizard_reply(interaction,None,view,embed=card)


async def discipline_targets(bot, interaction, scope, query, *, mode, page=0):
    from .personnel_discord import family_pages, guild_roster
    await staff_access(bot, interaction, scope, "issue" if mode == "issue" else None)
    await acknowledge(interaction)
    rows, config, complete = await guild_roster(bot, interaction.guild)
    _, count, page, pages, entries = family_pages(rows, query, config, page, 15)
    view = SafeView(timeout=900)

    async def choose(current, row):
        if mode == "issue":
            await issue_form(bot, current, scope, row["member"])
        else:
            await discipline_panel(bot, current, scope, member=row["member"])

    async def search(current):
        assert_person(current, scope)

        async def apply(submitted, value):
            await discipline_targets(bot, submitted, scope, value, mode=mode)

        await search_form(current, apply, query)

    async def move(current, next_page):
        await discipline_targets(bot, current, scope, query, mode=mode, page=next_page)

    async def back(current):
        await discipline_panel(bot, current, scope)

    add_picker(view, "Выбрать участника", entries, lambda row: row["name"], choose)
    if page:
        show_button(view, "Предыдущая", lambda current: move(current, page-1), row=1)
    if page + 1 < pages:
        show_button(view, "Далее", lambda current: move(current, page+1), row=1)
    show_button(view, "Поиск", search, row=1)
    show_button(view, "Назад", back, row=1)
    description = f"Найдено: {count} · Страница {page+1}/{pages}"
    if not complete:
        description += "\nDiscord не предоставил полный список."
    await wizard_reply(interaction, None, view, embed=embed("ВЫБРАТЬ УЧАСТНИКА", description))


async def issue_target(bot, interaction, scope, member):
    actor, config = await staff_access(bot, interaction, scope, "issue")
    guild = interaction.guild
    target = await guild.fetch_member(member)
    promotion = await bot.call("people_config", guild.id, "promotion")
    if (target.bot or target.pending or target.id == actor.id or target.id == guild.owner_id
            or target.guild_permissions.administrator
            or actor.id != guild.owner_id and target.top_role >= actor.top_role
            or not is_family(target, guild.id, await bot.call("settings", guild.id), promotion)):
        raise ValueError("Участник недоступен для взыскания.")
    return config, target


async def issue_form(bot, interaction, scope, member):
    config, target = await issue_target(bot, interaction, scope, member)
    view = SafeView(timeout=900)

    async def pick(clicked, index):
        config, target = await issue_target(bot, clicked, scope, member)
        sample = config["templates"][index]

        async def preview(current, reason, days, resource, amount, flags):
            assert_person(current, scope)
            latest, _ = await issue_target(bot, current, scope, member)
            if latest["revision"] != config["revision"]:
                raise ValueError("Шаблоны изменились. Откройте форму заново.")
            terms = sanction_terms(dict(days=decimal_entry(days, "Срок"), resource=resource,
                amount=decimal_entry(amount, "Количество"), early="досрочно" in flags.casefold().split(),
                blocks="блокирует" in flags.casefold().split()), sample)
            reason = clean_text(reason, 650, "Причина")
            decision = SafeView(timeout=900)
            operation = uuid4().hex

            async def save(confirmed):
                await issue_target(bot, confirmed, scope, member)
                async with bot.event_lock(("personnel", scope[0], member)):
                    number = await bot.call("sanction_issue", scope[0], scope[1], member, index,
                                            reason, terms, config["revision"], operation=operation)
                await staff_case(bot, confirmed, scope, number)

            async def back(confirmed):
                await issue_form(bot, confirmed, scope, member)

            show_button(decision, "Подтвердить выдачу", save, primary=True)
            show_button(decision, "Отмена", back)
            await wizard_reply(current, None, decision, embed=embed("ПРЕДПРОСМОТР ВЗЫСКАНИЯ",
                f"<@{member}> · **{terms['title']}**\n{escaped(reason)}\n"
                + (f"Срок: {terms['days']} дн." if terms["days"] else "Бессрочно")
                + (f"\nДосрочно: {terms['amount']} · {escaped(terms['resource'])}" if terms["early"] else "")
                + ("\nБлокирует повышение" if terms["blocks"] else "")))

        await clicked.response.send_modal(Form("Выдать взыскание", [
            ("Причина", "", 650, True), ("Срок в днях (0 — бессрочно)", str(sample["days"]), 4, True),
            ("Игровой ресурс", sample["resource"], 80, True), ("Количество", str(sample["amount"]), 10, True),
            ("Условия: досрочно блокирует", " ".join(key for enabled, key in (
                (sample["early"], "досрочно"), (sample["blocks"], "блокирует")) if enabled), 20, False)], preview))

    async def back(current):
        await discipline_targets(bot, current, scope, "", mode="issue")

    add_picker(view, "Вид взыскания", list(range(3)), lambda index: config["templates"][index]["title"], pick)
    show_button(view, "Назад", back, row=1)
    await wizard_reply(interaction, None, view, embed=embed("ВЫДАТЬ ВЗЫСКАНИЕ", f"Участник: {escaped(target.display_name)}"))


async def staff_case(bot, interaction, scope, number):
    actor, config = await staff_access(bot, interaction, scope)
    case = await bot.call("sanction", scope[0], number)
    view = SafeView(timeout=900)

    async def back(current):
        await discipline_panel(bot, current, scope)

    async def remove(clicked):
        await staff_access(bot, clicked, scope, "remove")

        async def submit(current, detail):
            await staff_access(bot, current, scope, "remove")
            async with bot.event_lock(("personnel", scope[0], case["member"])):
                await bot.call("sanction_remove", scope[0], number, scope[1], detail)
            await staff_case(bot, current, scope, number)

        await clicked.response.send_modal(Form("Снять взыскание", [("Причина снятия", "", 550, True)], submit))

    if case["state"] == "active" and roles_of(actor).intersection(config["remove"]):
        show_button(view, "Снять взыскание", remove, primary=True)
    show_button(view, "Назад", back)
    notification = await bot.call("discipline_dm_status", scope[0], number)
    caption = {"pending": "В очереди", "uncertain": "Доставка не подтверждена",
               "delivered": "Доставлено", "forbidden": "ЛС недоступны"}
    await wizard_reply(interaction, None, view, embed=embed("ВЗЫСКАНИЕ", f"<@{case['member']}>\n" + case_text(case) +
                       (f"\nРешение: {escaped(case['decision'])}" if case["decision"] else "")
                       + (f"\nУведомление: {caption[notification['state']]}" if notification else "")))


async def review_claim(bot, interaction, scope, record):
    right = "appeal" if record["kind"] == "appeal" else "verify"
    await staff_access(bot, interaction, scope, right)
    case = await bot.call("sanction", scope[0], record["sanction"])
    view = SafeView(timeout=900)

    async def decide(clicked, approve, adjust=False):
        await staff_access(bot, clicked, scope, right)

        async def submit(current, reason, count=""):
            await staff_access(bot, current, scope, right)
            amount = decimal_entry(count, "Количество") if adjust else None
            async with bot.event_lock(("personnel", scope[0], case["member"])):
                await bot.call("sanction_review", scope[0], record["id"], scope[1], approve, reason, amount=amount)
            await discipline_panel(bot, current, scope, mode="claims")

        if approve and not adjust and right == "verify":
            return await submit(clicked, "")
        fields = [("Причина решения", "", 550, True)]
        if adjust:
            fields.append(("Подтверждённое количество", str(record["amount"]), 10, True))
        await clicked.response.send_modal(Form("Решение по отчёту", fields, submit))

    async def back(current):
        await discipline_panel(bot, current, scope, mode="claims")

    show_button(view, "Подтвердить", lambda current: decide(current, True), primary=True)
    if right == "verify":
        show_button(view, "Уточнить количество", lambda current: decide(current, True, adjust=True))
    show_button(view, "Отклонить", lambda current: decide(current, False))
    show_button(view, "Назад", back)
    evidence = await bot.call("sanction_evidence", scope[0], record["id"]) if right == "verify" else None
    file = discord.File(BytesIO(evidence), filename="proof.png") if evidence else None
    await wizard_reply(interaction, None, view, file=file, embed=embed("ПРОВЕРКА ПЕРЕДАЧИ" if right == "verify" else "АПЕЛЛЯЦИЯ",
        f"<@{case['member']}>\n{case_text(case)}\n" + (f"Отчёт: {record['amount']}\n" if right == "verify" else "")
        + escaped(record["note"], 550)
        + ("\nАрхивная запись без скриншота." if right == "verify" and not evidence else "")))


async def deliver_discipline_notifications(bot, guild):
    for number in await bot.call("discipline_dm_pending", guild.id):
        case = await bot.call("sanction", guild.id, number)
        if not await bot.call("discipline_dm_claim", guild.id, number):
            continue
        try:
            member = await guild.fetch_member(case["member"])
            view = None
            panel = await bot.call("service_panel", guild.id, "family_hub")
            if panel and panel["message"]:
                view = discord.ui.View()
                view.add_item(discord.ui.Button(label="Открыть Family Hub",
                    url=f"https://discord.com/channels/{guild.id}/{panel['channel']}/{panel['message']}"))
            text = f"{case_text(case)}\nОтветственный: <@{case['actor']}>"
            message = await member.send(embed=embed("ВЫДАНО ВЗЫСКАНИЕ", text), view=view,
                                        allowed_mentions=QUIET, nonce=f"sanction:{number}")
        except (discord.Forbidden, discord.NotFound):
            await bot.call("discipline_dm_record", guild.id, number, "forbidden")
        except (discord.HTTPException, OSError):
            # Delivery may have succeeded before the connection failed.
            continue
        else:
            await bot.call("discipline_dm_record", guild.id, number, "delivered", message.id)
