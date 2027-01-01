"""Private leave operations and the guild's persistent entry card."""
import discord

from .control import QUIET, SafeView, add_button, card, wizard_reply
from .personnel_discord import Form, check_family, escaped
from .service_discord import upsert_message, validate_panel
from .channels import configured_text_channel


STATUS = {"pending": "На рассмотрении", "scheduled": "Запланирован", "active": "Активен",
          "completed": "Завершён", "rejected": "Отклонён", "cancelled": "Отменён"}


def scope(interaction):
    return interaction.guild_id, interaction.user.id


async def reviewer(bot, interaction, owner):
    if interaction.user.id != owner:
        raise ValueError("Откройте своё меню.")
    staff = getattr(bot, "staff_access_api", None)
    if not staff or not await staff.authorize(interaction.guild_id, owner):
        raise ValueError("Действие доступно руководству.")


async def leave_menu(bot, interaction, *, owner=None, entry=None, authorize=None):
    guild, actor = scope(interaction)
    if owner is not None and actor != owner:
        raise ValueError("Откройте своё меню.")
    await check_family(bot, interaction, (guild, actor), fresh=True)
    rows = await bot.call("leave_rows", guild, actor)
    view = SafeView(timeout=900)

    async def request(current):
        if scope(current) != (guild, actor):
            raise ValueError("Откройте своё меню.")

        async def submit(sent, first, last, reason):
            if authorize:
                await authorize(sent)
            await check_family(bot, sent, (guild, actor), fresh=True)
            await bot.call("leave_submit", guild, actor, first, last, reason)
            await leave_menu(bot, sent, owner=actor)

        await current.response.send_modal(Form("Заявка на отпуск", [
            ("Начало · ГГГГ-ММ-ДД", "", 10, True),
            ("Последний день · ГГГГ-ММ-ДД", "", 10, True),
            ("Причина", "", 400, True),
        ], submit))

    if entry == "leave_new":
        return await request(interaction)
    if entry == "leave_cancel":
        pending = [row for row in rows if row["status"] == "pending"]
        if not pending:
            return await wizard_reply(interaction,"Нет заявок, ожидающих решения.")
        for row in pending[:10]:
            async def cancel(current, item=row):
                if authorize:
                    await authorize(current)
                await check_family(bot, current, (guild, actor), fresh=True)
                await bot.call("leave_action", guild, item["id"], actor, "cancel", item["revision"])
                await leave_menu(bot, current, owner=actor)
            add_button(view, f"Отменить №{row['id']}", cancel, discord.ButtonStyle.danger)
        lines = [f"№{r['id']} · <t:{r['starts']}:d> — <t:{r['ends']-1}:d>" for r in pending[:10]]
        return await wizard_reply(interaction, "Подтвердите отмену заявки\n" + "\n".join(lines), view)
    add_button(view, "Подать заявку", request)

    current_row = next((row for row in rows if row["status"] in ("active", "scheduled", "pending")), None)
    if current_row:
        async def end(current):
            await check_family(bot, current, (guild, actor), fresh=True)
            action = "cancel" if current_row["status"] == "pending" else "finish"
            await bot.call("leave_action", guild, current_row["id"], actor, action, current_row["revision"])
            await leave_menu(bot, current, owner=actor)

        policy = await bot.call("leave_policy", guild)
        if current_row["status"] == "pending" or policy["early"]:
            add_button(view, "Отменить заявку" if current_row["status"] == "pending" else "Досрочно завершить", end)

        if current_row["status"] != "pending" and policy["extend"] and not policy["approval"]:
            async def extend(current):
                await check_family(bot, current, (guild, actor), fresh=True)

                async def submit(sent, last):
                    await check_family(bot, sent, (guild, actor), fresh=True)
                    await bot.call("leave_action", guild, current_row["id"], actor, "extend",
                                   current_row["revision"], end_date=last)
                    await leave_menu(bot, sent, owner=actor)

                await current.response.send_modal(Form("Продление отпуска", [("Последний день", "", 10, True)], submit))

            add_button(view, "Продлить", extend)

    staff = getattr(bot, "staff_access_api", None)
    if staff and await staff.authorize(guild, actor):
        add_button(view, "Заявки семьи", lambda current: review_leaves(bot, current, actor))
    content = "\n".join(f"№{row['id']} · {STATUS[row['status']]} · <t:{row['starts']}:d> — <t:{row['ends']-1}:d>"
                        for row in rows[:10])
    await wizard_reply(interaction, None, view, embed=card("МОЙ ОТПУСК", content or "Заявок пока нет."))


async def review_leaves(bot, interaction, actor):
    await reviewer(bot, interaction, actor)
    guild = interaction.guild_id
    rows = await bot.call("leave_rows", guild)
    view = SafeView(timeout=900)
    active = [row for row in rows if row["status"] in ("pending", "active", "scheduled")]
    for row in active[:10]:
        async def select(current, row=row):
            await leave_review(bot, current, actor, row)
        add_button(view, f"№{row['id']} · {STATUS[row['status']]}", select)
    await wizard_reply(interaction, None, view, embed=card("ОТПУСКА СЕМЬИ",
                       "Выберите заявку для просмотра." if active else "Действующих заявок нет."))


async def leave_review(bot, interaction, actor, row):
    await reviewer(bot, interaction, actor)
    guild = interaction.guild_id
    view = SafeView(timeout=900)

    async def decision(current, action):
        await reviewer(bot, current, actor)

        async def submit(sent, detail, last=None):
            await reviewer(bot, sent, actor)
            await bot.call("leave_action", guild, row["id"], actor, action, row["revision"],
                           detail, staff=True, end_date=last)
            await review_leaves(bot, sent, actor)

        fields = [("Причина решения", "", 400, True)]
        if action == "extend":
            fields.append(("Последний день · ГГГГ-ММ-ДД", "", 10, True))
        await current.response.send_modal(Form("Решение по отпуску", fields, submit))

    actions = (("Одобрить", "approve"), ("Отклонить", "reject")) if row["status"] == "pending" else (
        ("Продлить", "extend"), ("Досрочно завершить", "finish"))
    for title, action in actions:
        async def select(current, action=action):
            await decision(current, action)
        add_button(view, title, select)
    add_button(view, "Назад", lambda current: review_leaves(bot, current, actor))
    await wizard_reply(interaction, None, view, embed=card(f"ОТПУСК №{row['id']}",
        f"Участник: <@{row['member']}> · {STATUS[row['status']]}\n"
        f"<t:{row['starts']}:f> — <t:{row['ends']}:f>\nПричина: {escaped(row['reason'], 400)}"))


def leave_view(bot):
    view = SafeView(timeout=None)

    async def open_menu(interaction):
        await validate_panel(bot, interaction, "leave")
        await leave_menu(bot, interaction)

    add_button(view, "Мой отпуск", open_menu, custom_id="cramer:leave:open")
    return view


async def publish_leave(bot, guild, actor, number):
    await bot.require_owner(actor)
    await bot.require_guild(guild.id)
    channel = await configured_text_channel(bot, guild, number, "отпуска")
    marker = "cramer:leave:panel"
    embed = card("ОТПУСК", "Подайте заявку и следите за состоянием отпуска в личном меню.")
    embed.set_footer(text=marker)
    async with bot.event_lock(("service", guild.id, "leave")):
        existing = await bot.call("service_panel", guild.id, "leave")
        await upsert_message(bot, channel, embed, leave_view(bot), marker, existing,
                             lambda message: bot.call("service_panel", guild.id, "leave", channel.id, message))
        await bot.call("save_leave_policy", guild.id, actor, {"channel": channel.id})


async def notify_leave(bot, guild):
    if not (await bot.call("leave_policy", guild.id))["notify"]:
        return
    actions = {"approve": "Отпуск одобрен", "reject": "В отпуске отказано", "started": "Отпуск начался",
               "extend": "Отпуск продлён", "finish": "Отпуск завершён", "completed": "Отпуск завершён"}
    for event in await bot.call("leave_dm_pending", guild.id):
        if not await bot.call("leave_dm_transition", guild.id, event["id"], "pending", "uncertain"):
            continue
        try:
            member = await guild.fetch_member(event["member"])
            message = await member.send(embed=card(actions[event["action"]],
                f"Заявка №{event['request']} · <t:{event['stamp']}:f>\n"
                f"<t:{event['starts']}:d> — <t:{event['ends']-1}:d>\n{escaped(event['detail'], 400)}"),
                allowed_mentions=QUIET, nonce=f"leave:{event['id']}")
        except (discord.Forbidden, discord.NotFound):
            await bot.call("leave_dm_transition", guild.id, event["id"], "uncertain", "forbidden")
        except (discord.HTTPException, OSError):
            continue
        else:
            await bot.call("leave_dm_transition", guild.id, event["id"], "uncertain", "delivered", message.id)


async def validate_leave_role(bot, guild, number):
    roles = {role.id: role for role in await guild.fetch_roles()}
    role = roles.get(number)
    settings = await bot.call("settings", guild.id)
    staff = getattr(bot, "staff_access_api", None)
    protected = set(staff.roles.get(guild.id, ())) if staff else set()
    protected.update(settings.get("family_roles", []))
    for group in settings.get("access", {}).values():
        if isinstance(group, list):
            protected.update(group)
    for group in ("finance", "recruitment"):
        for value in settings.get(group, {}).values():
            if isinstance(value, list):
                protected.update(item for item in value if isinstance(item, int))
    for group in ("promotion", "discipline", "publication"):
        config = await bot.call("people_config", guild.id, group)
        protected.update(role_id for value in config.values() if isinstance(value, list)
                         for role_id in value if isinstance(role_id, int))
        if group == "promotion":
            protected.update(config.get("ranks", {}).values())
            protected.update(config.get(key) for key in ("family", "caller", "recruiter"))
    if (role is None or role.id == guild.id or role.id in protected or role.managed or role.permissions.value
            or not guild.me.guild_permissions.manage_roles or guild.me.top_role <= role):
        raise ValueError("Выберите отдельную управляемую роль отпуска без прав.")
    if any(channel.overwrites_for(role).pair()[0].value for channel in await guild.fetch_channels()
           if hasattr(channel, "overwrites_for")):
        raise ValueError("Роль отпуска не должна открывать дополнительные каналы или права.")
    return role


async def sync_leave_roles(bot, guild, now):
    desired = (await bot.call("leave_policy", guild.id))["role"]
    active, tracked = await bot.call("leave_role_state", guild.id, now)
    if not tracked and (not desired or not active):
        return
    async with bot.event_lock(("leave-roles", guild.id)):
        roles = {role.id: role for role in await guild.fetch_roles()}
        for member_id, role_id in sorted(tracked):
            if member_id in active and role_id == desired:
                continue
            role = roles.get(role_id)
            if role is None:
                await bot.call("leave_role_track", guild.id, member_id, role_id, False)
                continue
            try:
                member = await guild.fetch_member(member_id)
                if role in member.roles:
                    await member.remove_roles(role, reason="Cramer · отпуск завершён")
            except discord.NotFound:
                pass
            except (discord.HTTPException, OSError):
                continue
            await bot.call("leave_role_track", guild.id, member_id, role_id, False)
        if not desired or not active:
            return
        try:
            role = await validate_leave_role(bot, guild, desired)
        except (ValueError, discord.HTTPException, OSError):
            return
        for member_id in active:
            try:
                member = await guild.fetch_member(member_id)
                if role in member.roles or member.bot or member.pending:
                    continue
                await bot.call("leave_role_track", guild.id, member_id, role.id, True)
                await member.add_roles(role, reason="Cramer · отпуск")
            except (discord.HTTPException, OSError):
                continue
