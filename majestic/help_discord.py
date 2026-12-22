"""Private searchable command guide using the registered Discord command tree."""
import discord

from .control import SafeModal, SafeView, add_button, reply

GUIDE = {
    "отпуск": ("Семья", "Действующая семейная роль; публикация только владельцем", "/отпуск"),
    "состав": ("Участник", "Приватный список участников мероприятия на этом сервере", "/состав номер:123"),
    "сборы": ("Участник", "На включённом сервере", "/сборы"),
    "статистика": ("Участник", "Участник видит свои итоги, коллер и выше — также общие и чужие", "/статистика дней:30"),
    "личное_дело": ("Участник", "Свои данные доступны участнику, чужие и редактирование — коллеру или выше", "/личное_дело"),
    "код_привязки": ("Участник", "На включённом сервере, код выдаётся владельцу аккаунта", "/код_привязки"),
    "помощь": ("Участник", "На включённом сервере", "/помощь"),
    "сбор": ("Коллер / модератор", "Коллер и выше", "/сбор"),
    "капт": ("Коллер / модератор", "Коллер и выше, нужен канал каптов", "/капт"),
    "управление": ("Коллер / модератор", "Создатель, руководство или модератор конкретного сбора", "/управление номер:123"),
    "изменить_сбор": ("Коллер / модератор", "Создатель, руководство или модератор активного сбора", "/изменить_сбор номер:123 название:БАНК"),
    "опубликовать_сбор": ("Коллер / модератор", "Управляющий активным сбором без публикации", "/опубликовать_сбор номер:123"),
    "закрыть_сбор": ("Коллер / модератор", "Создатель или руководство", "/закрыть_сбор номер:123 действие:Завершить"),
    "шаблон": ("Коллер / модератор", "Коллер применяет, руководство сохраняет, копирует и удаляет", "/шаблон действие:Применить название:БАНК"),
    "рекрутер": ("Рекрутер", "Рекрутер или руководство. Общая сводка ограничена руководством", "/рекрутер"),
    "финансы": ("Руководство", "Настроенная финансовая роль и закрытый канал выплат", "/финансы"),
    "выплата": ("Руководство", "Создатель завершённого сбора или руководство", "/выплата номер:123"),
    "дисциплина": ("Руководство", "Настроенная роль и закрытый канал дисциплины", "/дисциплина"),
    "сообщение": ("Руководство", "Настроенная роль публикации и закрытый канал управления", "/сообщение"),
    "настройки": ("Владелец", "Системный владелец Cramer", "/настройки пояс:Europe/Moscow"),
    "центр_управления": ("Владелец", "Системный владелец Cramer", "/центр_управления"),
    "премия_исправить": ("Владелец", "Системный владелец с настроенной финансовой ролью", "/премия_исправить"),
}


class SearchHelp(SafeModal, title="Поиск команды"):
    query = discord.ui.TextInput(label="Команда или назначение", max_length=100, required=False)

    def __init__(self, guide):
        super().__init__()
        self.guide = guide

    async def on_submit(self, interaction):
        await self.guide.check(interaction)
        await show_help(self.guide.bot, interaction, query=self.query.value)


class HelpView(SafeView):
    def __init__(self, bot, owner, guild, category, query):
        super().__init__(timeout=300)
        self.bot, self.owner, self.guild = bot, owner, guild
        commands = {command.name: command for command in bot.tree.get_commands()}
        categories = list(dict.fromkeys(item[0] for item in GUIDE.values()))
        groups = discord.ui.Select(placeholder="Категория", options=[
            discord.SelectOption(label="Все категории", value="all", default=not category),
            *(discord.SelectOption(label=group, value=group, default=group == category) for group in categories),
        ])

        async def selected_group(interaction):
            await self.check(interaction)
            chosen = groups.values[0]
            await show_help(bot, interaction, category=None if chosen == "all" else chosen, query=query)

        groups.callback = selected_group
        self.add_item(groups)
        matches = [name for name, (group, rights, _) in GUIDE.items() if name in commands
                   and (not category or category == group)
                   and query.strip().lstrip("/").casefold() in f"{name} {commands[name].description} {rights}".casefold()]
        self.matches = matches
        if matches:
            picker = discord.ui.Select(placeholder="Открыть карточку команды", options=[
                discord.SelectOption(label=f"/{name}", value=name, description=commands[name].description[:100])
                for name in matches])
            async def selected_command(interaction):
                await self.check(interaction)
                command = commands[picker.values[0]]
                _, rights, example = GUIDE[command.name]
                parameters = "\n".join(f"• {parameter.display_name} — {'обязательный' if parameter.required else 'необязательный'}"
                                       for parameter in command.parameters) or "Без параметров"
                await reply(interaction, f"**/{command.name}**\n{command.description}\n**Доступ:** {rights}\n"
                            f"**Параметры**\n{parameters}\n**Пример:** `{example}`\n"
                            "При отказе обратитесь к владельцу или руководству своего сервера.", self)
            picker.callback = selected_command
            self.add_item(picker)

        async def search(interaction):
            await self.check(interaction)
            await interaction.response.send_modal(SearchHelp(self))
        add_button(self, "Поиск", search)

    async def check(self, interaction):
        if (interaction.user.id, interaction.guild_id) != (self.owner, self.guild):
            raise ValueError("Откройте свою справку командой /помощь.")
        await self.bot.require_guild(self.guild)


async def show_help(bot, interaction, *, category=None, query=""):
    await bot.require_guild(interaction.guild_id)
    view = HelpView(bot, interaction.user.id, interaction.guild_id, category, query)
    text = (f"**Справочник Cramer Helper** · команд найдено: {len(view.matches)}\n"
            "Выберите категорию или откройте карточку команды для проверки доступа.")
    # Keep the initial slash response compatible with existing embed clients.
    sender = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
    await sender(embed=discord.Embed(title="Справочник Cramer Helper", description=text), view=view, ephemeral=True)
