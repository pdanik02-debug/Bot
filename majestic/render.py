"""Shared Discord card renderer for the bot and desktop preview."""
import discord

DEFAULT_STYLE = {
    "family": "GARPI", "heading": "{family} | {title}", "footer": "GARPI FAMILY",
    "color": "#ff5365", "place": True, "reserve": True, "signature": True,
    "logo": "", "banner": "",
}


def example():
    return ({"id": 1, "title": "Капт", "description": "", "organizer": 1, "starts": 1796232600,
             "place": "Особняк семьи", "state": "active", "mandatory": False},
            {"capacity": 30, "roles": [], "closed": False, "voice": 0, "closes": None},
            [{"member": member, "reserved": False} for member in (1, 2)])


def event_embed(event, config, players, style=None):
    style = DEFAULT_STYLE | (style or {})
    if config.get("embed_color"):
        style["color"] = config["embed_color"]
    if config.get("image"):
        style["banner"] = config["image"]
    try:
        color = int(style["color"].removeprefix("#"), 16)
        if not 0 <= color <= 0xffffff:
            raise ValueError()
    except ValueError:
        color = 0xff5365
    title = style["heading"].replace("{family}", style["family"]).replace("{title}", event["title"].upper())
    card = discord.Embed(title=title[:256], description=event["description"] or None, color=color)
    if style["logo"]:
        card.set_thumbnail(url=style["logo"])
    if style["banner"]:
        card.set_image(url=style["banner"])
    primary = [row["member"] for row in players if not row["reserved"]]
    reserve = [row["member"] for row in players if row["reserved"]]
    card.add_field(name="Создал", value=f"<@{event['organizer']}>", inline=False)
    card.add_field(name="Дата", value=f"<t:{event['starts']}:F>", inline=False)
    if style["place"]:
        card.add_field(name="Место", value=event["place"], inline=False)
    card.add_field(name="Роли", value=" ".join(f"<@&{role}>" for role in config["roles"][:20])
                   or "Без ограничений", inline=False)
    if config["voice"]:
        card.add_field(name="Голосовой канал", value=f"<#{config['voice']}>", inline=False)
    for name, ids in ((f"Участники ({len(primary)}/{config['capacity']})", primary),
                      (f"Резерв ({len(reserve)})", reserve)):
        if ids is reserve and not style["reserve"]:
            continue
        lines = [f"{i}. <@{member}>" for i, member in enumerate(ids[:27], 1)]
        if len(ids) > 27:
            lines.append("Продолжение списка ниже.")
        card.add_field(name=name, value="\n".join(lines) or "—", inline=False)
        if ids is primary:
            card.add_field(name="Свободных мест", value=str(max(0, config["capacity"]-len(primary))), inline=False)
    status = {"cancelled": "Отменён", "completed": "Завершён"}.get(event["state"])
    if status or config["closed"] or event["mandatory"]:
        card.add_field(name="Статус", value=status or ("Запись закрыта" if config["closed"] else "Обязательно"))
    card.set_footer(text=f"{style['footer']} • Сбор №{event['id']:03d}" if style["signature"] else "")
    return card


def overflow_texts(event, players, reserve_visible=True):
    for reserved, title in ((False, "Основной состав"), (True, "Резерв")):
        if reserved and not reserve_visible:
            continue
        members = [row["member"] for row in players if bool(row["reserved"]) == reserved]
        for start in range(27, len(members), 55):
            yield (f"**Сбор №{event:03d} · {title}**\n" +
                   "\n".join(f"{i}. <@{member}>" for i, member in
                             enumerate(members[start:start+55], start+1)))
