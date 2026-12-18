"""One public Discord summary per server with private member actions."""
import time

import discord

from .control import SafeView, add_button, card, wizard_reply


def events_text(rows):
    return "\n".join(f"{discord.utils.escape_markdown(row['title'])[:100]} · <t:{row['starts']}:f> · "
                     f"{row['registered']}/{row['capacity']}" for row in rows) or "Ближайших мероприятий нет."


async def hub_embed(bot,guild):
    from .statistics_rc4 import period_bounds
    start,end = await period_bounds(bot,guild.id,7)
    people = await bot.call("directory",guild.id)
    summary = await bot.call("capt_statistics",guild.id,start,end)
    upcoming = await bot.call("hub_events",guild.id,int(time.time()))
    leaders = await bot.call("family_rating",guild.id,start,end,"kills")
    online = "Нет данных"
    if bot.intents.presences and guild.chunked and not guild.unavailable:
        family = {row["member"] for row in people}
        online = str(sum(m.id in family and not m.bot and m.status!=discord.Status.offline for m in guild.members))
    embed = card("FAMILY HUB","Информационный центр семьи")
    embed.color=discord.Color(0xB92343)
    for name,value in (("👥 Состав семьи",len(people)),("🟢 В сети Discord",online),
                       ("🏆 Победы за неделю",summary["win"]),("⚔ Капты за неделю",sum(summary[key] for key in ("win","loss","unknown")))):
        embed.add_field(name=name,value=str(value))
    embed.add_field(name="📅 Ближайшие мероприятия",value=events_text(upcoming),inline=False)
    medals=("🥇","🥈","🥉")
    embed.add_field(name="🔥 Лучшие игроки недели",value="\n".join(
        f"{medal} {discord.utils.escape_markdown(row['nickname'])[:80]} · {row['score']} киллов"
        for medal,row in zip(medals,leaders)) or "Пока нет результатов.",inline=False)
    embed.set_footer(text="CRAMER FAMILY • Автоматическое обновление")
    return embed


def hub_view(bot, *, persistent=True, context=None):
    view=SafeView(timeout=None if persistent else 900)
    for name,title in (("stats","Моя статистика"),("paid","Мои выплаты"),("events","Мероприятия"),
                       ("top","Топ игроков"),("family","Состав семьи")):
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
            people=await bot.call("directory",guild)
            if name=="paid":
                if not any(row["member"]==actor for row in people):
                    raise ValueError("Профиль отсутствует в составе семьи.")
                regular,capt,manual=await bot.call("personal_paid",guild,actor)
                result=f"МП · {regular:,} $\nКапты · {capt:,} $\nКалькулятор · {manual:,} $"
            elif name=="events":
                result=events_text(await bot.call("hub_events",guild,int(time.time())))
            else:
                names=[discord.utils.escape_markdown(row["nickname"] or row["name"])[:65] for row in people[:30]]
                result=f"Участников: {len(people)}\n"+"\n".join(names)
                if len(people)>30:
                    result+="\nПервые 30 по алфавиту."
            title_map={"paid":"МОИ ВЫПЛАТЫ","events":"МЕРОПРИЯТИЯ","family":"СОСТАВ СЕМЬИ"}
            back_view=SafeView(timeout=900)
            async def back(current):
                if (current.guild_id,current.user.id)!=(guild,actor):
                    raise ValueError("Откройте собственное меню.")
                await hub_private(bot,current,guild,actor)
            add_button(back_view,"Назад",back)
            await wizard_reply(interaction,None,back_view,embed=card(title_map[name],result))
        add_button(view,title,action,custom_id=f"cramer:hub:{name}" if persistent else None)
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
