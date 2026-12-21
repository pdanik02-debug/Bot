"""Profile data from the Discord guild member cache."""


def parse_nickname(nickname):
    parts = [part.strip() for part in nickname.split("|")]
    if len(parts) in (2,3) and all(parts) and parts[1].isascii() and parts[1].isdecimal():
        return parts[0], parts[1], parts[2] if len(parts)==3 else ""
    return nickname, "", ""


async def sync_directory(bot, guild, *, members=None, departed=()):
    if guild.unavailable or not bot.intents.members:
        raise ValueError("Для обновления состава требуется доступный сервер и Server Members Intent.")
    settings = await bot.call("settings", guild.id)
    family = set(settings.get("family_roles", [])) - {guild.id}
    callers = set(settings["access"].get("caller", [])) | {settings["organizer_role"],settings.get("personnel_duties",{}).get("caller")}
    full = members is None
    if full and (not guild.chunked or not bot.is_ready()):
        raise ValueError("Полный состав Discord пока недоступен. Сохранённые данные оставлены.")
    members = guild.members if full else members
    directory, profiles = [], []
    for member in members:
        if member.bot or member.pending:
            departed = (*departed, member.id)
            continue
        nickname = member.nick if member.nick is not None else member.display_name
        roles = {role.id: [role.name, str(role.color)] for role in member.roles if not role.is_default()}
        in_family = bool(family.intersection(roles))
        is_caller = bool(callers.intersection(roles))
        profiles.append((member.id, *parse_nickname(nickname), roles, nickname, member.display_avatar.url))
        if in_family or is_caller:
            directory.append((member.id, nickname, member.top_role.name, member.display_avatar.url,
                              is_caller, in_family))
        elif not full:
            departed = (*departed, member.id)
    await bot.call("update_directory", guild.id, directory, profiles=profiles,
                   replace=full, departed=departed)
    return sum(record[5] for record in directory), sum(record[4] for record in directory)
