import asyncio
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from discord.utils import SnowflakeList

from majestic.bot import FamilyBot
from majestic.discord_profiles import parse_nickname
from majestic.store import Store
from test_discord_inventory import Gateway, guild_payload


class DiscordProfileTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "app.sqlite"
        self.store = Store(self.path)

    def event(self, title):
        return self.store.create(guild=100, channel=110, organizer=92, role=0, title=title,
                                 description="", starts=int(time.time())+1800, place="", kind="Капт",
                                 mandatory=False, emergency=False, members=[(92, "Старый ник")])

    def test_nickname_formats_and_invalid_values(self):
        for value in ("Garpi|00123", "Garpi |00123", " Garpi  |  00123 "):
            self.assertEqual(parse_nickname(value), ("Garpi", "00123", ""))
        self.assertEqual(parse_nickname("Garpi|123|Александр"),("Garpi","123","Александр"))
        static = "0" * 100 + "1"
        self.assertEqual(parse_nickname(f"Garpi|{static}")[1], static)
        for value in ("Garpi", "Garpi Alexander", "Garpi|Александр", "Garpi||Александр",
                      "Garpi|123| ", "Garpi|ABCDEF|Александр", ):
            self.assertEqual(parse_nickname(value), (value, "", ""))

    def test_gateway_changes_preserve_identity_notes_and_stats(self):
        async def scenario():
            payload = guild_payload(100, "Первый")
            payload["members"][1]["nick"] = "Garpi | 00123"
            gateway = Gateway(self.store, [payload, guild_payload(200, "Второй")])
            guild = gateway.guilds[0]
            member = guild.get_member(92)
            self.store.update_settings(100, family_roles=[101])
            self.store.update_settings(200, family_roles=[201])
            self.store.save_rank_priorities(100, True, [102, 101])
            self.store.notes(100, 92, "Заметка администратора")
            event = self.event("Капт")
            self.store.signup(event, 92, member.display_name, [101, 102])
            self.store.checkin(event, 92, now=self.store.event(event)["starts"])
            self.store.transition(event, "completed")
            bot = FamilyBot(self.store)
            with patch.object(bot, "is_ready", return_value=True):
                await bot.update_member_profiles(guild)
                row, = self.store.directory(100, member=92)
                self.assertEqual((row["nickname"], row["static_id"], row["real_name"], row["rank"]),
                                 ("Garpi", "00123", "", "Коллер"))
                before = SimpleNamespace(roles=member.roles)
                member.nick = "Garpi_New|654321"
                member._roles = SnowflakeList([101])
                await bot.on_member_update(before, member)
                row, = Store(self.path).directory(100, member=92)
                self.assertEqual((row["nickname"], row["static_id"], row["real_name"], row["rank"], row["present"]),
                                 ("Garpi_New", "654321", "", "Семья", 1))
                guild.unavailable = True
                await bot.update_member_profiles(guild)
                self.assertEqual(self.store.directory(100, member=92)[0]["nickname"], "Garpi_New")
                guild.unavailable = False
                await bot.on_member_remove(member)
                self.assertFalse(self.store.directory(100, member=92))
                await bot.update_member_profiles(gateway.guilds[1])
                self.assertNotEqual(self.store.directory(200, member=92)[0]["nickname"], "Garpi_New")
                await bot.on_member_join(member)
                self.assertEqual(self.store.directory(100, member=92)[0]["present"], 1)
                with self.store.db() as db:
                    stored, = db.execute("SELECT roles,server_nickname FROM discord_profiles WHERE guild=100 AND member=92")
                    self.assertEqual(set(json.loads(stored["roles"])), {"101"})
                    self.assertEqual(self.store.report(100, member=92)[0]["name"], "Garpi_New")
                    self.assertEqual(stored["server_nickname"], member.nick)
            self.assertEqual(self.store.notes(100, 92), "Заметка администратора")
            await bot.close()
        asyncio.run(scenario())

    def test_migration_preserves_legacy_data_and_keeps_same_title_events_separate(self):
        first = self.event("Капт")
        second = self.event("Капт")
        third = self.event("Капт №004")
        self.store.profile(100, 92, "Старый профиль", "001")
        with self.store.db() as db:
            db.execute("DROP TABLE discord_profiles")
            db.execute("PRAGMA user_version=9")
        migrated = Store(self.path)
        self.assertEqual({row["id"] for row in migrated.events(100)}, {first, second, third})
        self.assertEqual(migrated.profile(100,92)["static_id"], "001")
        self.assertEqual(len(list(self.path.parent.glob("*.pre-2.2-*.sqlite3"))), 1)

    def test_windows_keeps_authored_numbers_and_selects_by_event_id(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from majestic.ui import GarpiWindow
        app = QApplication.instance() or QApplication([])
        ids = [self.event(title) for title in ("Капт", "Капт", "Капт №004")]
        window = GarpiWindow(self.store, self.path.parent, smoke=True)
        window.timer.stop()
        window.receive_inventory([dict(id=100, name="Первый", channels=[], voice=[], roles=[])])
        window.server.setCurrentIndex(window.server.findData(100))
        with patch.object(window, "event_dialog") as dialog:
            window.draw_list("Сборы")
            listing=window.filters["Сборы"]["listing"]
            self.assertCountEqual([listing.item(i,0).text() for i in range(listing.rowCount())],
                                  ["Капт","Капт","Капт №004"])
            for index in range(listing.rowCount()):
                listing.cellActivated.emit(index,0)
            self.assertCountEqual([call.args[0] for call in dialog.call_args_list], ids)
        window.hide()
        app.processEvents()
