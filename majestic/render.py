"""Discord presentation shared by published messages and the desktop preview."""
import re

import discord

KINDS = {
    "public": "Публичный сбор", "control": "Закрытая панель", "notice": "Уведомление",
    "reminder": "Напоминание", "completed": "Завершённый сбор", "cancelled": "Отменённый сбор",
}
FIELD_NAMES = {
    "organizer": "Создал", "date": "Дата", "roles": "Роли", "players": "Участники",
    "reserve": "Резерв", "place": "Место", "voice": "Голосовой канал", "free": "Свободных мест",
    "state": "Статус", "active": "Активные сборы", "people": "Участники",
    "attendance": "Посещаемость", "next": "Ближайший сбор",
}
PUBLIC_ORDER = ("organizer", "date", "roles", "players", "reserve")
CONTROL_ORDER = ("active", "people", "attendance", "next")
ACTION_NAMES = ("Создать сбор", "Экстренный сбор", "Активные сборы", "Редактировать сбор",
                "Статистика состава", "История сборов", "Шаблоны сборов", "Настройки")
DEFAULT_STYLE = {
    "family": "CRAMER", "heading": "{title}", "description": "{description}", "footer": "",
    "color": "#ff5365", "fields": list(PUBLIC_ORDER), "labels": {}, "date": "F",
    "format": "numbered", "count": True, "logo": "", "banner": "", "buttons": [],
}


def defaults(kind):
    style = dict(DEFAULT_STYLE)
    if kind == "control":
        style.update(heading="ПАНЕЛЬ УПРАВЛЕНИЯ СЕМЬЁЙ", description="Добро пожаловать, руководство семьи {family}.",
                     fields=list(CONTROL_ORDER))
    elif kind in ("notice", "reminder"):
        style.update(heading="{title}", fields=[])
    elif kind in ("completed", "cancelled"):
        style.update(fields=[*PUBLIC_ORDER, "state"])
    return style


def guild_style(settings, kind):
    legacy = settings.get("design", {})
    common = {key: legacy[key] for key in ("family", "logo", "banner", "assets") if key in legacy}
    if common.get("family") == "GARPI":
        common["family"] = "CRAMER"
    return defaults(kind) | {"logo": settings.get("logo", "")} | common | settings.get("designs", {}).get(kind, {})


def sample(kind="public"):
    event, config, people = example()
    if kind in ("completed", "cancelled"):
        event["state"] = kind
    return event, config, people


def example():
    return ({"id": 1, "title": "Капт", "description": "", "organizer": 1, "starts": 1796232600,
             "place": "", "state": "active", "mandatory": False},
            {"capacity": 30, "roles": [], "closed": False, "voice": 0, "closes": None},
            [])


def substitute(value, **args):
    return re.sub(r"\{(\w+)\}", lambda match: str(args.get(match[1], match[0])), value)


def base_embed(style, title, description, **data):
    mapping = {"family": style["family"], "title": title, "description": description} | data
    try:
        colour = int(style["color"].removeprefix("#"), 16)
        if not 0 <= colour <= 0xffffff:
            raise ValueError()
    except (TypeError, ValueError):
        colour = 0xff5365
    out = discord.Embed(title=substitute(style["heading"], **mapping)[:256] or title[:256] or "Cramer",
                        description=substitute(style["description"], **mapping)[:1700] or None, color=colour)
    if style["logo"]:
        out.set_thumbnail(url=style["logo"])
    if style["banner"]:
        out.set_image(url=style["banner"])
    if style["footer"]:
        out.set_footer(text=substitute(style["footer"], **mapping)[:200])
    return out


def list_lines(ids, formatting="numbered", start=1):
    return [f"{i}. <@{member}>" if formatting == "numbered" else f"• <@{member}>"
            for i, member in enumerate(ids, start)]


def event_embed(event, config, players, style=None):
    kind = event["state"] if event["state"] in ("completed", "cancelled") else "public"
    style = defaults(kind) | (style or {})
    if config.get("embed_color"):
        style["color"] = config["embed_color"]
    if config.get("image"):
        style["banner"] = config["image"]
    if style.get("place") is False:
        style["fields"] = [item for item in style["fields"] if item != "place"]
    if style.get("reserve") is False:
        style["fields"] = [item for item in style["fields"] if item != "reserve"]
    out = base_embed(style, event["title"], event["description"], number=event["id"])
    main = [row["member"] for row in players if not row["reserved"]]
    reserve = [row["member"] for row in players if row["reserved"]]
    lines = []
    values = {
        "organizer": f"<@{event['organizer']}>",
        "date": f"<t:{event['starts']}:{style['date']}>",
        "roles": " ".join(f"<@&{role}>" for role in config["roles"][:20]) or "Без ограничений",
        "place": event["place"], "voice": f"<#{config['voice']}>" if config["voice"] else "",
        "free": str(max(0, config["capacity"] - len(main))),
        "state": {"completed": "Завершён", "cancelled": "Отменён"}.get(event["state"],
                  "Запись закрыта" if config["closed"] else "Запись открыта"),
    }
    for key in style["fields"]:
        label = style["labels"].get(key) or FIELD_NAMES.get(key, "")
        if key in ("players", "reserve"):
            ids = main if key == "players" else reserve
            if key == "reserve" and not ids:
                continue
            if style["count"]:
                label += f" ({len(ids)}/{config['capacity']})" if key == "players" else f" ({len(ids)})"
            lines.extend(("", f"**{label}**"))
            lines.extend(list_lines(ids[:27], style["format"]))
            if len(ids) > 27:
                lines.append("Продолжение списка ниже.")
        elif values.get(key):
            lines.append(f"**{label}:** {values[key]}")
    out.description = "\n".join(part for part in (out.description, "\n".join(lines).strip()) if part)[:4096] or None
    return out


def control_embed(style, values):
    out = base_embed(style, "Панель управления", "")
    for key in style["fields"]:
        if values.get(key) is not None:
            out.add_field(name=style["labels"].get(key) or FIELD_NAMES[key],
                          value=str(values[key]), inline=key != "next")
    return out


def notice_embed(style, event, text):
    return base_embed(style, event["title"], text, number=event["id"])


def preview_embed(kind, style):
    if kind == "control":
        return control_embed(style, {"active": 2, "people": 10, "attendance": "Нет статистики посещаемости",
                                     "next": "Капт"})
    if kind in ("notice", "reminder"):
        return notice_embed(style, {"title": "Капт", "id": 1}, "Начало сбора · <t:1796232600:F>")
    return event_embed(*sample(kind), style)


def overflow_texts(event, players, reserve_visible=True, formatting="numbered"):
    for reserved, title in ((False, "Основной состав"), (True, "Резерв")):
        if reserved and not reserve_visible:
            continue
        members = [row["member"] for row in players if bool(row["reserved"]) == reserved]
        for start in range(27, len(members), 55):
            yield (f"**Сбор №{event:03d} · {title}**\n" +
                   "\n".join(list_lines(members[start:start+55], formatting, start+1)))
