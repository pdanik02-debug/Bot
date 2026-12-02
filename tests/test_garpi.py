import asyncio
import sqlite3
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from majestic.bot import FamilyBot
from majestic.control import tag_lineup
from majestic.store import SCHEMA, Store
from majestic.telegram import Telegram


class GarpiTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "garpi.sqlite3"
        self.store = Store(self.path)
        self.start = int(time.time()) + 3600
        self.event = self.create()

    def create(self):
        return self.store.create(guild=11, channel=22, organizer=33, role=44, title="Капт",
                                 description="", starts=self.start, place="Штаб", kind="Капт",
                                 mandatory=True, emergency=False, members=[(55, "Игрок")])

    def test_concurrent_capacity_promotion_and_no_duplicates(self):
        self.store.set_registration(self.event, 33, capacity=3)

        def signup(member):
            return self.store.signup(self.event, member, str(member), [])

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(signup, list(range(100, 127)) * 2))
        rows = self.store.lineup(self.event)
        self.assertEqual(len(rows), 27)
        self.assertEqual(sum(not row["reserved"] for row in rows), 3)
        self.assertTrue(self.store.leave(self.event, rows[0]["member"]))
        self.assertEqual(self.store.lineup(self.event)[2]["member"], rows[3]["member"])
        self.assertEqual(Store(self.path).notifications("discord")[0]["kind"], "promoted")
        self.assertFalse(self.store.notifications("discord"))

    def test_roles_priority_and_confirmed_reduction(self):
        self.store.set_registration(self.event, 33, capacity=2, roles=[10, 20],
                                    priority_roles=[20], priority_slots=1)
        with self.assertRaises(ValueError):
            self.store.signup(self.event, 70, "Нет роли", [30])
        self.assertFalse(self.store.signup(self.event, 71, "Игрок", [10]))
        self.assertTrue(self.store.signup(self.event, 72, "Резерв", [10]))
        self.assertFalse(self.store.signup(self.event, 73, "Приоритет", [20]))
        with self.assertRaises(ValueError):
            self.store.set_registration(self.event, 33, capacity=1)
        self.store.set_registration(self.event, 33, capacity=1, confirm=True)
        self.assertEqual(sum(not row["reserved"] for row in self.store.lineup(self.event)), 1)

    def test_close_quiet_tag_and_open(self):
        self.store.signup(self.event, 55, "Игрок", [])
        self.assertTrue(self.store.registration_state(self.event, 33, "quiet"))
        self.assertFalse(self.store.notifications("discord"))
        with self.assertRaises(ValueError):
            self.store.signup(self.event, 56, "Резерв", [])
        self.assertTrue(self.store.registration_state(self.event, 33, "open"))
        self.store.signup(self.event, 56, "Резерв", [])
        self.assertTrue(self.store.registration_state(self.event, 33, "tag"))
        self.assertFalse(self.store.registration_state(self.event, 33, "tag"))
        self.assertEqual({row["member"] for row in self.store.notifications("discord")}, {55, 56})
        self.assertEqual(self.store.event(self.event)["state"], "active")

    def test_checkin_is_separate_and_registration_closes(self):
        self.store.set_registration(self.event, 33, capacity=5, closes=self.start)
        self.store.signup(self.event, 55, "Игрок", [])
        with self.assertRaises(ValueError):
            self.store.checkin(self.event, 55, now=self.start - 3600)
        self.assertTrue(self.store.checkin(self.event, 55, now=self.start))
        self.assertTrue(self.store.checkin(self.event, 55, "voice", now=self.start))
        self.assertFalse(self.store.checkin(self.event, 55, now=self.start))
        self.assertFalse(self.store.report(member=55)[0]["present"])
        self.assertEqual(self.store.auto_close(self.start), [self.event])
        with patch("majestic.store.time.time", return_value=self.start + 1):
            self.store.confirm(self.event, 55, 33)
            self.assertTrue(self.store.report(member=55)[0]["present"])
            self.store.confirm(self.event, 55, 33, False)
        self.assertFalse(self.store.report(member=55)[0]["present"])

    def test_migrate_original_schema_and_backup(self):
        old = self.path.with_name("old.sqlite3")
        with closing(sqlite3.connect(old)) as db, db:
            db.executescript(SCHEMA)
            db.execute("""INSERT INTO events(id,guild,channel,organizer,role,title,description,starts,place,
                                             kind,mandatory,emergency,message)
                          VALUES(1,11,22,33,44,'Капт','',900,'Штаб','Капт',1,0,77)""")
            db.execute("INSERT INTO replies VALUES(1,55,'late','причина')")
            db.execute("INSERT INTO roster VALUES(1,55)")
            db.execute('INSERT INTO settings VALUES(11,?)', ('{"zone":"Europe/Berlin","organizer_role":9}',))
        migrated = Store(old)
        self.assertEqual(migrated.lineup(1)[0]["member"], 55)
        self.assertEqual(migrated.event(1)["message"], 77)
        self.assertEqual(migrated.report(member=55)[0]["status"], "late")
        self.assertEqual(migrated.settings(11)["organizer_role"], 9)
        self.assertEqual(migrated.settings(11)["zone"], "Europe/Berlin")
        backup, = old.parent.glob("old.sqlite3.pre-garpi-*.sqlite3")
        with closing(sqlite3.connect(backup)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT reason FROM replies").fetchone()[0], "причина")
        Store(old)
        self.assertEqual(len(list(old.parent.glob("old.sqlite3.pre-garpi-*.sqlite3"))), 1)

    def test_roles_rechecked_and_tag_in_test_mode(self):
        async def scenario():
            bot = FamilyBot(self.store)
            self.store.update_settings(11, access={"caller": [8], "lead": [9]})
            user = SimpleNamespace(id=33, roles=[SimpleNamespace(id=8)],
                                   guild_permissions=SimpleNamespace(manage_guild=False))
            interaction = SimpleNamespace(user=user, guild_id=11)
            await bot.checked_event(interaction, self.event, manage=True)
            user.roles = []
            with self.assertRaises(ValueError):
                await bot.checked_event(interaction, self.event, manage=True)
            user.roles = [SimpleNamespace(id=9)]
            await bot.checked_event(interaction, self.event, manage=True)
            with patch.object(bot, "channel", new_callable=AsyncMock) as channel:
                await tag_lineup(bot, self.store.event(self.event))
                channel.assert_not_awaited()
            await bot.close()
        asyncio.run(scenario())

    def test_shared_telegram_callback_updates_discord_and_same_signup(self):
        async def scenario():
            bot = FamilyBot(self.store)
            telegram = Telegram(bot, "123456:example", lambda _: None)
            bot.telegram = telegram
            self.store.consume_code(self.store.issue_code(55), 777)
            self.store.message(self.event, 123)
            self.store.cards(self.event, 777, 456)
            guild = SimpleNamespace(id=11)
            member = SimpleNamespace(id=55, display_name="Игрок", roles=[], bot=False, pending=False)
            query = SimpleNamespace(data=f"gp:{self.event}:join", from_user=SimpleNamespace(id=777),
                                    answer=AsyncMock())
            channel = SimpleNamespace(get_partial_message=lambda _: SimpleNamespace(edit=discord_edit))
            with (patch.object(telegram, "identity", new=AsyncMock(return_value=(guild, member))),
                  patch.object(telegram.client, "edit_message_text", new_callable=AsyncMock) as telegram_edit,
                  patch.object(bot, "channel", new=AsyncMock(return_value=channel))):
                await telegram.action(query)
                await bot.player_action(guild, self.event, member, "join")
            self.assertEqual(len(self.store.lineup(self.event)), 1)
            self.assertEqual(discord_edit.await_count, 2)
            self.assertEqual(telegram_edit.await_count, 2)
            self.assertNotIn("123456:example", query.answer.call_args.args[0])
            await telegram.client.session.close()
            await bot.close()

        discord_edit = AsyncMock()
        asyncio.run(scenario())
