"""Discord presentation shared by published messages and the desktop preview."""
import re

import discord

KINDS = {
    "public": "Публичный сбор", "control": "Закрытая панель", "closed": "Закрытая регистрация",
    "reminder": "Напоминание", "completed": "Завершённый сбор", "cancelled": "Отменённый сбор",
}
FIELD_NAMES = {
    "organizer": "Создал", "date": "Дата", "roles": "Роли", "players": "Участники",
    "reserve": "Резерв", "place": "Место", "voice": "Голосовой канал", "free": "Свободных мест",
    "state": "Статус", "active": "Активные сборы", "people": "Участники",
    "attendance": "Посещаемость", "next": "Ближайший сбор",
}
PUBLIC_ORDER = ("organizer", "date", "place", "voice", "roles", "players", "reserve", "free")
CONTROL_ORDER = ("active", "people", "attendance", "next")
ACTION_NAMES = ("Создать сбор", "Экстренный сбор", "Активные сборы", "Редактировать сбор",
                "Статистика состава", "История сборов", "Шаблоны сборов", "Настройки")
DEFAULT_STYLE = {
    "family": "CRAMER", "heading": "{title}", "description": "{description}", "footer": "",
    "color": "#ff5365", "fields": list(PUBLIC_ORDER), "labels": {}, "date": "F",
    "status": "", "icons": {"organizer": "👑", "present": "✅", "absent": "❌", "unknown": "⚪"},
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
        style.update(fields=list(PUBLIC_ORDER),
                     status="🛑 ЗАВЕРШЁН 🛑" if kind == "completed" else "❌ ОТМЕНЁН")
    elif kind == "closed":
        style.update(status="🔒 Регистрация закрыта")
    return style


def guild_style(settings, kind):
    legacy = settings.get("design", {})
    common = {key: legacy[key] for key in ("family", "logo", "banner", "assets") if key in legacy}
    if common.get("family") == "GARPI":
        common["family"] = "CRAMER"
    designs = settings.get("designs", {})
    saved = designs.get(kind, designs.get("public", {}) if kind == "closed" else {})
    return defaults(kind) | {"logo": settings.get("logo", "")} | common | saved


def sample(kind="public"):
    event, config, people = example()
    if kind in ("completed", "cancelled"):
        event["state"] = kind
    if kind == "closed":
        config["closed"] = True
    people = [{"member": member, "reserved": False, "present": member == 1, "absent": member == 2}
              for member in range(1, 4)]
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
    sources = style.get("sources", {})
    heading = style["heading"] if sources.get("heading") == "literal" else substitute(style["heading"], **mapping)
    body = style["description"] if sources.get("description") == "literal" else substitute(style["description"], **mapping)
    out = discord.Embed(title=heading[:256] or title[:256] or "Cramer",
                        description=body[:1700] or None, color=colour)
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


def event_kind(event, config):
    return event["state"] if event["state"] in ("completed", "cancelled") else "closed" if config["closed"] else "public"


PUBLIC_ACTIONS = (("join", "Записаться", 1), ("leave", "Выйти", 4), ("ready", "Я готов", 3), ("manage", "Управление", 2))
PUBLIC_LEGACY_SLOTS = (0, 1, 3, 4)


def button_specs(kind, style):
    actions = (tuple((str(i), label, (3,4,1,2,2,2,2,2)[i]) for i,label in enumerate(ACTION_NAMES))
               if kind == "control" else PUBLIC_ACTIONS if kind in ("public", "closed") else ())
    for index, (key, label, color) in enumerate(actions):
        slot = index if kind == "control" or len(style["buttons"]) != 5 else PUBLIC_LEGACY_SLOTS[index]
        saved = style["buttons"][slot] if slot < len(style["buttons"]) else {}
        title = label if key == "ready" else saved.get("label") or label
        yield key, title, saved.get("style") or color, saved.get("emoji") or None


def publication_buttons(kind, style, *, modern=None, capture=False, legacy=False):
    specs=list(button_specs(kind,style))
    if capture or modern=="regular":
        specs=[item for item in specs if item[0]!="ready" and not (kind=="closed" and item[0]=="join")]
    if modern=="regular" and kind=="closed":
        specs=[item for item in specs if item[0]!="leave"]
    if capture:
        manage=[item for item in specs if item[0]=="manage"]
        return [item for item in specs if item[0]!="manage"]+[
            ("status","Мой статус",2,None),("roster","Состав",2,None),*manage]
    if legacy or modern=="capt":
        specs.append(("check","Отметиться",3,None))
    return specs


def status_text(style, kind):
    return defaults(kind)["status"] if kind in ("completed", "closed") else style.get("status") or defaults(kind)["status"] or None


def event_embed(event, config, players, style=None):
    kind = event_kind(event, config)
    style = defaults(kind) | (style or {})
    if config.get("embed_color"):
        style["color"] = config["embed_color"]
    if config.get("image"):
        style["banner"] = config["image"]
    if style.get("place") is False:
        style["fields"] = [item for item in style["fields"] if item != "place"]
    if style.get("reserve") is False:
        style["fields"] = [item for item in style["fields"] if item != "reserve"]
    out = base_embed(style, event["title"], event["description"], number="" if config.get("discord_compact") else event["id"])
    simple=dict(event).get("event_type")=="regular" and bool(config.get("rc4_finish_minutes"))
    if simple:
        if kind=="cancelled":
            out.description=(out.description or "")+"\nМероприятие отменено организатором."
            style["fields"]=[field for field in style["fields"] if field!="players"]
        out.color={"public":0x4886eb,"closed":0xf2b34e,"completed":0x36b97b,"cancelled":0xd93446}.get(kind, out.color)
        style["fields"]=[field for field in style["fields"] if field!="reserve"]
    main = [row["member"] for row in players if not row["reserved"]]
    badges = attendance_badges(event, players, style,modern=bool(config.get("rc4_finish_minutes")))
    reserve = [row["member"] for row in players if row["reserved"]]
    statics = {row["member"]: value for row in players
               if (value := row.get("static_id", "")) and value.isascii() and value.isdecimal()
               and (row.get("server_nickname") or "").rpartition("|")[2].strip() != value}
    named=config.get("named_roster",False)
    by_member={row["member"]:row for row in players}
    lines = []
    values = {
        "organizer": f"<@{event['organizer']}>",
        "date": f"<t:{event['starts']}:{style['date']}>",
        "roles": " ".join(f"<@&{role}>" for role in config["roles"][:20]),
        "place": event["place"], "voice": f"<#{config['voice']}>" if config["voice"] else "",
        "free": str(max(0, config["capacity"] - len(main))),
        "state": {"completed": "Завершён", "cancelled": "Отменён"}.get(event["state"],
                  "Запись закрыта" if config["closed"] else "Запись открыта"),
    }
    for key in style["fields"]:
        label = style["labels"].get(key) or FIELD_NAMES.get(key, "")
        if simple and key=="roles":
            label="Доступ для"
        if simple and key=="date":
            label="Начало"
        if simple and key=="players" and kind=="closed":
            label="Состав"
        if kind == "completed" and key == "players":
            label = "Итоговый состав"
        if key in ("players", "reserve"):
            if simple and kind=="completed" and lines:
                lines.append("")
            ids = main if key == "players" else reserve
            if key == "reserve" and not ids and config.get("reserve_limit") is None:
                continue
            if style["count"]:
                limit = config["capacity"] if key == "players" else config.get("reserve_limit")
                label += f" ({len(ids)}/{limit})" if limit is not None else f" ({len(ids)})"
            lines.append(f"**{label}**")
            if named:
                from .discord_roster import roster_identity
                for index,member in enumerate(ids[:12],1):
                    player=by_member[member]
                    number=f"{index}." if style["format"]=="numbered" else "•"
                    kills=f" · Киллы: {player['kills'] if player['kills'] is not None else '—'}" if "kills" in player else ""
                    lines.append(f"{number} {roster_identity(player)} {badges.get(member,'')}{kills}")
                if len(ids)>12:
                    lines.append(f"Ещё {len(ids)-12} · " + ("/состав" if kind=="completed" and simple else "кнопка «Состав»"))
            else:
                lines.extend(" ".join(filter(None,(line,f"#{statics[member]}" if member in statics else "",
                                                   badges.get(member,"")[:16])))
                             for line,member in zip(list_lines(ids[:27],style["format"]),ids[:27]))
                if len(ids)>27:
                    lines.append("Полный список доступен через /состав.")
        elif values.get(key) and not (key=="free" and kind!="public" and (config.get("discord_compact") or simple)):
            lines.append(f"**{label}:** {values[key]}")
    if simple and kind=="completed":
        lines.extend(("",f"**Всего участников: {len(main)}**"))
    legend = ("Запись считается явкой." if simple else "✅ Отметился · 🟢 Готов · ⚪ Записан"
              if config.get("rc4_finish_minutes") else "✓ Готов · ○ Ожидается · 👑 Организатор")
    if config.get("rc4_finish_minutes") and event["state"]=="active":
        if dict(event).get("event_type")=="capt":
            lines.append(f"**Отметки:** <t:{event['starts']-300}:t>")
            if config.get("display_rates"):
                kill,damage=config["display_rates"]
                lines.append(f"**Ставки за победу:** {kill:,} $ за килл · {damage:,} $ за 500 урона при 0 киллов")
        if config.get("auto_finish_due"):
            lines.append(f"**Завершение:** <t:{config['auto_finish_due']}:t>")
    body = "\n".join(part for part in (out.description, "\n".join(lines).strip()) if part)
    show_legend=players and not (simple and kind!="public")
    out.description = body[:4096-len(legend)-1] + "\n" + legend if show_legend else body[:4096] or None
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
        return control_embed(style, {"active": 2, "people": 10, "attendance": "Нет статистики",
                                     "next": "Капт"})
    if kind in ("notice", "reminder"):
        return notice_embed(style, {"title": "Капт", "id": 1}, "Начало сбора · <t:1796232600:F>")
    return event_embed(*sample(kind), style)


def attendance_badges(event, players, style, *, modern=False):
    icons = DEFAULT_STYLE["icons"] | style["icons"]
    return {row["member"]: " ".join(filter(None, (
        icons["organizer"] if row["member"] == event["organizer"] else "",
        ("✅" if row.get("present") and not row.get("reserved") else "🟢" if row.get("ready") else "⚪")
        if modern else ("✓" if row.get("ready") else "○") if row.get("reserved") else ("✓" if row.get("present") else "○"),
    ))) for row in players}


def overflow_texts(number, players, reserve_visible=True, formatting="numbered", *, event=None, style=None):
    badges = attendance_badges(event, players, style) if style else {}
    for reserved, title in ((False, "Основной состав"), (True, "Резерв")):
        if reserved and not reserve_visible:
            continue
        members = [row["member"] for row in players if bool(row["reserved"]) == reserved]
        step = 32 if badges else 55
        for start in range(27, len(members), step):
            group = members[start:start+step]
            lines = list_lines(group, formatting, start+1)
            yield (f"**{title}**\n" +
                   "\n".join(f"{line} {badges.get(member, '')[:16]}".rstrip() for line, member in zip(lines, group)))
