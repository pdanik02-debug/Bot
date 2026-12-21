"""Ephemeral participant view of confirmed and outstanding payouts."""
from datetime import datetime
from zoneinfo import ZoneInfo

import discord

from .control import SafeView, add_button, wizard_reply
from .family_hub import kills_text

FILTERS={"pending":"🟡 Не выплачено","paid":"🟢 Выплачено","all":"📋 Вся история","home":"🔄 Обновить"}
PAGE_SIZE=5


def money(amount):
    return f"{amount:,} $".replace(","," ")


def payment_lines(rows,zone):
    lines=[]
    for row in rows:
        day=datetime.fromtimestamp(row["stamp"],zone).strftime("%d.%m.%Y")
        detail="Выплачено" if row["paid"] else (
            kills_text(row["detail"]) if isinstance(row["detail"],int) and row["detail"] else
            discord.utils.escape_markdown(str(row["detail"]))[:75])
        if row.get("invalid"):
            detail="Аннулировано"
        elif row.get("ledger_state") in ("approved","exported"):
            detail=f"В ведомости · {detail}" if detail else "В ведомости · ждёт подтверждения"
        suffix=f" • {detail}" if detail else ""
        lines.append(f"**{row['title']}** — **{money(row['amount'])}**\n{day}{suffix}")
    return "\n".join(lines) or "Нет выплат."


async def show_payments(bot,interaction,guild,member,*,mode="home",page=0):
    if (interaction.guild_id,interaction.user.id)!=(guild,member):
        raise ValueError("Откройте собственный финансовый кабинет.")
    await bot.require_guild(guild)
    person=next((row for row in await bot.call("directory",guild,member=member) if row["member"]==member),None)
    if not person:
        raise ValueError("Профиль отсутствует в составе семьи.")
    items=await bot.call("personal_finances",guild,member)
    pending=[row for row in items if not row["paid"] and not row.get("invalid")]
    paid=[row for row in items if row["paid"] and not row.get("invalid")]
    pending_total=sum(row["amount"] for row in pending)
    paid_total=sum(row["amount"] for row in paid)
    zone=ZoneInfo((await bot.call("settings",guild))["zone"])
    nickname=discord.utils.escape_markdown(person["nickname"] or person["name"])
    embed=discord.Embed(title="CRAMER | МОИ ВЫПЛАТЫ",
                        description=f"{nickname} | {person['static_id'] or '—'}\nВся доступная история",colour=0xb51e38)
    embed.add_field(name="🟡 Ожидает выплаты",value=f"**{money(pending_total)}**")
    embed.add_field(name="🟢 Выплачено",value=f"**{money(paid_total)}**")
    embed.add_field(name="Всего заработано",value=money(pending_total+paid_total),inline=False)
    if mode=="home":
        embed.add_field(name="🟡 Ожидают выплаты",value=payment_lines(pending[:2],zone),inline=False)
        embed.add_field(name="🟢 Последние выплаты",value=payment_lines(paid[:2],zone),inline=False)
        pages=1
    else:
        selected={"pending":pending,"paid":paid,"all":items}[mode]
        pages=max(1,(len(selected)+PAGE_SIZE-1)//PAGE_SIZE)
        page=max(0,min(page,pages-1))
        title=FILTERS[mode]+(f" · {page+1}/{pages}" if pages>1 else "")
        embed.add_field(name=title,value=payment_lines(selected[page*PAGE_SIZE:(page+1)*PAGE_SIZE],zone),inline=False)
    embed.set_footer(text="CRAMER FAMILY • Личный финансовый кабинет")
    view=SafeView(timeout=900)
    def navigation(target,index=0):
        async def open_view(current):
            await show_payments(bot,current,guild,member,mode=target,page=index)
        return open_view
    async def back(current):
        if (current.guild_id,current.user.id)!=(guild,member):
            raise ValueError("Откройте собственный финансовый кабинет.")
        from .family_hub import hub_private
        await hub_private(bot,current,guild,member)

    for target,caption in FILTERS.items():
        add_button(view,caption,navigation(target))
    if page:
        add_button(view,"‹ Назад",navigation(mode,page-1),row=1)
    if page+1<pages:
        add_button(view,"Далее ›",navigation(mode,page+1),row=1)
    add_button(view,"Назад",back if mode=="home" else navigation("home"),row=1)
    await wizard_reply(interaction,None,view,embed=embed)
