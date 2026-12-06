import asyncio
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import discord
from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandStart
from aiogram.types import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup

from .control import NOTICES

LOG = logging.getLogger(__name__)


class Telegram:
    def __init__(self, discord_bot, token, state):
        self.discord = discord_bot
        self.client = Bot(token)
        self.router = Dispatcher()
        self.state = state
        self.router.message.register(self.help, CommandStart(), F.chat.type == "private")
        self.router.message.register(self.link, Command("link"), F.chat.type == "private")
        self.router.message.register(self.events, Command("events"), F.chat.type == "private")
        self.router.message.register(self.stats, Command("stats"), F.chat.type == "private")
        self.router.callback_query.register(self.action, F.data.startswith("gp:"))

    async def run(self):
        notifier = asyncio.create_task(self.notifications())
        try:
            self.state("Подключение")
            await self.client.get_me()
            await self.client.set_my_commands([
                BotCommand(command="events", description="Активные сборы"),
                BotCommand(command="stats", description="Личная статистика"),
                BotCommand(command="link", description="Привязать Discord"),
            ])
            self.state("Подключён")
            await self.router.start_polling(self.client, handle_signals=False, close_bot_session=False)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            LOG.warning("Подключение Telegram остановлено (%s)", type(exc).__name__)
            self.state("Ошибка подключения")
        finally:
            notifier.cancel()
            await asyncio.gather(notifier, return_exceptions=True)
            await self.client.session.close()
            if self.discord.telegram is self:
                self.discord.telegram = None

    async def help(self, message):
        await message.answer("Cramer Helper\n/link КОД — привязка из /код_привязки в Discord\n"
                             "/events — активные сборы\n/stats — личная статистика")

    async def link(self, message, command):
        code = (command.args or "").strip()
        account = await self.discord.call("consume_code", code, message.from_user.id) if len(code) == 32 else None
        await message.answer("Discord привязан." if account else "Код недействителен или аккаунт уже привязан.")

    async def identity(self, telegram, event=None):
        link = await self.discord.call("linked", telegram=telegram)
        if not link:
            raise ValueError("Сначала привяжите Discord через /link КОД.")
        if event is None:
            return link["discord"]
        guild = self.discord.get_guild(event["guild"])
        if not self.discord.is_ready() or not guild or not await self.discord.call("guild_enabled", event["guild"]):
            raise ValueError("Сервер Discord сейчас недоступен.")
        try:
            member = await guild.fetch_member(link["discord"])
        except discord.HTTPException:
            raise ValueError("Членство в Discord не подтверждено.") from None
        if member.bot or member.pending:
            raise ValueError("Участие в семье не подтверждено.")
        return guild, member

    async def available(self, event, member):
        cfg = await self.discord.call("registration", event["id"])
        ids = {role.id for role in member.roles}
        settings = await self.discord.call("settings", event["guild"])
        family = settings.get("family_roles", [])
        return (not family or bool(ids.intersection(family))) and (
            not cfg["roles"] or bool(ids.intersection(cfg["roles"])))

    async def render(self, event, member):
        rows = await self.discord.call("lineup", event["id"])
        config = await self.discord.call("registration", event["id"])
        settings = await self.discord.call("settings", event["guild"])
        start = datetime.fromtimestamp(event["starts"], ZoneInfo(settings["zone"]))
        entry = next((row for row in rows if row["member"] == member), None)
        status = ("Резерв" if entry["reserved"] else "Основной состав") if entry else "Нет записи"
        state = {"cancelled": "Отменён", "completed": "Завершён"}.get(event["state"],
                "Запись закрыта" if config["closed"] else "Запись открыта")
        text = (f"CRAMER | {event['title']} · №{event['id']:03d}\n{event['description']}\n"
                f"{start:%d.%m.%Y %H:%M %Z} · {event['place']}\n{state}\n"
                f"Основной состав · {sum(not row['reserved'] for row in rows)}/{config['capacity']}\n"
                f"Ваш статус · {status}")
        buttons = []
        if event["state"] == "active" and not config["closed"]:
            buttons.append([InlineKeyboardButton(text=label, callback_data=f"gp:{event['id']}:{key}")
                            for label, key in (("Присоединиться", "join"), ("Покинуть", "leave"))])
        if event["message"]:
            buttons.append([InlineKeyboardButton(text="Открыть объявление Discord",
                url=f"https://discord.com/channels/{event['guild']}/{event['channel']}/{event['message']}")])
        return text, InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else None

    async def send_card(self, event, chat, member):
        text, keyboard = await self.render(event, member)
        existing = next((row for row in await self.discord.call("cards", event["id"]) if row["chat"] == chat), None)
        if existing:
            try:
                await self.client.edit_message_text(text, chat_id=chat, message_id=existing["message"],
                                                    reply_markup=keyboard)
                return
            except TelegramAPIError as exc:
                if "message is not modified" in str(exc):
                    return
        message = await self.client.send_message(chat, text, reply_markup=keyboard)
        await self.discord.call("cards", event["id"], chat, message.message_id)

    async def events(self, message):
        try:
            await self.identity(message.from_user.id)
        except ValueError as exc:
            await message.answer(str(exc))
            return
        found = 0
        for event in await self.discord.call("events", None, True):
            try:
                _, member = await self.identity(message.from_user.id, event)
            except ValueError:
                continue
            if await self.available(event, member):
                await self.send_card(event, message.chat.id, member.id)
                found += 1
                if found >= 10:
                    break
        if not found:
            await message.answer("Нет активных сборов, доступных для вашего аккаунта Discord.")

    async def stats(self, message):
        try:
            member = await self.identity(message.from_user.id)
        except ValueError as exc:
            await message.answer(str(exc))
            return
        sections = []
        for guild in self.discord.guilds:
            try:
                _, account = await self.identity(message.from_user.id, {"guild": guild.id})
            except ValueError:
                continue
            settings = await self.discord.call("settings", guild.id)
            family = settings.get("family_roles", [])
            if family and not {role.id for role in account.roles}.intersection(family):
                continue
            rows = [row for row in await self.discord.call("report", guild.id, 30, member) if row["state"] == "completed" and row["eligible"]]
            count = sum(row["present"] for row in rows)
            rate = f"{count / len(rows):.1%}" if rows else "Нет статистики"
            sections.append(f"{guild.name} · Доступно: {len(rows)} · Посещено: {count} · {rate}")
        await message.answer(("Последние 30 дней\n" + "\n".join(sections))[:4000] if sections
                             else "Нет доступных серверов.")

    async def action(self, query):
        try:
            _, identifier, action = query.data.split(":")
            event = await self.discord.call("event", int(identifier))
            if not event or action not in ("join", "leave"):
                raise ValueError("Сбор недоступен.")
            guild, member = await self.identity(query.from_user.id, event)
            if action == "join" and not await self.available(event, member):
                raise ValueError("Ваши роли не дают права записаться.")
            answer = await self.discord.player_action(guild, event["id"], member, action)
        except ValueError as exc:
            answer = str(exc)
        await query.answer(answer[:180], show_alert=True)

    async def announce(self, event):
        # Announcements are queued outside Discord interactions, sharing the same account IDs.
        if event["message"]:
            await self.discord.call("notify_announcement", event["id"])

    async def refresh(self, event):
        for item in await self.discord.call("cards", event["id"]):
            link = await self.discord.call("linked", telegram=item["chat"])
            if link:
                try:
                    _, member = await self.identity(item["chat"], event)
                except ValueError:
                    continue
                if not await self.available(event, member):
                    continue
                text, keyboard = await self.render(event, link["discord"])
                try:
                    await self.client.edit_message_text(text, chat_id=item["chat"], message_id=item["message"],
                                                        reply_markup=keyboard)
                except TelegramAPIError:
                    continue

    async def notifications(self):
        while True:
            if self.discord.is_ready():
                for item in await self.discord.call("notifications", "telegram"):
                    link = await self.discord.call("linked", discord=item["member"])
                    if not link:
                        continue
                    try:
                        event = await self.discord.call("event", item["event"])
                        if not event or not await self.discord.call("guild_enabled", event["guild"]):
                            continue
                        _, member = await self.identity(link["telegram"], event)
                        if not await self.available(event, member):
                            continue
                        if item["kind"] == "announcement":
                            await self.send_card(event, link["telegram"], member.id)
                        else:
                            kind = item["kind"]
                            if kind.startswith("start:"):
                                slot = int(kind.split(":")[1])
                                text = f"Начало через {slot} мин." if slot else "Сбор начинается."
                            else:
                                text = NOTICES[kind]
                            await self.client.send_message(link["telegram"], f"CRAMER · Сбор №{item['event']}\n{text}")
                    except (TelegramAPIError, ValueError):
                        LOG.info("Уведомление Telegram недоступно")
            await asyncio.sleep(5)
