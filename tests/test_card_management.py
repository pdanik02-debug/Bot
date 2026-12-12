import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
from discord.utils import SnowflakeList

from majestic.bot import EventView, FamilyBot
from majestic.control import MemberSearch
from majestic.store import Store
from test_audit_scenarios import Interaction
from test_discord_inventory import Gateway, guild_payload


class CardManagementTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)/"data.sqlite"
        self.store = Store(self.path)
        payload = guild_payload(100, "Семья")
        payload["channels"].append({"id":"115","type":0,"name":"капты","position":2})
        payload["members"].append({"user":{"id":"94","username":"Вне семьи","bot":False,
                                          "discriminator":"0","avatar":None,"global_name":None},
                                   "roles":[],"flags":0})
        payload["member_count"] = 4
        self.guild, self.other = Gateway(self.store,[payload,guild_payload(200,"Другая")]).guilds
        self.creator = self.guild.get_member(92)
        self.player = self.guild.get_member(93)
        self.guest = self.guild.get_member(94)
        self.store.update_settings(100, family_roles=[101], access={"caller":[102]},
                                   channels={"public":110,"capt":115})
        self.store.save_owner_id(self.creator.id)

    def make_event(self, organizer=92):
        return self.store.create(guild=100,channel=110,organizer=organizer,role=0,title="Сбор",
                                 description="",starts=int(time.time())+3600,place="",kind="Сбор",
                                 mandatory=False,emergency=False,members=[(93,"Игрок")])

    def test_directory_roles_add_remove_and_no_default_group(self):
        async def run():
            async with FamilyBot(self.store) as bot:
                with patch.object(bot,"is_ready",return_value=True):
                    await bot.update_member_profiles(self.guild)
                    self.assertEqual({row["member"] for row in self.store.directory(100)},{92,93})
                    self.assertEqual([row["member"] for row in self.store.directory(100,callers=True)],[92])
                    old = SimpleNamespace(roles=self.guest.roles)
                    self.guest._roles = SnowflakeList([101])
                    await bot.on_member_update(old,self.guest)
                    self.assertIn(94,[row["member"] for row in self.store.directory(100)])
                    self.guest._roles = SnowflakeList([])
                    await bot.on_member_update(SimpleNamespace(roles=()),self.guest)
                    self.assertNotIn(94,[row["member"] for row in self.store.directory(100)])
                    with self.store.db() as db:
                        self.assertIsNotNone(db.execute("SELECT 1 FROM discord_profiles WHERE guild=100 AND member=94").fetchone())
                    self.store.update_settings(100,family_roles=[100])
                    await bot.update_member_profiles(self.guild)
                    self.assertFalse(self.store.directory(100))
        asyncio.run(run())

    def test_menu_delegation_search_revoke_restart_and_finish(self):
        async def run():
            event, other = self.make_event(), self.make_event(organizer=94)
            self.store.signup(event,93,"Игрок",[101])
            self.store.update_directory(100,[(93,"Игрок","Семья","",False,True)],
                                        profiles=[(93,"Игрок","00423","",{101:["Семья","#123456"]},"Игрок | 00423","")])
            async with FamilyBot(self.store) as bot:
                view = EventView(bot,event)
                self.assertEqual(len(view.children),4)
                manage = view.children[-1]
                denied = Interaction(self.guild,self.player)
                await manage.callback(denied)
                self.assertIn("полномочий",denied.response.send_message.call_args.args[0])
                menu = Interaction(self.guild,self.creator)
                await manage.callback(menu)
                self.assertTrue(menu.response.send_message.call_args.kwargs["ephemeral"])
                self.guest._roles = SnowflakeList([102])
                with self.assertRaises(ValueError):
                    await bot.checked_event(Interaction(self.guild,self.guest),event,manage=True)
                search = MemberSearch(bot,event,"add")
                search.query._value = "00423"
                selected = Interaction(self.guild,self.creator)
                await search.on_submit(selected)
                picker = selected.response_view().children[0]
                self.assertEqual([option.value for option in picker.options],["93"])
                picker._values = ["93"]
                chosen = Interaction(self.guild,self.creator)
                await picker.callback(chosen)
                await chosen.response_view().children[0].callback(Interaction(self.guild,self.creator))
                self.assertTrue(self.store.manager(event,93))
                with self.assertRaisesRegex(ValueError,"руководство"):
                    await MemberSearch(bot,event,"add").on_submit(Interaction(self.guild,self.player))
                await bot.checked_event(Interaction(self.guild,self.player),event,manage=True)
                with self.assertRaises(ValueError):
                    await bot.checked_event(Interaction(self.other,self.other.get_member(93)),event,manage=True)
            async with FamilyBot(Store(self.path)) as restarted:
                await restarted.checked_event(Interaction(self.guild,self.player),event,manage=True)
                self.store.assign(event,92,93,False)
                with self.assertRaises(ValueError):
                    await restarted.checked_event(Interaction(self.guild,self.player),event,manage=True)
                self.store.assign(event,92,93,True)
                self.store.transition(event,"completed")
                self.assertFalse(self.store.manager(event,93))
                self.assertIsNone((await restarted.presentation(self.store.event(event)))["view"])
                with self.assertRaisesRegex(ValueError,"активного"):
                    await restarted.checked_event(Interaction(self.guild,self.creator),event,manage=True)
        asyncio.run(run())

    def test_contract_is_sent_only_to_authorized_user(self):
        async def run():
            event = self.make_event()
            self.player.nick = "Игрок | 423305"
            self.store.signup(event,93,"Игрок",[101])
            self.store.transition(event,"completed")
            async with FamilyBot(self.store) as bot:
                command = bot.tree.get_command("выплата")
                guest = Interaction(self.guild,self.player)
                with self.assertRaisesRegex(ValueError,"создателю"):
                    await command.callback(guest,event)
                guest.followup.send.assert_not_awaited()
                interaction = Interaction(self.guild,self.creator)
                with patch.object(bot,"is_ready",return_value=True):
                    await command.callback(interaction,event)
                pending = interaction.followup.send.call_args.kwargs
                self.assertTrue(pending["ephemeral"])
                self.assertNotIn("file", pending)
                view = pending["view"]
                confirmed = Interaction(self.guild, self.creator)
                await view.children[0].callback(confirmed)
                result = confirmed.followup.send.call_args.kwargs
                self.assertTrue(result["ephemeral"])
                self.assertEqual(result["file"].fp.read(), "423305;;Сбор\r\n".encode())
        asyncio.run(run())

    def test_capt_routing_confirmation_and_owner_is_not_admin_role(self):
        async def run():
            async with FamilyBot(self.store) as bot:
                with patch.object(discord.TextChannel,"send",new=AsyncMock(return_value=SimpleNamespace(id=777))) as send:
                    normal = Interaction(self.guild,self.creator)
                    from majestic.control import submit_event
                    await submit_event(bot, normal, "Надпись Капт", "Через 15", 30, "")
                    send.assert_not_awaited()
                    await normal.response_view().children[0].callback(Interaction(self.guild,self.creator))
                    capt = Interaction(self.guild,self.creator)
                    await submit_event(bot,capt,"Независимое название","Через 15",30,"",{"event_type":"capt"})
                    await capt.response_view().children[0].callback(Interaction(self.guild,self.creator))
                rows = {row["event_type"]: row for row in self.store.events(100)}
                self.assertEqual({key: row["channel"] for key,row in rows.items()},{"regular":110,"capt":115})
                self.store.update_settings(100,access={"admin":[101],"caller":[102]})
                with self.assertRaisesRegex(ValueError,"владельцу"):
                    await bot.tree.get_command("настройки").callback(Interaction(self.guild,self.player),пояс="UTC")
                self.store.update_settings(100,channels={"public":110})
                missing = Interaction(self.guild,self.creator)
                await submit_event(bot,missing,"Без канала","Через 15",30,"",{"event_type":"capt"})
                with self.assertRaisesRegex(ValueError,"канал каптов"):
                    await missing.response_view().children[0].callback(Interaction(self.guild,self.creator))
                self.assertEqual(len(self.store.events(100)),2)
        asyncio.run(run())
