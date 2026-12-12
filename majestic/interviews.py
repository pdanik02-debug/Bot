"""Validated recruitment voice routing. Movement is initiated by a recruiter."""
import discord

VOICE_FIELDS = (("waiting_voice", "Канал ожидания"), ("interview_voice_1", "Собеседование №1"),
                ("interview_voice_2", "Собеседование №2"))


def interview_channels(guild, config, *, required=False):
    ids = [config.get(key, 0) for key, _ in VOICE_FIELDS]
    if not any(ids) and not required:
        return None
    if not all(ids) or len(set(ids)) != 3:
        raise ValueError("Выберите три разных голосовых канала для ожидания и собеседований.")
    channels = [guild.get_channel(identifier) for identifier in ids]
    for index, (channel, (_, label)) in enumerate(zip(channels, VOICE_FIELDS)):
        if not isinstance(channel, discord.VoiceChannel):
            raise ValueError(f"{label} · выберите существующий голосовой канал.")
        if index and channel.user_limit != 2:
            raise ValueError(f"{label} · установите в Discord лимит 2 участника.")
    return channels


async def invitation(bot, guild, candidate, config):
    waiting = guild.get_channel(config.get("waiting_voice") or config.get("voice", 0))
    if not isinstance(waiting, (discord.VoiceChannel, discord.StageChannel)):
        raise ValueError("Укажите голосовой канал ожидания.")
    permissions = waiting.permissions_for(candidate)
    if not permissions.view_channel or not permissions.connect:
        raise ValueError("Предоставьте кандидату доступ к каналу ожидания.")
    return f"Вы приглашены на собеседование. Канал ожидания: <#{waiting.id}>.", "Кандидат приглашён в канал ожидания."
