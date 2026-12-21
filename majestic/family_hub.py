"""One public Discord summary per server with private member actions."""
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import discord

from .control import SafeView, add_button, card, wizard_reply


def events_text(rows):
    return "\n".join(f"**{discord.utils.escape_markdown(row['title'])[:100]}**\n<t:{row['starts']}:f> • "
                     + (f"Состав {row['registered']}/{row['capacity']}" if row.get("event_type")=="capt"
                        else f"Записано {row['registered']}") for row in rows) or "Ближайших мероприятий нет."


def kills_text(count):
    word="убийство" if count%10==1 and count%100!=11 else "убийства" if 2<=count%10<=4 and not 12<=count%100<=14 else "убийств"
    return f"{count} {word}"


async def hub_embed(bot,guild):
    zone=ZoneInfo((await bot.call("settings",guild.id))["zone"])
    from .statistics_rc4 import week_bounds
    week_start,end=week_bounds(datetime.now(zone))
    start=max(week_start,await bot.call("statistics_period",guild.id))
    people = await bot.call("directory",guild.id)
    summary = await bot.call("capt_statistics",guild.id,start,end)
    upcoming = await bot.call("hub_events",guild.id,int(time.time()))
    leaders = await bot.call("family_rating",guild.id,start,end,"kills")
    wins,losses=summary["win"],summary["loss"]
    known=wins+losses
    embed=discord.Embed(title="CRAMER | FAMILY HUB",description="Информационный центр семьи",colour=0xb51e38)
    for name,value in (("👥 Состав семьи",len(people)),("⚔️ Капты за неделю",known+summary["unknown"]),
                       ("🏆 Процент побед",f"{wins/known:.0%}" if known else "—")):
        embed.add_field(name=name,value=f"**{value}**")
    blocks=round(10*wins/known) if known else 0
    results=f"🟢 Победы — {wins}  •  🔴 Поражения — {losses}"
    if known:
        results+="\n"+"🟩"*blocks+"🟥"*(10-blocks)
    embed.add_field(name="Результаты недели",value=results,inline=False)
    embed.add_field(name="📅 Ближайшие мероприятия",value=events_text(upcoming),inline=False)
    medals=("🥇","🥈","🥉")
    embed.add_field(name="🔥 Лучшие игроки недели",value="\n".join(
        f"{medal} {discord.utils.escape_markdown(row['nickname'])[:80]} • **{kills_text(row['score'])}**"
        for medal,row in zip(medals,leaders)) or "Пока нет результатов.",inline=False)
    config=await bot.call("people_config",guild.id,"promotion")
    if config.get("catalog"):
        from .rank_catalog import active_ranks
        embed.add_field(name="Ранги и требования",
            value=f"Действующих рангов · {len(active_ranks(config))}\nОткройте «Состав семьи» → «Ранги и условия».",inline=False)
        embed.set_footer(text=f"CRAMER FAMILY • Каталог · редакция {config['catalog']['revision']}")
    else:
        embed.set_footer(text="CRAMER FAMILY • Обновляется автоматически")
    return embed


def hub_view(bot, *, persistent=True, context=None):
    view=SafeView(timeout=None if persistent else 900)
    for index,(name,title) in enumerate((("stats","Моя статистика"),("paid","Мои выплаты"),("events","Мероприятия"),
                       ("top","Топ игроков"),("family","Состав семьи"),("profile","Мой профиль"))):
        async def action(interaction,name=name):
            from .service_discord import validate_panel
            from .statistics_rc4 import profile,rating
            guild,actor=interaction.guild_id,interaction.user.id
            if persistent:
                await validate_panel(bot,interaction,"family_hub")
            if context and context!=(guild,actor):
                raise ValueError("Откройте собственное меню.")
            await bot.require_guild(guild)
            if name=="stats":
                return await profile(bot,interaction,guild,actor,actor,hub=True)
            if name=="top":
                return await rating(bot,interaction,guild,actor,metric="kills",hub=True)
            if name=="paid":
                from .personal_finance import show_payments
                return await show_payments(bot,interaction,guild,actor)
            if name=="family":
                from .personnel_discord import family_directory
                return await family_directory(bot,interaction,(guild,actor))
            if name=="profile":
                from .personnel_discord import personal_profile
                return await personal_profile(bot,interaction,(guild,actor))
            result=events_text(await bot.call("hub_events",guild,int(time.time())))
            back_view=SafeView(timeout=900)
            async def back(current):
                if (current.guild_id,current.user.id)!=(guild,actor):
                    raise ValueError("Откройте собственное меню.")
                await hub_private(bot,current,guild,actor)
            add_button(back_view,"Назад",back)
            await wizard_reply(interaction,None,back_view,embed=card("МЕРОПРИЯТИЯ",result))
        add_button(view,title,action,custom_id=f"cramer:hub:{name}" if persistent else None,row=index//3)
    return view


async def hub_private(bot,interaction,guild,actor):
    await wizard_reply(interaction,None,hub_view(bot,persistent=False,context=(guild,actor)),
                       embed=await hub_embed(bot,interaction.guild))


async def refresh_hub(bot,guild, *, force=False, repair=False):
    from .channels import configured_text_channel
    from .service_discord import upsert_message
    from .reset_discord import deactivate_message
    async with bot.event_lock(("service",guild.id,"family_hub")):
        settings=await bot.call("settings",guild.id)
        identifier=settings["channels"].get("dashboard")
        saved=await bot.call("service_panel",guild.id,"family_hub")
        if not identifier or not (force or saved):
            return
        channel=await configured_text_channel(bot,guild,identifier,"дашборда")
        if saved and saved["channel"] != channel.id:
            await deactivate_message(bot,guild,saved["channel"],saved["message"])
            saved=None
        embed=await hub_embed(bot,guild)
        signature=(channel.id,embed.to_dict())
        if not (force or repair) and bot.hub_signatures.get(guild.id)==signature:
            return
        await upsert_message(bot,channel,embed,hub_view(bot),"cramer:family_hub:panel",saved,
                             lambda number:bot.call("service_panel",guild.id,"family_hub",channel.id,number))
        bot.hub_signatures[guild.id]=signature
