"""Validated recruitment voice routing. Movement is initiated by a recruiter."""
from time import monotonic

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
    channels = interview_channels(guild, config)
    if channels is None:
        legacy = guild.get_channel(config.get("voice", 0))
        if not isinstance(legacy, (discord.VoiceChannel, discord.StageChannel)):
            raise ValueError("Настройте голосовые каналы собеседований.")
        permissions = legacy.permissions_for(candidate)
        if not permissions.view_channel or not permissions.connect:
            raise ValueError("Предоставьте кандидату доступ к голосовому каналу собеседований.")
        return f"Вы приглашены на собеседование. Канал: <#{legacy.id}>.", "Приглашение отправлено."

    waiting, *rooms = channels
    permissions = waiting.permissions_for(candidate)
    if not permissions.view_channel or not permissions.connect:
        raise ValueError("Предоставьте кандидату доступ к каналу ожидания.")
    async with bot.event_lock(("interview", guild.id)):
        now = monotonic()
        pending = getattr(bot, "interview_moves", None)
        if pending is None:
            pending = bot.interview_moves = {}
        for key, expiry in list(pending.items()):
            if expiry <= now:
                del pending[key]
        current = candidate.voice.channel if candidate.voice else None
        if current in rooms:
            return None, f"Кандидат уже в канале «{current.name}»."
        for room in rooms:
            if (guild.id, room.id, candidate.id) in pending:
                return None, f"Перевод в «{room.name}» уже запрошен."
        free = []
        for room in rooms:
            members = {member.id for member in room.members}
            members.update(member for server, channel, member in pending if (server, channel) == (guild.id, room.id))
            if len(members) < 2:
                free.append(room)
        available = ", ".join(room.name for room in free)
        if current != waiting or not free:
            status = f"Свободные комнаты: {available}." if free else "Обе комнаты заняты. Кандидат остаётся в ожидании."
            return f"Вы приглашены на собеседование. Канал ожидания: <#{waiting.id}>.", status
        for room in free:
            access = room.permissions_for(candidate)
            bot_access = room.permissions_for(guild.me)
            if not (access.view_channel and access.connect and bot_access.view_channel and bot_access.connect
                    and waiting.permissions_for(guild.me).move_members):
                continue
            await candidate.move_to(room, reason="Cramer: собеседование")
            pending[guild.id, room.id, candidate.id] = now + 15
            return None, f"Кандидат направлен в «{room.name}»."
        raise ValueError("Проверьте доступ кандидата и права бота на перемещение между каналами.")
