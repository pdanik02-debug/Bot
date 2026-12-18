"""Interaction acknowledgement and the outcome of committed writes."""
import logging
import re
from traceback import extract_tb

import discord

LOG=logging.getLogger(__name__)
QUIET=discord.AllowedMentions.none()
PENDING="Действие сохранено, обновление карточки ожидается."


def committed(interaction):
    if isinstance(getattr(interaction,"extras",None),dict):
        interaction.extras["cramer_committed"]=True


def was_committed(interaction):
    return getattr(interaction,"extras",{}).get("cramer_committed",False)


def visible_error(error):
    text=str(error)
    return re.sub(r"\s*№\s*[0-9]+", "", text)


async def acknowledge(interaction, *, update=False):
    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True,thinking=not update)


async def report_error(interaction,error):
    origin=getattr(error,"original",error)
    if isinstance(origin,(discord.InteractionResponded,discord.NotFound)) and getattr(origin,"code",None) in (10015,10062,40060,None):
        return
    if was_committed(interaction):
        message=PENDING
    elif isinstance(origin,ValueError):
        message=visible_error(origin)
    elif isinstance(origin,discord.Forbidden):
        message="Discord отклонил действие. Проверьте права бота в канале."
    else:
        message="Не удалось выполнить действие. Подробности в техническом журнале."
    if not isinstance(origin,ValueError):
        stack=" → ".join(f"{frame.name}:{frame.lineno}" for frame in extract_tb(origin.__traceback__))
        LOG.error("Взаимодействие Discord · commit=%s (%s) · %s",was_committed(interaction),type(origin).__name__,stack)
    from .control import wizard_reply
    try:
        await wizard_reply(interaction,message)
    except (discord.HTTPException,discord.InteractionResponded,OSError):
        LOG.warning("Ответ Discord недоступен · commit=%s",was_committed(interaction))
