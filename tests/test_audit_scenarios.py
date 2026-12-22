import asyncio
import gc
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, patch

import discord

from majestic.bot import EventView, FamilyBot
from majestic.control import ControlView, EventControl, submit_event
from majestic.store import Store
from test_discord_inventory import Gateway, guild_payload


class Interaction:
    def __init__(self, guild, user, source=500):
        self.guild = guild
        self.guild_id = guild.id
        self.user = user
        self.channel = guild.get_channel(guild.id+10)
        self.channel_id = getattr(self.channel,"id",None)
        self.message = Obj(id=source)
        self.response = Obj(is_done=lambda: self.deferred, defer=AsyncMock(side_effect=self.mark_deferred),
                            send_message=AsyncMock(), send_modal=AsyncMock(), edit_message=AsyncMock())
        self.followup = Obj(send=AsyncMock())
        self.deferred = False

    async def mark_deferred(self, **kwargs):
        self.deferred = True

    def response_view(self):
        return self.response.send_message.call_args.kwargs["view"]


class AuditScenarios(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name)/"audit.sqlite")
        self.guild, self.foreign = Gateway(self.store, [
            guild_payload(100, "Alpha"), guild_payload(200, "Beta")]).guilds
        self.admin = self.guild.get_member(92)
        self.member = self.guild.get_member(93)
        self.store.update_settings(100, family_roles=[101], access={"admin": [102]}, channels={"public": 110, "control": 119})
        self.store.save_owner_id(self.admin.id)
        self.store.update_settings(200, zone="UTC")

    def create(self, guild=100, organizer=92, players=((92, "Caller"), (93, "Player"))):
        return self.store.create(guild=guild, channel=guild+10, organizer=organizer, role=0, title="Сбор",
                                 description="", starts=int(time.time())+600, place="", kind="Сбор",
                                 mandatory=False, emergency=False, members=players)

    def test_all_application_command_callbacks(self):
        async def run():
            async with FamilyBot(self.store) as bot:
                invoked = set()
                async def command(name, *args, user=None, **kwargs):
                    invoked.add(name)
                    interaction = Interaction(self.guild, user or self.admin)
                    await bot.tree.get_command(name).callback(interaction, *args, **kwargs)
                    return interaction
                modal = await command("сбор")
                self.assertEqual(len(bot.tree.get_command("сбор").parameters), 0)
                view=modal.response_view()
                self.assertEqual(len(view.children),5)
                self.assertIn("5",[option.value for option in view.children[0].options])
                edit = AsyncMock()
                async def history(**kwargs):
                    for item in ():
                        yield item
                channel = Obj(get_partial_message=lambda _: Obj(edit=edit), history=history,
                              guild=self.guild, send=AsyncMock(return_value=Obj(id=701)))
                with patch.object(discord.TextChannel, "send", new=AsyncMock(return_value=Obj(id=700))) as send:
                    draft = Interaction(self.guild, self.admin)
                    await submit_event(bot, draft, "Публикация", "Через 15", 30, "")
                    await draft.response_view().children[0].callback(Interaction(self.guild,self.admin))
                    send.assert_awaited_once()
                await command("капт")
                with self.assertRaisesRegex(ValueError,"завершённого"):
                    await command("выплата",self.store.events(100)[0]["id"])
                event, = self.store.events(100)
                self.assertEqual(event["message"], 700)
                number = event["id"]
                other = self.create()
                with patch.object(bot, "channel", return_value=channel):
                    await command("опубликовать_сбор", other)
                    self.assertEqual(self.store.event(other)["message"], 701)
                    await command("сборы")
                    await command("состав", number)
                    await command("изменить_сбор", number, название="Правка")
                    await command("закрыть_сбор", number, discord.app_commands.Choice(name="Завершить", value="completed"))
                self.assertEqual(self.store.event(number)["title"], "Правка")
                self.assertEqual(self.store.event(number)["state"], "completed")
                self.assertIsNone(edit.call_args.kwargs["view"])
                self.assertEqual(channel.send.await_count, 1)
                await command("статистика", user=self.member)
                await command("настройки", пояс="Europe/Berlin")
                self.assertEqual(self.store.settings(200)["zone"], "UTC")
                with self.assertRaisesRegex(ValueError, "владельцу"):
                    await command("настройки", пояс="UTC", user=self.member)
                await command("помощь")
                await command("код_привязки")
                with patch("majestic.control.update_panel", new=AsyncMock()) as panel:
                    await command("центр_управления")
                    panel.assert_not_awaited()
                await command("управление", other)
                await command("шаблон", discord.app_commands.Choice(name="Сохранить", value="save"), "Мой", other)
                await command("шаблон", discord.app_commands.Choice(name="Копировать", value="copy"), "Копия", источник="Мой")
                applied = await command("шаблон", discord.app_commands.Choice(name="Применить", value="use"), "Копия")
                applied.response.send_modal.assert_awaited_once()
                deletion = await command("шаблон", discord.app_commands.Choice(name="Удалить", value="delete"), "Копия")
                await deletion.response_view().children[0].callback(Interaction(self.guild, self.admin))
                self.assertNotIn("Копия", self.store.templates(100))
                await command("личное_дело", user=self.member)
                self.store.update_settings(100, finance={"roles": [102]}, recruitment={"recruiter_roles": [102]})
                with patch.object(type(self.guild), "fetch_member", new=AsyncMock(return_value=self.admin)):
                    with self.assertRaisesRegex(ValueError,"закрытом канале"):
                        await command("финансы")
                bonus = await command("премия_исправить")
                bonus.response.send_message.assert_awaited_once()
                recruiter = await command("рекрутер")
                recruiter.response.send_message.assert_awaited_once()
                for new_command in ("сообщение","дисциплина"):
                    with self.assertRaisesRegex(ValueError,"отключена|доступа"):
                        await command(new_command)
                with patch("majestic.leave_discord.leave_menu", new_callable=AsyncMock) as leave_menu:
                    await command("отпуск")
                    leave_menu.assert_awaited_once()
                self.assertIsNone(bot.tree.get_command("анкета_фото"))
                self.assertEqual(invoked, {item.name for item in bot.tree.get_commands()})
        asyncio.run(run())

    def test_discord_component_flows_retry_and_no_public_spam(self):
        async def run():
            async with FamilyBot(self.store) as bot:
                number = self.create()
                self.store.message(number, 700)
                self.store.panel(100, 119, 500)
                self.store.set_registration(number, 92, capacity=2, voice=111)
                edit = AsyncMock()
                channel = Obj(get_partial_message=lambda _: Obj(edit=edit), send=AsyncMock())
                with patch.object(bot, "channel", return_value=channel):
                    public = EventView(bot, number)
                    buttons = {item.custom_id.rsplit(":",1)[1]: item for item in public.children}
                    edit.side_effect = OSError("test disconnect")
                    await buttons["join"].callback(Interaction(self.guild, self.member))
                    self.assertIn(number, bot.dirty)
                    self.assertEqual(len(self.store.lineup(number)), 1)
                    edit.side_effect = None
                    await bot.reminders.coro(bot)
                    self.assertNotIn(number, bot.dirty)
                    await buttons["ready"].callback(Interaction(self.guild, self.member))
                    self.assertTrue(self.store.lineup(number)[0]["present"])
                    await buttons["leave"].callback(Interaction(self.guild, self.member))
                    self.assertFalse(self.store.lineup(number))
                    await buttons["join"].callback(Interaction(self.foreign, self.foreign.get_member(93)))
                    self.assertFalse(self.store.lineup(number))
                    channel.send.assert_not_awaited()
                for button in ControlView(bot).children:
                    await button.callback(Interaction(self.guild, self.admin))
                stale = ControlView(bot).children[0]
                with self.assertRaisesRegex(ValueError, "действующую"):
                    await stale.callback(Interaction(self.guild, self.admin, source=499))
                actions = EventControl(bot, number)
                for button in actions.children:
                    if not isinstance(button, discord.ui.Button):
                        continue
                    interaction = Interaction(self.guild, self.admin)
                    await button.callback(interaction)
                    if button.label in ("Закрыть с тегом", "Закрыть бесшумно", "Открыть регистрацию",
                                        "Отменить сбор"):
                        await interaction.response_view().children[0].callback(Interaction(self.guild, self.admin))
                self.assertEqual(self.store.event(number)["state"], "cancelled")
                self.assertFalse(any(row["present"] for row in self.store.report(100)))
        asyncio.run(run())

    def test_discord_network_failures_keep_records_and_report_permissions(self):
        async def run():
            async with FamilyBot(self.store) as bot:
                command = bot.tree.get_command("сбор")
                interaction = Interaction(self.guild, self.admin)
                with patch.object(discord.TextChannel, "send", new=AsyncMock(side_effect=OSError("offline"))):
                    await submit_event(bot, interaction, "Сохранённый сбор", "Через 15", 30, "")
                    confirmed = Interaction(self.guild,self.admin)
                    await interaction.response_view().children[0].callback(confirmed)
                event, = self.store.events(100)
                self.assertFalse(event["message"])
                self.assertIn("СОХРАНЕНО",confirmed.followup.send.call_args.kwargs["embed"].title)

                forbidden = discord.Forbidden(Obj(status=403, reason="Forbidden"), {"message": "test"})
                error = Interaction(self.guild, self.admin)
                await bot.tree.on_error(error, discord.app_commands.CommandInvokeError(command, forbidden))
                self.assertIn("права бота", error.response.send_message.call_args.args[0])

                lost = discord.NotFound(Obj(status=404, reason="Not Found"), {"message": "test"})
                self.store.message(event["id"], 701)
                bot.dirty.add(event["id"])
                channel = Obj(get_partial_message=lambda _: Obj(edit=AsyncMock(side_effect=lost)))
                with patch.object(bot, "channel", return_value=channel):
                    await bot.reminders.coro(bot)
                self.assertFalse(bot.dirty)
                self.assertEqual(self.store.event(event["id"])["message"], 701)
        asyncio.run(run())

    def test_event_locks_release_and_serialize_waiters(self):
        async def run():
            async with FamilyBot(self.store) as bot:
                result = []
                async def append(i):
                    async with bot.event_lock(1):
                        previous = len(result)
                        await asyncio.sleep(0)
                        self.assertEqual(len(result), previous)
                        result.append(i)
                await asyncio.gather(*(append(i) for i in range(30)))
                for i in range(1000):
                    async with bot.event_lock(("test", i)):
                        pass
                gc.collect()
                self.assertEqual(result, list(range(30)))
                self.assertEqual(len(bot.locks), 0)
        asyncio.run(run())

    def test_windows_caller_metrics_follow_rank_filter(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from majestic.ui import GarpiWindow
        app = QApplication.instance() or QApplication([])
        self.store.update_directory(100, [(92,"Один","Лидер","",True), (93,"Два","Коллер","",True)])
        first, second = self.create(), self.create(organizer=93)
        for member in (92, 93):
            self.store.signup(first, member, str(member), [])
            self.store.checkin(first, member)
        self.store.transition(first, "completed")
        self.store.transition(second, "completed")
        window = GarpiWindow(self.store, self.store.path.parent, smoke=True)
        window.timer.stop()
        window.go("Коллеры")
        cfg = window.filters["Коллеры"]
        with patch.object(window, "metric_card") as metric:
            cfg["role"].setCurrentIndex(cfg["role"].findData("Лидер"))
            self.assertIn(("Средняя явка", "Нет данных"), [call.args[1:3] for call in metric.call_args_list])
        window.hide()
        app.processEvents()
