"""Persistent entry into private leadership statistics."""
import time

from .control import SafeView, add_button, card, wizard_reply
from .personnel_discord import Form
from .service_discord import validate_panel
from .workspace import month_window, percentage


async def check_statistics(bot, interaction):
    from .personnel_discord import checked_channel

    staff = getattr(bot, "staff_access_api", None)
    if not staff or not await staff.authorize(interaction.guild_id, interaction.user.id):
        raise ValueError("Статистика доступна владельцу, Deputy и Leader.")
    await checked_channel(interaction.guild, interaction.channel_id, closed=True)


def statistics_staff_view(bot):
    async def open_stats(interaction):
        await validate_panel(bot, interaction, "staff_statistics")
        await show_staff_statistics(bot, interaction, interaction.user.id)

    view = SafeView(timeout=None)
    add_button(view, "Открыть статистику", open_stats, custom_id="cramer:staff-statistics:open")
    return view


async def show_staff_statistics(bot, interaction, actor, days=None, member=None):
    if interaction.user.id != actor:
        raise ValueError("Откройте своё меню статистики.")
    await check_statistics(bot, interaction)
    guild = interaction.guild_id
    end = int(time.time())
    if days is None:
        settings = await bot.call("settings", guild)
        start, end = month_window(settings["zone"])
        end -= 1
        title = "Статистика · текущий месяц"
    else:
        start = end - days * 86400
        title = f"Статистика · {days} дн."
    summary = await bot.call("attendance_summary", guild, start, end, member=member)
    battles = await bot.call("capt_statistics", guild, start, end, member=member)
    embed = card(title, f"Участник: <@{member}>" if member else "Общие показатели семьи")
    for kind, label in (("regular", "Мероприятия"), ("capt", "Капты")):
        row = summary[kind]
        embed.add_field(name=label, value=f"Явка {percentage(row['rate'])} · Фактических посещений {row['visits']}",
                        inline=False)
    embed.add_field(name="Результаты каптов", value=f"Побед: {battles['win']} · Поражений: {battles['loss']}")
    view = SafeView(timeout=600)
    for span, label in ((None, "Текущий месяц"), (7, "7 дней"), (30, "30 дней"), (90, "90 дней")):
        async def select(current, span=span):
            await show_staff_statistics(bot, current, actor, span, member)
        add_button(view, label, select)

    async def search(current):
        if current.user.id != actor:
            raise ValueError("Откройте своё меню статистики.")
        await check_statistics(bot, current)

        async def submit(submitted, value):
            if submitted.user.id != actor:
                raise ValueError("Откройте своё меню статистики.")
            await check_statistics(bot, submitted)
            rows = await bot.call("directory", guild)
            matches = {row["member"] for row in rows if row["family"]
                       and value in (str(row["member"]), row["static_id"])}
            if len(matches) != 1:
                raise ValueError("Участник не найден или Static ID неоднозначен.")
            await show_staff_statistics(bot, submitted, actor, days, matches.pop())

        await current.response.send_modal(Form("Найти участника", [("Discord ID или Static ID", "", 20, True)], submit))

    async def overview(current):
        await show_staff_statistics(bot, current, actor, days)

    add_button(view, "Найти участника", search, row=1)
    if member is not None:
        add_button(view, "Общая статистика", overview, row=1)
    await wizard_reply(interaction, None, view, embed=embed)
