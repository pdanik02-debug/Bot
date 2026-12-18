"""Retry synchronization without editing messages belonging to other authors."""
import logging

import discord

from .control import QUIET

LOG = logging.getLogger(__name__)


async def deactivate_message(bot, guild, channel_id, message_id):
    try:
        channel = guild.get_channel_or_thread(channel_id) or await guild.fetch_channel(channel_id)
        if channel.guild.id != guild.id or not hasattr(channel, "fetch_message"):
            return
        message = await channel.fetch_message(message_id)
        if message.author.id == bot.user.id and message.components:
            await message.edit(view=None, allowed_mentions=QUIET)
    except discord.NotFound:
        return


async def reconcile_resets(bot):
    from .family_hub import refresh_hub
    from .statistics_rc4 import refresh_statistics

    for job in await bot.call("reset_sync_jobs"):
        guild = bot.get_guild(job["guild"])
        if guild is None or guild.unavailable:
            continue
        success = False
        try:
            if await bot.call("guild_enabled", guild.id):
                if job["kind"] == "panels":
                    await refresh_statistics(bot,guild)
                    await refresh_hub(bot,guild,repair=True)
                else:
                    await deactivate_message(bot,guild,job["channel"],job["message"])
                success = True
        except (discord.HTTPException,OSError,ValueError):
            LOG.warning("Синхронизация полного сброса отложена: сервер %s, тип %s",guild.id,job["kind"])
        await bot.call("settle_reset_sync",guild.id,job["kind"],job["channel"],job["message"],
                       job["attempt"],job["revision"],success)
