"""Named persistent panels with an explicit catalog of safe command adapters."""
import json

import discord

from .personnel import clean_text

ADAPTERS = {
    "leave": "Мой отпуск",
    "discipline": "Дисциплина",
    "staff_statistics": "Статистика руководства",
    "publication": "Публикации",
    "help": "Помощь",
    "regular": "Создать сбор",
    "capt": "Создать капт",
    "upcoming": "Предстоящие сборы",
    "roster": "Состав мероприятия",
    "manage_event": "Управление мероприятием",
    "contract": "Файл выплаты за сбор",
    "restore_event": "Восстановить публикацию сбора",
    "personal_record": "Моё личное дело",
    "finance": "Финансы",
    "recruitment_stats": "Моя статистика рекрутинга",
    "statistics": "Статистика мероприятий",
    "template_use": "Применить шаблон сбора",

}

DIRECT_COMMANDS = {
    "regular": "сбор", "capt": "капт", "upcoming": "сборы", "personal_record": "личное_дело",
    "finance": "финансы", "recruitment_stats": "рекрутер", "statistics": "статистика",
}
EVENT_COMMANDS = {"roster": "состав", "manage_event": "управление", "contract": "выплата",
                  "restore_event": "опубликовать_сбор"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS rc13_custom_panels(
    guild INTEGER NOT NULL, id TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1,
    active INTEGER NOT NULL DEFAULT 1, config TEXT NOT NULL, message INTEGER,
    PRIMARY KEY(guild,id));
"""


def panel_spec(data, guild):
    if type(data) is not dict or set(data) != {"title", "description", "color", "channel", "roles", "buttons"}:
        raise ValueError("Неверный формат панели.")
    title = clean_text(data["title"], 100, "Заголовок")
    description = clean_text(data["description"], 1500, "Описание", minimum=0)
    color, channel, roles, buttons = (data[key] for key in ("color", "channel", "roles", "buttons"))
    if type(color) is not int or not 0 <= color <= 0xffffff or type(channel) is not int or not 0 < channel < 2**63:
        raise ValueError("Выберите цвет и текстовый канал.")
    if (type(roles) is not list or len(roles) > 20
            or any(type(role) is not int or not 0 < role < 2**63 or role == guild for role in roles)):
        raise ValueError("Укажите роли Discord, кроме @everyone.")
    if type(buttons) is not list or not 1 <= len(buttons) <= 5:
        raise ValueError("Добавьте от одной до пяти кнопок.")
    result = []
    for button in buttons:
        if type(button) is not dict or set(button) != {"adapter", "label"} or button["adapter"] not in ADAPTERS:
            raise ValueError("Команда не поддерживается конструктором.")
        result.append({"adapter": button["adapter"], "label": clean_text(button["label"], 80, "Кнопка")})
    return {"title": title, "description": description, "color": color, "channel": channel,
            "roles": sorted(set(roles)), "buttons": result}


class CustomPanels:
    def migrate_custom_panels(self):
        with self.db() as db:
            db.executescript(SCHEMA)

    def custom_panels(self, guild=None):
        with self.db() as db:
            return [dict(row) | {"config": json.loads(row["config"])} for row in db.execute(
                "SELECT * FROM rc13_custom_panels WHERE active=1 AND (? IS NULL OR guild=?) ORDER BY id", (guild, guild))]

    def custom_panel(self, guild, panel, include_disabled=False):
        with self.db() as db:
            row = db.execute("SELECT * FROM rc13_custom_panels WHERE guild=? AND id=? AND (active=1 OR ?)",
                             (guild, panel, include_disabled)).fetchone()
            return dict(row) | {"config": json.loads(row["config"])} if row else None

    def custom_panel_save(self, guild, panel, revision, data, message):
        with self.db() as db:
            if revision is None:
                db.execute("INSERT INTO rc13_custom_panels(guild,id,config,message) VALUES(?,?,?,?)",
                           (guild, panel, json.dumps(data, ensure_ascii=False), message))
            elif not db.execute("""UPDATE rc13_custom_panels SET config=?,message=?,revision=revision+1
                WHERE guild=? AND id=? AND revision=? AND active=1""",
                                (json.dumps(data, ensure_ascii=False), message, guild, panel, revision)).rowcount:
                raise ValueError("Панель уже изменена.")

    def custom_panel_disable(self, guild, panel, revision):
        with self.db() as db:
            if not db.execute("""UPDATE rc13_custom_panels SET active=0,revision=revision+1
                WHERE guild=? AND id=? AND revision=? AND active=1""", (guild, panel, revision)).rowcount:
                raise ValueError("Панель уже изменена.")


async def invoke_adapter(bot, interaction, adapter, *, authorize=None):
    scope = (interaction.guild_id, interaction.user.id)
    if adapter == "leave":
        from .leave_discord import leave_menu
        await leave_menu(bot, interaction)
    elif adapter == "discipline":
        from .discipline_discord import discipline_panel
        await discipline_panel(bot, interaction, scope)
    elif adapter == "staff_statistics":
        from .staff_statistics import show_staff_statistics
        await show_staff_statistics(bot, interaction, scope[1])
    elif adapter == "publication":
        from .publication_discord import publication_panel
        await publication_panel(bot, interaction, scope)
    elif adapter == "help":
        from .help_discord import show_help
        await show_help(bot, interaction)
    elif adapter in DIRECT_COMMANDS:
        await bot.tree.get_command(DIRECT_COMMANDS[adapter]).callback(interaction)
    elif adapter in EVENT_COMMANDS or adapter == "template_use":
        from .personnel_discord import Form

        async def submit(current, value):
            if (current.guild_id, current.user.id) != scope or authorize is None:
                raise ValueError("Откройте собственную панель.")
            await authorize(current)
            if adapter == "template_use":
                action = discord.app_commands.Choice(name="Применить", value="use")
                await bot.tree.get_command("шаблон").callback(current, action, value)
            else:
                if not value.isascii() or not value.isdecimal() or not 0 < int(value) < 2**63:
                    raise ValueError("Введите корректный номер мероприятия.")
                await bot.tree.get_command(EVENT_COMMANDS[adapter]).callback(current, int(value))

        label, limit = ("Название шаблона", 80) if adapter == "template_use" else ("Номер мероприятия", 19)
        await interaction.response.send_modal(Form(ADAPTERS[adapter], [(label, "", limit, True)], submit))
    else:
        raise ValueError("Операция недоступна.")


def panel_view(bot, panel, config, revision):
    from .control import SafeView, add_button

    view = SafeView(timeout=None)
    async def authorize(interaction, message_id=None):
        guild = interaction.guild
        if guild is None:
            raise ValueError("Панель доступна только на сервере.")
        await bot.require_guild(guild.id)
        saved = await bot.call("custom_panel", guild.id, panel)
        message = message_id if message_id is not None else getattr(interaction.message, "id", None)
        if (not saved or saved["revision"] != revision or saved["message"] != message
                or saved["config"]["channel"] != interaction.channel_id):
            raise ValueError("Откройте действующую панель.")
        roles = saved["config"]["roles"]
        member = await guild.fetch_member(interaction.user.id)
        if member.bot or member.pending or member.is_timed_out() or (
                roles and not set(roles).intersection(role.id for role in member.roles)):
            raise ValueError("У вашей роли нет доступа к панели.")
        return saved

    for index, entry in enumerate(config["buttons"]):
        async def click(interaction, index=index):
            saved = await authorize(interaction)

            async def recheck(current):
                await authorize(current, saved["message"])

            await invoke_adapter(bot, interaction, saved["config"]["buttons"][index]["adapter"], authorize=recheck)

        add_button(view, entry["label"], click, custom_id=f"cramer:panel:{panel}:{revision}:{index}")
    return view


async def publish_custom_panel(bot, guild, panel, revision, spec):
    from .channels import configured_text_channel
    from .service_discord import upsert_message

    data = panel_spec(spec, guild.id)
    # The UI supplies a stable request ID for recovery if Discord responded before SQLite committed.
    if not isinstance(panel, str) or len(panel) != 32:
        raise ValueError("Неверный ID панели.")
    try:
        if bytes.fromhex(panel).hex() != panel:
            raise ValueError
    except ValueError:
        raise ValueError("Неверный ID панели.") from None
    async with bot.event_lock(("custom-panel", guild.id, panel)):
        old = await bot.call("custom_panel", guild.id, panel, True)
        if old and not old["active"]:
            raise ValueError("Панель удалена. Создайте новую панель.")
        if old and revision is None and old["config"] == data:
            return old
        if (old["revision"] if old else None) != revision:
            raise ValueError("Панель изменилась. Обновите список.")
        channel = await configured_text_channel(bot, guild, data["channel"], "панели")
        if set(data["roles"]) - {role.id for role in await guild.fetch_roles()}:
            raise ValueError("Одна из ролей недоступна на выбранном сервере.")
        marker = f"cramer:custom-panel:{panel}"
        embed = discord.Embed(title=data["title"], description=data["description"], color=data["color"])
        embed.set_footer(text=marker)

        async def save(message):
            await bot.call("custom_panel_save", guild.id, panel, revision, data, message)

        previous = {"message": old["message"], "channel": old["config"]["channel"]} if old else None
        await upsert_message(bot, channel, embed, panel_view(bot, panel, data, (revision or 0)+1), marker, previous, save)
        return await bot.call("custom_panel", guild.id, panel)
