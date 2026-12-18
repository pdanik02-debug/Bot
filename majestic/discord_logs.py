"""Guild-scoped delivery with durable receipts and bot-authored card cleanup."""
from datetime import datetime, timezone
from hashlib import blake2b
import logging

import discord

from .control import QUIET
from .channels import configured_text_channel

LOG=logging.getLogger(__name__)


def member_embed(payload,stamp):
    present=payload["present"]
    caption="🟢 Присоединился к серверу" if present else "🔴 Покинул сервер"
    embed=discord.Embed(title=caption,description=discord.utils.escape_markdown(payload["name"]),
                        colour=0x248046 if present else 0xda394b,
                        timestamp=datetime.fromtimestamp(payload.get("stamp_ms",stamp*1000)/1000,timezone.utc))
    if payload.get("avatar"):
        embed.set_thumbnail(url=payload["avatar"])
    if present and payload.get("created"):
        embed.add_field(name="Аккаунт создан",value=f"<t:{payload['created']}:D>")
    elif not present and payload.get("joined") and stamp>=payload["joined"]:
        minutes=(stamp-payload["joined"])//60
        days,remainder=divmod(minutes,1440)
        hours,minutes=divmod(remainder,60)
        embed.add_field(name="На сервере",value=f"{days} д. {hours} ч. {minutes} мин.")
    if payload.get("total") is not None:
        embed.add_field(name="Участников на сервере",value=f"{payload['total']} · включая ботов")
    return embed


def decision_embed(row):
    decision=row.get("decision") or row["status"]
    title,actor,color={
        "accepted":("✅ Принят в семью","Принял",0x248046),
        "rejected":("❌ Заявка отклонена","Отказал",0xda394b),
        "cancelled":("🚫 Заявка отменена","Отменил",0xda394b),
        "expired":("⏳ Заявка закрыта","Закрыл",0x80848e),
    }[decision]
    embed=discord.Embed(title=title,
        description=f"{discord.utils.escape_markdown(row['nick'])} | {row['static']}",
        colour=color,timestamp=datetime.fromtimestamp(row["decided"],timezone.utc))
    embed.add_field(name="Кандидат",value=f"<@{row['member']}>")
    embed.add_field(name=actor,value=f"<@{row['actor']}>" if row["actor"] else (
        "Роль выдана вручную · исполнитель неизвестен" if decision=="accepted" else "Система"))
    if row["reason"]:
        embed.add_field(name="Причина",value=row["reason"][:1024],inline=False)
    if row.get("decision_roles"):
        embed.add_field(name="Выданные роли",value=" ".join(f"<@&{role}>" for role in row["decision_roles"])[:1024],inline=False)
    return embed


async def synchronize(bot,guild,job):
    kind,key=job["kind"],job["key"]
    payload=job["payload"]
    if kind=="event":
        from .bot import publish
        row=await bot.call("event",payload["number"],guild.id)
        if row and row["state"]=="active" and not row["message"]:
            channel=await configured_text_channel(bot,guild,row["channel"],"мероприятия")
            marker=f"garpi:{row['id']}:join"
            async for candidate in channel.history(limit=100):
                if candidate.author.id==bot.user.id and any(
                        getattr(component,"custom_id",None)==marker
                        for action_row in candidate.components for component in action_row.children):
                    await bot.call("message",row["id"],candidate.id)
                    bot.queue_card(row["id"])
                    break
            else:
                settings=await bot.call("settings",guild.id)
                await publish(bot,row["id"],channel,guild.get_role(row["role"]),settings,quiet=True)
        await bot.call("finish_discord_publish",guild.id,payload["number"])
        return
    routes=await bot.call("discord_routes",guild.id)
    identifier=routes.get("membership_log" if kind=="membership" else "recruitment_log")
    row=None
    if kind=="decision":
        row=await bot.call("recruitment_row",guild.id,payload["number"])
        if not row:
            await bot.call("progress_discord_delivery",guild.id,key,done=True)
            return
    if not identifier:
        return
    if not job["message"]:
        channel=await configured_text_channel(bot,guild,identifier,"журнала Discord")
        embed=member_embed(payload,job["stamp"]) if kind=="membership" else decision_embed(row)
        if kind=="decision":
            from .service_discord import private_channel
            settings=await bot.call("settings",guild.id)
            config=settings.get("recruitment",{})
            roles=set(config.get("recruiter_roles",[])+config.get("lead_roles",[])+settings["access"].get("lead",[]))
            private_channel(channel,guild,roles,"окончательных решений рекрутинга")
        nonce=blake2b(f"{guild.id}:{key}".encode(),digest_size=11).hexdigest()
        sent=None
        if job["attempts"]:
            since=datetime.fromtimestamp(job["stamp"]-2,timezone.utc)
            # A reply may have been accepted immediately before a process restart.
            async for candidate in channel.history(limit=200,after=since):
                if candidate.author.id==bot.user.id and any(
                        (item.title,item.description,item.timestamp)==(embed.title,embed.description,embed.timestamp)
                        and [(field.name,field.value) for field in item.fields]==
                            [(field.name,field.value) for field in embed.fields]
                        for item in candidate.embeds):
                    sent=candidate
                    break
        if sent is None:
            sent=await channel.send(embed=embed,allowed_mentions=QUIET,nonce=nonce)
        await bot.call("progress_discord_delivery",guild.id,key,channel=channel.id,message=sent.id)
    if row and row["channel"] and row["message"]:
        try:
            channel=guild.get_channel_or_thread(row["channel"]) or await guild.fetch_channel(row["channel"])
            if channel.guild.id==guild.id and hasattr(channel,"fetch_message"):
                original=await channel.fetch_message(row["message"])
                if original.author.id==bot.user.id:
                    await original.delete()
        except discord.NotFound:
            pass
    await bot.call("progress_discord_delivery",guild.id,key,done=True)


async def reconcile_discord_logs(bot):
    for job in await bot.call("discord_delivery"):
        guild=bot.get_guild(job["guild"])
        if not guild or guild.unavailable:
            continue
        async with bot.event_lock(("delivery",guild.id,job["key"])):
            fresh=await bot.call("discord_delivery",guild.id,job["key"])
            if not fresh:
                continue
            await bot.call("progress_discord_delivery",guild.id,job["key"],retry=True)
            try:
                await synchronize(bot,guild,fresh[0])
            except (discord.HTTPException,OSError,ValueError):
                LOG.warning("Доставка Discord отложена · тип %s · сервер %s",job["kind"],guild.id)


async def observe_member(bot,member,present):
    guild=member.guild
    if member.bot or guild.unavailable or not await bot.call("guild_enabled",guild.id):
        return
    def stamp(value):
        return int(value.timestamp()) if value else None
    await bot.call("discord_membership_event",guild.id,member.id,present,dict(
        name=member.display_name,avatar=member.display_avatar.url,created=stamp(member.created_at),
        joined=stamp(member.joined_at),total=guild.member_count))
