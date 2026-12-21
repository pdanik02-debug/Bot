"""Private /сообщение wizard. External writes follow a committed SQLite intent."""
import io
import logging
import re
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

import discord

from .bot import QUIET
from .control import SafeModal, SafeView, wizard_reply
from .discipline_discord import add_picker, paging
from .personnel_discord import (Form, acknowledge, assert_person, authorized, checked_channel, embed,
                               escaped, roles_of, search_form, show_button)
from .publications import normalize_publication

LOG = logging.getLogger(__name__)
KINDS = {"text": "Обычное сообщение", "embed": "Оформленная карточка"}
STATE = {"draft": "Черновик", "sending": "Ожидает подтверждения Discord", "published": "Опубликовано",
         "missing": "Сообщение удалено в Discord", "changing": "Правка ожидает сверки",
         "deleting": "Удаление ожидает сверки", "deleted": "Удалено"}
ASSETS = {
    "image/png": ("image.png", b"\x89PNG\r\n\x1a\n"),
    "image/jpeg": ("image.jpg", b"\xff\xd8\xff"),
    "image/webp": ("image.webp", b"RIFF"),
    "image/gif": ("image.gif", b"GIF8"),
}
MENTION_PATTERN = re.compile(r"<@&?\d+>|<@!\d+>|@(?:everyone|here)", re.I)


def quiet_text(value):
    return MENTION_PATTERN.sub(lambda match: match[0].replace("@", "@\u200b", 1), value)


def message_payload(data, *, ping=False, media=None, media_url=None):
    role_mentions = " ".join(f"<@&{key}>" for key in data["mentions"])
    text = quiet_text(data["text"])
    content = role_mentions or None
    card = None
    if data["kind"] == "embed":
        card = discord.Embed(title=quiet_text(data["title"]), description=text, color=data["color"])
        if data["filename"]:
            card.set_image(url=media_url or f"attachment://{data['filename']}")
    else:
        content = f"{content}\n{text}" if content else text
    allowed = discord.AllowedMentions(everyone=False, users=False, roles=[discord.Object(id=key)
        for key in data["mentions"]], replied_user=False) if ping else QUIET
    result = {"content": content, "embed": card, "allowed_mentions": allowed}
    if media:
        result["file"] = discord.File(io.BytesIO(media), filename=data["filename"])
    return result


async def managed_attachment(item):
    mime = item.content_type
    url = urlsplit(item.url)
    if (mime not in ASSETS or url.scheme != "https" or
            url.hostname not in ("cdn.discordapp.com", "media.discordapp.net") or
            not url.path.startswith("/attachments/") or not 0 < item.size <= 8*1024**2):
        raise ValueError("Используйте загрузку Discord для PNG, JPEG, WEBP или GIF до 8 МБ.")
    name, signature = ASSETS[mime]
    data = await item.read()
    if not data.startswith(signature) or len(data) != item.size or mime == "image/webp" and data[8:12] != b"WEBP":
        raise ValueError("Содержимое вложения не соответствует формату.")
    return name, data


async def publication_channel(guild, actor, config, identifier, *, card=False, media=False):
    if identifier in (config["panel"],config["audit"]) or (config.get("policy","selected")!="all" and identifier not in config["destinations"]):
        raise ValueError("Канал больше не разрешён для публикаций.")
    channel = await checked_channel(guild, identifier, embed_links=card)
    perms = channel.permissions_for(actor)
    if not (perms.view_channel and perms.send_messages):
        raise ValueError("У вас нет доступа к публикации в выбранном канале.")
    if media and not channel.permissions_for(guild.me).attach_files:
        raise ValueError("В выбранном канале бот не может прикреплять файлы.")
    return channel


async def verify_mentions(guild, channel, config, data):
    allowed = data.get("mentions", ())
    if set(allowed).difference(config["mentions"]):
        raise ValueError("Одна из ролей больше не разрешена для уведомления.")
    if not allowed:
        return
    roles = {role.id: role for role in await guild.fetch_roles()}
    permission = channel.permissions_for(guild.me)
    for identifier in allowed:
        role = roles.get(identifier)
        if role is None or role.is_default() or not (role.mentionable or permission.mention_everyone):
            raise ValueError("Одну из выбранных ролей нельзя уведомить.")


async def access(bot, interaction, scope, right):
    assert_person(interaction, scope)
    if not interaction.guild:
        raise ValueError("Мастер доступен только на сервере Discord.")
    if right is None:
        config = await bot.call("people_config", scope[0], "publication")
        if not config["enabled"]:
            raise ValueError("Функция отключена в настройках этого сервера.")
        actor = await interaction.guild.fetch_member(scope[1])
        right = next((action for action in ("publish","edit","delete") if roles_of(actor).intersection(config[action])), "publish")
    actor, config = await authorized(bot, interaction.guild, scope[1], "publication", right,
                                    context=(interaction.channel_id, ("panel",)))
    await checked_channel(interaction.guild, config["panel"], closed=True)
    return actor, config


async def publication_panel(bot, interaction, scope):
    actor, config = await access(bot, interaction, scope, None)
    view = SafeView(timeout=900)

    async def start(current):
        await select_destination(bot, current, scope)

    async def history(current):
        await publication_history(bot, current, scope)

    if roles_of(actor).intersection(config["publish"]):
        show_button(view, "Создать сообщение", start, primary=True)
    show_button(view, "История публикаций", history)
    await wizard_reply(interaction, None, view, embed=embed("СООБЩЕНИЕ ОТ БОТА", "Выберите действие."))


async def select_destination(bot, interaction, scope, query="", offset=0):
    actor, config = await access(bot, interaction, scope, "publish")
    from .rc12_discord import publication_filter
    channels=[]
    for item in await interaction.guild.fetch_channels():
        if publication_filter(interaction.guild,item,actor,config):
            category=getattr(item.category,"name","")
            label=f"{category} / #{item.name} · {item.id}" if category else f"#{item.name} · {item.id}"
            if query.casefold() in label.casefold():
                channels.append((item.id,label))
    channels.sort(key=lambda row: (row[1].casefold(), row[0]))
    if offset and offset >= len(channels):
        offset = max(0, ((len(channels)-1)//8)*8)
    view = SafeView(timeout=900)

    async def choose(current, option):
        await select_kind(bot, current, scope, option[0])

    async def search(current):
        assert_person(current, scope)

        async def apply(submitted, value):
            await select_destination(bot, submitted, scope, value)

        await search_form(current, apply, query)

    async def redraw(current, position):
        await select_destination(bot, current, scope, query, position)

    async def back(current):
        await publication_panel(bot, current, scope)

    add_picker(view, "Канал публикации", channels[offset:offset+8], lambda row: row[1], choose)
    paging(view, offset, len(channels)>offset+8, redraw)
    show_button(view, "Поиск канала", search, row=2)
    show_button(view, "Назад", back, row=2)
    await wizard_reply(interaction, None, view, embed=embed("НОВОЕ СООБЩЕНИЕ",
        f"Выберите канал · Страница {offset//8+1}" if channels else "Нет доступных настроенных каналов."))


async def select_kind(bot, interaction, scope, channel):
    actor, config = await access(bot, interaction, scope, "publish")
    await publication_channel(interaction.guild, actor, config, channel)
    view = SafeView(timeout=900)

    async def start(current, kind):
        await draft_modal(bot, current, scope, channel, {"kind": kind})

    async def back(current):
        await select_destination(bot, current, scope)

    for key, label in KINDS.items():
        show_button(view, label, lambda current, kind=key: start(current, kind))
    show_button(view, "Назад", back)
    await wizard_reply(interaction, None, view, embed=embed("ТИП СООБЩЕНИЯ", f"Канал: <#{channel}>"))


class PublicationForm(SafeModal):
    def __init__(self, data, callback, *, upload=False):
        super().__init__(title="Оформление публикации")
        self.callback = callback
        self.rich = data["kind"] == "embed"
        self.content = discord.ui.TextInput(label="Текст", style=discord.TextStyle.paragraph,
            default=data.get("text", ""), max_length=4000 if self.rich else 2000)
        self.add_item(self.content)
        if self.rich:
            self.caption = discord.ui.TextInput(label="Заголовок", default=data.get("title", ""), max_length=256)
            self.color = discord.ui.TextInput(label="Цвет HEX", default=f"{data.get('color', 0xb51e38):06X}", max_length=7)
            self.add_item(self.caption)
            self.add_item(self.color)
        self.attachment = discord.ui.FileUpload(required=False, max_values=1) if upload else None
        if self.attachment is not None:
            self.add_item(discord.ui.Label(text="Изображение", component=self.attachment))

    async def on_submit(self, interaction):
        data = {"text": self.content.value}
        if self.rich:
            value = self.color.value.strip().removeprefix("#")
            if not re.fullmatch(r"[0-9a-fA-F]{6}", value):
                raise ValueError("Введите цвет из шести HEX-символов.")
            data.update(title=self.caption.value, color=int(value, 16))
        files = self.attachment.values if self.attachment else []
        await self.callback(interaction, data, files[0] if files else None)


async def draft_modal(bot, interaction, scope, channel, data, source=None):
    actor, config = await access(bot, interaction, scope, "publish")
    await publication_channel(interaction.guild, actor, config, channel, card=data["kind"]=="embed")

    async def save(current, fields, file):
        await acknowledge(current)
        actor, config = await access(bot, current, scope, "publish")
        output = data | fields
        blob = None
        if file:
            output["filename"], blob = await managed_attachment(file)
        await publication_channel(current.guild, actor, config, channel, card=data["kind"]=="embed",
                                  media=bool(output.get("filename")))
        record = await bot.call("publication_draft", scope[0], scope[1], channel, output, blob,
            number=source["id"] if source else None, revision=source["revision"] if source else None)
        await draft_options(bot, current, scope, record["id"])

    await interaction.response.send_modal(PublicationForm(data, save, upload=True))


async def draft_options(bot, interaction, scope, number):
    _, config = await access(bot, interaction, scope, "publish")
    record = await bot.call("publication", scope[0], number)
    if record["actor"] != scope[1] or record["state"] != "draft":
        raise ValueError("Черновик недоступен.")
    data = record["content"]
    view = SafeView(timeout=900)

    async def preview(current):
        await publication_preview(bot, current, scope, number)

    async def edit(current):
        await draft_modal(bot, current, scope, record["channel"], data, record)

    async def roles(current):
        await select_mentions(bot, current, scope, record, 0)

    async def clear_attachment(current):
        await access(bot, current, scope, "publish")
        await bot.call("publication_draft", *scope, record["channel"], data | {"filename": None},
                       number=number, revision=record["revision"])
        await draft_options(bot, current, scope, number)

    async def cancel(current):
        await access(bot, current, scope, "publish")
        await bot.call("publication_begin", scope[0], number, scope[1], record["revision"], cancel=True)
        await publication_panel(bot, current, scope)

    show_button(view, "Предпросмотр", preview, primary=True)
    show_button(view, "Изменить", edit)
    if config["mentions"]:
        show_button(view, "Уведомить роли", roles)
    if data["filename"]:
        show_button(view, "Убрать вложение", clear_attachment)
    show_button(view, "Отмена", cancel)
    card=embed("СОЗДАТЬ СООБЩЕНИЕ",f"Канал публикации: <#{record['channel']}>\nТип: {KINDS[data['kind']]}")
    if data["kind"]=="embed":
        card.add_field(name="Заголовок",value=escaped(data["title"],240),inline=False)
    card.add_field(name="Текст",value=escaped(data["text"],500),inline=False)
    if data["kind"]=="embed":
        card.add_field(name="Цвет",value=f"#{data['color']:06X}")
    card.add_field(name="Изображение",value="Прикреплено" if data["filename"] else "Не прикреплено")
    card.add_field(name="Уведомить",value=" ".join(f"<@&{role}>" for role in data["mentions"]) or "Без уведомлений")
    await wizard_reply(interaction,None,view,embed=card)


async def select_mentions(bot, interaction, scope, record, offset):
    _, config = await access(bot, interaction, scope, "publish")
    data = record["content"]
    roles = sorted((role for role in interaction.guild.roles if role.id in config["mentions"]),
                   key=lambda role: (role.name.casefold(), role.id))
    options = roles[offset:offset+20]
    view = SafeView(timeout=900)
    if options:
        select = discord.ui.Select(placeholder="Разрешённые роли", min_values=0, max_values=min(10, len(options)),
            options=[discord.SelectOption(label=role.name[:100], value=str(role.id),
                     default=role.id in data["mentions"]) for role in options])

        async def apply(current):
            await access(bot, current, scope, "publish")
            chosen = sorted({int(key) for key in select.values} | (set(data["mentions"]) - {role.id for role in options}))
            await bot.call("publication_draft", *scope, record["channel"], data | {"mentions": chosen},
                           number=record["id"], revision=record["revision"])
            await draft_options(bot, current, scope, record["id"])

        select.callback = apply
        view.add_item(select)

    async def back(current):
        await draft_options(bot, current, scope, record["id"])

    if offset:
        show_button(view, "Предыдущая", lambda current: select_mentions(bot, current, scope, record, offset-20), row=1)
    if len(roles)>offset+20:
        show_button(view, "Далее", lambda current: select_mentions(bot, current, scope, record, offset+20), row=1)
    show_button(view, "Назад", back, row=1)
    await wizard_reply(interaction, None, view, embed=embed("УВЕДОМЛЕНИЯ", "Выберите роли для уведомления при публикации."))


async def publication_preview(bot, interaction, scope, number):
    actor, config = await access(bot, interaction, scope, "publish")
    row = await bot.call("publication", scope[0], number)
    if row["actor"] != scope[1] or row["state"] != "draft":
        raise ValueError("Черновик недоступен.")
    data = row["content"]
    channel = await publication_channel(interaction.guild, actor, config, row["channel"],
                                        card=data["kind"]=="embed", media=bool(row["media"]))
    await verify_mentions(interaction.guild, channel, config, data)
    view = SafeView(timeout=900)
    preview = message_payload(data, media=row["media"])
    display = preview["embed"] or discord.Embed(description=preview["content"], color=0xb51e38)
    display.set_footer(text=f"Предпросмотр · #{channel.name}")
    display.add_field(name="Канал назначения",value=f"<#{channel.id}>",inline=False)
    display.add_field(name="Уведомления при публикации",
        value=" ".join(f"<@&{role}>" for role in data["mentions"]) or "Без уведомлений",inline=False)

    async def back(current):
        await draft_options(bot, current, scope, number)

    async def send(current):
        await acknowledge(current)
        actor, config = await access(bot, current, scope, "publish")
        async with bot.event_lock(("publication", scope[0], number)):
            latest = await bot.call("publication", scope[0], number)
            channel = await publication_channel(current.guild, actor, config, latest["channel"],
                card=latest["content"]["kind"]=="embed", media=bool(latest["media"]))
            await verify_mentions(current.guild, channel, config, latest["content"])
            intent = await bot.call("publication_begin", scope[0], number, scope[1], row["revision"])
            outcome = await deliver_publication(bot, current.guild, intent)
        await publication_item(bot, current, scope, outcome["id"])

    async def cancel(current):
        await access(bot, current, scope, "publish")
        await bot.call("publication_begin", scope[0], number, scope[1], row["revision"], cancel=True)
        await publication_panel(bot, current, scope)

    show_button(view, "Изменить", back)
    show_button(view, "Опубликовать", send, primary=True)
    show_button(view, "Отмена", cancel)
    await wizard_reply(interaction, None, view, embed=display, file=preview.get("file"))


async def discover_message(channel, bot, row):
    since = datetime.fromtimestamp(row["sent"]-3, timezone.utc)
    async for message in channel.history(limit=100, after=since, oldest_first=False):
        if message.author.id == bot.user.id and str(getattr(message, "nonce", None)) == row["nonce"]:
            return message
    return None


async def deliver_publication(bot, guild, row, *, retry=False):
    state = row["state"]
    if state not in ("sending", "changing", "deleting"):
        return row
    if state == "sending":
        actor, config = await authorized(bot, guild, row["actor"], "publication", "publish")
        if not config["panel"]:
            raise ValueError("Канал управления больше не настроен.")
        await checked_channel(guild, config["panel"], closed=True)
        channel = await publication_channel(guild, actor, config, row["channel"],
            card=row["content"]["kind"]=="embed", media=bool(row["media"]))
        await verify_mentions(guild, channel, config, row["content"])
        try:
            message = await discover_message(channel, bot, row) if retry else None
            # Discord only guarantees nonce deduplication over a short interval. Past that
            # interval, keep an uncertain delivery pending unless the original is found.
            if message is None and (not retry or time.time() - row["sent"] < 55):
                message = await channel.send(**message_payload(row["content"], ping=True, media=row["media"]),
                                             nonce=row["nonce"])
            if message is not None:
                return await bot.call("publication_delivered", guild.id, row["id"], message.id)
        except (discord.Forbidden, discord.NotFound):
            if not retry:
                await bot.call("publication_unavailable", guild.id, row["id"])
                raise ValueError("Discord отказал в публикации. Черновик сохранён.") from None
        except (discord.HTTPException, OSError):
            LOG.warning("Публикация ожидает сверки Discord")
        return row
    change = (await bot.call("publication_changes", guild.id, row["id"]))[0]
    rights = "edit" if state=="changing" else "delete"
    actor, config = await authorized(bot, guild, change["actor"], "publication", rights)
    await checked_channel(guild, config["panel"], closed=True)
    channel = await publication_channel(guild, actor, config, row["channel"], card=change["content"]["kind"]=="embed")
    try:
        message = await channel.fetch_message(row["message"])
    except discord.NotFound:
        if state == "deleting":
            return await bot.call("publication_mutated", guild.id, row["id"], row["revision"])
        return await bot.call("publication_delivered", guild.id, row["id"], row["message"], missing=True)
    if message.author.id != bot.user.id or message.channel.id != channel.id:
        raise ValueError("Бот управляет только своими публикациями из этого мастера.")
    if state == "changing":
        await message.edit(**message_payload(change["content"], media_url=
            message.attachments[0].url if message.attachments else None))
    else:
        await message.delete()
    return await bot.call("publication_mutated", guild.id, row["id"], row["revision"])


async def reconcile_publications(bot, guild):
    for number in await bot.call("publication_pending", guild.id):
        try:
            async with bot.event_lock(("publication", guild.id, number)):
                await deliver_publication(bot, guild, await bot.call("publication", guild.id, number), retry=True)
        except (discord.HTTPException, OSError, ValueError):
            LOG.warning("Публикация или изменение ожидает проверки доступа Discord")


async def publication_history(bot, interaction, scope, query="", offset=0):
    actor, config = await access(bot, interaction, scope, None)
    from .rc12_discord import publication_filter
    channels=[channel.id for channel in await interaction.guild.fetch_channels()
              if publication_filter(interaction.guild,channel,actor,config) and channel.permissions_for(actor).read_message_history]
    rows = await bot.call("publication_history", *scope, query, offset=offset, channels=channels)
    view = SafeView(timeout=900)

    async def open_item(current, row):
        await publication_item(bot, current, scope, row["id"])

    async def search(current):
        assert_person(current, scope)

        async def apply(submitted, value):
            await publication_history(bot, submitted, scope, value)

        await search_form(current, apply, query)

    async def back(current):
        await publication_panel(bot, current, scope)

    async def turn(current, position):
        await publication_history(bot, current, scope, query, position)

    add_picker(view, "Открыть публикацию", rows[:8],
               lambda row: row["content"]["title"] or row["content"]["text"], open_item)
    paging(view, offset, len(rows)>8, turn)
    show_button(view, "Поиск", search, row=2)
    show_button(view, "Назад", back, row=2)
    text = "\n".join(f"{escaped(row['content']['title'] or row['content']['text'], 66)}"
                     f" · {STATE[row['state']]}\n<#{row['channel']}> · <t:{row['stamp']}:d>" for row in rows[:8])
    await wizard_reply(interaction, None, view, embed=embed("ИСТОРИЯ ПУБЛИКАЦИЙ", text or "Публикаций пока нет."))


async def publication_item(bot, interaction, scope, number):
    actor, config = await access(bot, interaction, scope, None)
    row = await bot.call("publication", scope[0], number)
    channel = await publication_channel(interaction.guild, actor, config, row["channel"])
    if not channel.permissions_for(actor).read_message_history:
        raise ValueError("История канала недоступна вашей роли.")
    if row["state"] == "draft":
        return await draft_options(bot, interaction, scope, number)
    view = SafeView(timeout=900)

    async def back(current):
        await publication_history(bot, current, scope)

    async def mutate(current, data=None):
        right = "delete" if data is None else "edit"
        actor, config = await access(bot, current, scope, right)
        await acknowledge(current)
        await publication_channel(current.guild, actor, config, row["channel"], card=row["content"]["kind"]=="embed")
        async with bot.event_lock(("publication", scope[0], number)):
            intent = await bot.call("publication_mutation", scope[0], number, scope[1], row["revision"], data)
            try:
                await deliver_publication(bot, current.guild, intent)
            except (discord.HTTPException, OSError):
                LOG.warning("Изменение публикации сохранено для повтора Discord")
        await publication_item(bot, current, scope, number)

    async def edit(current):
        await access(bot, current, scope, "edit")

        async def save(submitted, data, _):
            await mutate(submitted, row["content"] | data)

        await current.response.send_modal(PublicationForm(row["content"], save))

    async def remove(current):
        await access(bot, current, scope, "delete")
        confirmation = SafeView(timeout=900)
        show_button(confirmation, "Удалить сообщение", mutate, primary=True)
        show_button(confirmation, "Отмена", lambda clicked: publication_item(bot, clicked, scope, number))
        await wizard_reply(current, None, confirmation, embed=embed("УДАЛИТЬ ПУБЛИКАЦИЮ?", f"Канал: <#{row['channel']}>\nСообщение: {escaped(row['content']['title'] or row['content']['text'],120)}\nДействие останется в журнале."))

    if row["state"] == "published":
        view.add_item(discord.ui.Button(label="Перейти к сообщению",
            url=f"https://discord.com/channels/{row['guild']}/{row['channel']}/{row['message']}"))
        for right, title, action in (("edit", "Редактировать", edit), ("delete", "Удалить", remove)):
            if roles_of(actor).intersection(config[right]):
                show_button(view, title, action)
    show_button(view, "История публикаций", back)
    if row["state"] == "published" and roles_of(actor).intersection(config["publish"]):
        show_button(view,"Новое сообщение",lambda current:select_destination(bot,current,scope))
    caption = row["content"]["title"]
    text = f"**{STATE[row['state']]}**\nКанал: <#{row['channel']}>\n"
    if caption:
        text += f"**{escaped(caption, 160)}**\n"
    text += escaped(row["content"]["text"], 800)
    await wizard_reply(interaction, None, view, embed=embed("ОПУБЛИКОВАНО" if row["state"]=="published" else "ПУБЛИКАЦИЯ", text))
