"""Public family summary with private profile and ranking interactions."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import discord

from .control import SafeView, add_button, card, wizard_reply
from .workspace import percentage


async def period_bounds(bot,guild,days):
    settings=await bot.call("settings",guild)
    now=datetime.now(ZoneInfo(settings["zone"]))
    start=int((now-timedelta(days=days)).timestamp()) if days else 0
    return max(start,await bot.call("statistics_period",guild)),int(now.timestamp())


def week_bounds(now):
    monday=(now-timedelta(days=now.weekday())).replace(hour=0,minute=0,second=0,microsecond=0)
    return int(monday.timestamp()),int(now.timestamp())


async def statistics_embed(bot,guild):
    start,end=await period_bounds(bot,guild,7)
    summary=await bot.call("attendance_summary",guild,start,end)
    people=await bot.call("directory",guild)
    return card("СТАТИСТИКА",f"Состав семьи: {len(people)}\nЗа неделю · "
                f"МП {summary['regular']['events']} · Капты {summary['capt']['events']}")


def statistics_view(bot):
    view=SafeView(timeout=None)
    for action,caption in (("own","Моя статистика"),("member","Статистика игрока"),("rating","Рейтинг семьи")):
        async def open_section(interaction,action=action):
            from .service_discord import validate_panel
            await validate_panel(bot,interaction,"statistics")
            guild,actor=interaction.guild_id,interaction.user.id
            if action=="own":
                await profile(bot,interaction,guild,actor,actor)
            elif action=="rating":
                await rating(bot,interaction,guild,actor)
            else:
                await player_list(bot,interaction,guild,actor)
        add_button(view,caption,open_section,custom_id=f"cramer:statistics:{action}")
    return view


async def actions(bot,interaction,guild,actor,view):
    async def own(current):
        await profile(bot,current,guild,actor,actor)
    async def players(current):
        await player_list(bot,current,guild,actor)
    async def leaderboard(current):
        await rating(bot,current,guild,actor)
    for label,callback in (("Моя статистика",own),("Статистика игрока",players),("Рейтинг семьи",leaderboard)):
        add_button(view,label,callback)
    await wizard_reply(interaction,None,view,embed=await statistics_embed(bot,guild))


async def check(bot,interaction,guild,actor,*,lead=False):
    if (interaction.guild_id,interaction.user.id)!=(guild,actor):
        raise ValueError("Откройте собственное меню.")
    await bot.require_guild(guild)
    if lead and await bot.tier(interaction)<2:
        raise ValueError("Выбор другого игрока доступен руководству.")


def periods(view,callback):
    for days,label in ((7,"7 дней"),(30,"30 дней"),(0,"Весь период")):
        async def select(current,days=days):
            await callback(current,days)
        add_button(view,label,select)


async def profile(bot,interaction,guild,actor,member,days=7,*,hub=False):
    await check(bot,interaction,guild,actor,lead=actor!=member)
    users=await bot.call("directory",guild,member=member)
    if not users:
        raise ValueError("Игрок не найден в составе семьи.")
    user=users[0]
    start,end=await period_bounds(bot,guild,days)
    visits=await bot.call("attendance_summary",guild,start,end,member=member)
    battle=await bot.call("capt_statistics",guild,start,end,member=member)
    pair=list(visits.values())
    eligible=sum(item["eligible"] for item in pair)
    attended=sum(item["attended"] for item in pair)
    text=(f"{user['nickname'] or user['name']} · {user['static_id'] or 'без Static ID'} · {user['rank']}\n"
          f"МП {visits['regular']['visits']} · Капты {visits['capt']['visits']} · "
          f"Явка {percentage(attended/eligible if eligible else None)}\n"
          f"Победы {battle['win']} · Поражения {battle['loss']} · "
          f"Киллы {battle['kills']} · Урон {battle['damage'] if battle['damage_records'] else 'нет данных'}")
    if actor==member:
        text+=f"\nФактически оплачено {battle['paid']:,} $"
    else:
        finance=(await bot.call("settings",guild)).get("finance",{})
        if {r.id for r in interaction.user.roles}.intersection(finance.get("roles",[])):
            from .capt_discord import finance_authorize
            try:
                await finance_authorize(bot,interaction,guild,actor)
            except ValueError:
                pass
            else:
                text+=f"\nФактически оплачено {battle['paid']:,} $"
    view=SafeView(timeout=1800)
    periods(view,lambda current,n:profile(bot,current,guild,actor,member,n,hub=hub))
    async def back(current):
        await check(bot,current,guild,actor)
        if hub:
            from .family_hub import hub_private
            return await hub_private(bot,current,guild,actor)
        await actions(bot,current,guild,actor,SafeView(timeout=1800))
    add_button(view,"Назад",back)
    await wizard_reply(interaction,None,view,embed=card("ПРОФИЛЬ ИГРОКА",text))


async def player_list(bot,interaction,guild,actor,page=0):
    await check(bot,interaction,guild,actor,lead=True)
    users=await bot.call("directory",guild)
    view=SafeView(timeout=1800)
    batch=users[page*20:(page+1)*20]
    if batch:
        select=discord.ui.Select(placeholder="Участник семьи",options=[
            discord.SelectOption(label=f"{p['nickname'] or p['name']} · {p['static_id'] or 'без Static ID'}"[:100],
                                 value=str(p["member"])) for p in batch])
        async def callback(current):
            await profile(bot,current,guild,actor,int(select.values[0]))
        select.callback=callback
        view.add_item(select)
    def move(target):
        async def go(current):
            await player_list(bot,current,guild,actor,target)
        return go
    if page:
        add_button(view,"‹",move(page-1))
    if len(users)>(page+1)*20:
        add_button(view,"›",move(page+1))
    async def back(current):
        await check(bot,current,guild,actor)
        await actions(bot,current,guild,actor,SafeView(timeout=1800))
    add_button(view,"Назад",back)
    await wizard_reply(interaction,None,view,embed=card("СТАТИСТИКА ИГРОКА","Выберите участника семьи."))


async def rating(bot,interaction,guild,actor,days=7,metric="visits",*,hub=False):
    await check(bot,interaction,guild,actor)
    start,end=await period_bounds(bot,guild,days)
    rows=await bot.call("family_rating",guild,start,end,metric)
    view=SafeView(timeout=1800)
    for name,label in (("visits","Активность"),("kills","Киллы"),("damage","Урон")):
        async def change(current,name=name):
            await rating(bot,current,guild,actor,days,name,hub=hub)
        add_button(view,label,change)
    periods(view,lambda current,n:rating(bot,current,guild,actor,n,metric,hub=hub))
    async def back(current):
        await check(bot,current,guild,actor)
        if hub:
            from .family_hub import hub_private
            return await hub_private(bot,current,guild,actor)
        await actions(bot,current,guild,actor,SafeView(timeout=1800))
    add_button(view,"Назад",back)
    lines="\n".join(f"{discord.utils.escape_markdown(row['nickname'])} · {row['score']:,}" for row in rows)
    await wizard_reply(interaction,None,view,embed=card("РЕЙТИНГ СЕМЬИ",lines or "Данных пока нет."))

async def refresh_statistics(bot,guild):
    saved=await bot.call("service_panel",guild.id,"statistics")
    if not saved:
        return
    embed=await statistics_embed(bot,guild.id)
    identity=(saved["message"],embed.description)
    if bot.stats_labels.get(guild.id)==identity:
        return
    channel=await bot.channel(saved["channel"])
    if not isinstance(channel,discord.TextChannel) or channel.guild.id!=guild.id:
        raise ValueError("Канал статистики недоступен.")
    try:
        await channel.get_partial_message(saved["message"]).edit(embed=embed,view=statistics_view(bot))
    except discord.NotFound:
        pass
    bot.stats_labels[guild.id]=identity
