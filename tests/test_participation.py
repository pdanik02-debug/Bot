import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from majestic.app import BotThread
from majestic.store import Store
from test_discord_inventory import Gateway, guild_payload


class ParticipationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name)/"app.sqlite")

    def test_final_roster_presence_and_restore(self):
        now = int(time.time())
        event = self.store.create(guild=1,channel=2,organizer=10,role=0,title="Сбор",
            description="",starts=now+1800,place="",kind="Сбор",mandatory=False,emergency=False,
            members=[(10,"Организатор"),(11,"Вышел"),(12,"Основной"),(13,"Резерв")])
        self.store.set_registration(event,10,capacity=2)
        for member in (10,11,12,13):
            self.store.signup(event,member,str(member),[])
        self.store.ready(event,12)
        self.store.leave(event,11)
        self.store.checkin(event,10,now=now+1800)
        self.store.transition(event,"completed")
        expected = {10:1,11:0,12:0,13:0}
        self.assertEqual({row["member"]:row["present"] for row in self.store.report(1)},expected)
        self.assertEqual(self.store.analytics(1)[0]["present"],1)
        self.store.remove_visit(1,event,10,100)
        self.assertEqual(self.store.analytics(1)[0]["present"],0)
        self.store.trash_operation(1,[event],10,"trash")
        self.assertEqual(self.store.report(1),[])
        self.store.trash_operation(1,[event],10,"restore")
        self.assertEqual(self.store.analytics(1)[0]["present"],0)

    def test_old_data_without_final_snapshot_is_not_counted(self):
        event = self.store.create(guild=1,channel=2,organizer=10,role=0,title="Старый",
            description="",starts=int(time.time())+1800,place="",kind="Сбор",mandatory=False,emergency=False,
            members=[(10,"Организатор")])
        with self.store.db() as db:
            db.execute("UPDATE events SET state='completed' WHERE id=?",(event,))
            db.execute("PRAGMA user_version=7")
        migrated = Store(self.store.path)
        self.assertFalse(migrated.report(1)[0]["eligible"])
        self.assertEqual(migrated.analytics(1)[0]["eligible"],0)
        self.assertEqual(len(list(Path(self.store.path).parent.glob("*.pre-2.2-*.sqlite3"))),1)

    def test_redacted_names_resolve_and_private_channel_is_visible_to_bot(self):
        worker = BotThread(self.store,None)
        payload = guild_payload(100,"Сервер")
        payload["channels"][0]["name"] = "__hidden__"
        payload["channels"][0]["parent_id"] = "120"
        payload["channels"].append({"id":"120","type":4,"name":"Организация","position":0})
        payload["channels"].append({"id":"122","type":0,"name":"скрытый","position":0,
             "permission_overwrites":[{"id":"100","type":0,"allow":"0","deny":"1024"}]})
        worker.bot = Gateway(self.store,[payload])
        guild, = worker.bot.guilds
        channel = guild.get_channel(110)
        async def fresh_channels():
            channel.name = "доступный"
            return list(guild.channels)
        with patch.object(type(guild),"fetch_channels",new=AsyncMock(side_effect=fresh_channels)):
            item, = asyncio.run(worker.inventory())
        self.assertEqual([row[:2] for row in item["channels"]],[(110,"доступный")])
        self.assertEqual(item["channel_groups"][110],"Организация")
