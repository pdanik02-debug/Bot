"""Exercise Discord delivery through discord.py objects without making external requests."""
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import discord

from majestic.desktop_actions import DesktopActions
from majestic.discord_logs import reconcile_discord_logs, observe_member
from majestic.family_features import QUESTIONS
from majestic.service_discord import process_application
from majestic.store import Store
from test_discord_inventory import Gateway, guild_payload


class LogRoutesTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path=Path(folder.name)/"test.sqlite3"
        self.store=Store(self.path)
        payload=guild_payload(100,"TEST")
        payload["members"][0]["roles"]=["103"]
        payload["members"][2]["roles"]=[]
        payload["roles"][3]["permissions"]=str(84992|discord.Permissions(
            manage_roles=True,manage_nicknames=True).value)
        view=int(discord.Permissions(view_channel=True).value)
        payload["channels"] += [
            {"id":"115","name":"входы","type":0,"position":2},
            {"id":"116","name":"решения","type":0,"position":3,"permission_overwrites":[
                {"id":"100","type":0,"allow":"0","deny":str(view)},
                {"id":"91","type":1,"allow":str(view),"deny":"0"},
            ]},
            {"id":"117","name":"без-отправки","type":0,"position":4,"permission_overwrites":[
                {"id":"100","type":0,"allow":"0","deny":str(discord.Permissions(send_messages=True).value)},
            ]},
        ]
        self.gateway=Gateway(self.store,[payload])
        self.guild=self.gateway.guilds[0]
        self.gateway.get_guild=lambda key:self.guild if key==100 else None
        self.gateway.event_lock=lambda _:asyncio.Lock()
        self.gateway.user=self.guild.me
        self.gateway.update_member_profiles=AsyncMock()
        self.gateway.fetch_channel=AsyncMock(side_effect=discord.NotFound(
            SimpleNamespace(status=404,reason="Not Found"),"Unknown Channel"))
        self.worker=DesktopActions()
        self.worker.bot=self.gateway
        self.worker.resolve_guild=lambda _:self.guild
        self.worker.operator=AsyncMock(return_value=(self.guild.get_member(92),3))
        self.channels={"membership_log":115,"recruitment_log":116}
        self.store.update_settings(100,channels={"audit":110})

    def application(self,member):
        answers={q["id"]:str(member) if q["type"]=="number" else "Кандидат" for q in QUESTIONS}
        self.store.recruitment_draft(100,member,QUESTIONS,answers)
        return self.store.recruitment_submit(100,member)

    async def test_permissions_restart_and_removed_channel(self):
        self.assertEqual(await self.worker.check_log_routes(100,self.channels),[])
        denied=await self.worker.check_log_routes(100,self.channels|{"membership_log":117})
        self.assertIn("отправка сообщений",denied[0])
        public=await self.worker.check_log_routes(100,self.channels|{"recruitment_log":117})
        self.assertTrue(public)
        conflict=await self.worker.check_log_routes(100,self.channels|{"recruitment_log":110})
        self.assertIn("отдельный канал",conflict[0])
        self.assertEqual(await self.worker.save_log_routes(100,{},self.channels),self.channels)
        self.assertEqual(Store(self.path).discord_routes(100),self.channels)
        self.assertEqual(self.store.settings(100)["channels"],{"audit":110})
        with self.assertRaisesRegex(ValueError,"изменились"):
            await self.worker.save_log_routes(100,{},self.channels)
        self.guild._channels.pop(115)
        issues=await self.worker.check_log_routes(100,self.channels)
        self.assertIn("Канал удалён в Discord",issues[0])
        await observe_member(self.gateway,self.guild.get_member(92),True)
        with patch.object(discord.TextChannel,"send",new_callable=AsyncMock) as send:
            await reconcile_discord_logs(self.gateway)
            send.assert_not_awaited()
        self.assertEqual(Store(self.path).discord_routes(100),self.channels)

    async def test_delivery_is_scoped_and_disabled_routes_enqueue_nothing(self):
        disabled={"membership_log":0,"recruitment_log":0}
        await self.worker.save_log_routes(100,{},disabled)
        await observe_member(self.gateway,self.guild.get_member(93),True)
        self.store.recruitment_action(100,self.application(501),92,"rejected","Причина")
        self.assertEqual(self.store.discord_delivery(),[])
        await self.worker.save_log_routes(100,disabled,self.channels)
        member=self.guild.get_member(92)
        await observe_member(self.gateway,member,True)
        await observe_member(self.gateway,member,False)
        accepted,rejected,cancelled=[self.application(member) for member in (93,503,504)]
        # Use the same acceptance service as Windows and Discord.
        with (patch.object(discord.Guild,"fetch_member",new=AsyncMock(return_value=self.guild.get_member(93))),
              patch.object(discord.Member,"add_roles",new_callable=AsyncMock) as grant,
              patch.object(discord.Member,"edit",new_callable=AsyncMock) as edit,
              patch.object(discord.Member,"send",new_callable=AsyncMock),
              patch("majestic.service_discord.publish_review",new_callable=AsyncMock)):
            await process_application(self.gateway,self.guild,accepted,92,"accepted",
                                      authorize=AsyncMock(return_value={"grant_roles":[101]}))
        grant.assert_awaited_once()
        self.assertEqual(grant.call_args.args[0].id,101)
        self.assertEqual(edit.call_args.kwargs["nick"],"Кандидат | 93")
        self.store.recruitment_action(100,rejected,92,"rejected","Причина. password=hidden")
        self.store.recruitment_lifecycle(100,rejected,92,"delete")
        self.store.recruitment_action(100,cancelled,92,"interview")
        self.store.recruitment_action(100,cancelled,504,"cancelled","Кандидат отменил подачу")
        sent=[]
        async def capture(channel,**message):
            sent.append((channel.id,message))
            return SimpleNamespace(id=1000+len(sent))
        self.gateway.store=Store(self.path)
        with patch.object(discord.TextChannel,"send",capture):
            await reconcile_discord_logs(self.gateway)
            await reconcile_discord_logs(self.gateway)
        visits=[msg for channel,msg in sent if channel==115]
        decisions={msg["embed"].title:msg for channel,msg in sent if channel==116}
        self.assertEqual(len(sent),5)
        self.assertEqual(len(visits),2)
        self.assertTrue(all(msg["embed"].timestamp and "<@92>" in msg["embed"].fields[0].value for msg in visits))
        self.assertEqual(set(decisions),{"✅ Принят в семью","❌ Заявка отклонена","🚫 Заявка отменена"})
        self.assertTrue(all(msg["embed"].timestamp and not msg["allowed_mentions"].everyone for _,msg in sent))
        self.assertIn("<@&101>",str(decisions["✅ Принят в семью"]["embed"].to_dict()))
        self.assertNotIn("hidden",str(decisions["❌ Заявка отклонена"]["embed"].to_dict()))
        self.assertIn("<@92>",str(decisions["🚫 Заявка отменена"]["embed"].to_dict()))
        self.assertFalse(self.gateway.store.discord_delivery())
        await self.worker.save_log_routes(100,self.channels,disabled)
        await observe_member(self.gateway,member,True)
        self.assertFalse(self.gateway.store.discord_delivery())


class LegacyDraftTests(unittest.TestCase):
    def test_cancel_keeps_legacy_bytes_and_allows_reapplication(self):
        with TemporaryDirectory() as folder:
            store=Store(Path(folder)/"legacy.sqlite3")
            questions=[*QUESTIONS,{"id":"photo","type":"image","required":True,"label":"Фото"}]
            answers={q["id"]:"23" if q["type"]=="number" else "Кандидат" for q in QUESTIONS}
            _,_,version=store.recruitment_draft(100,41,QUESTIONS,answers,versioned=True)
            with store.db() as db:
                db.execute("UPDATE recruitment_drafts SET questions=? WHERE guild=? AND member=?",(json.dumps(questions),100,41))
                db.execute("INSERT INTO rc3_recruitment_photo VALUES(?,?,?,?)",(100,41,b"RC8 fixture","legacy.png"))
            store=Store(store.path)
            self.assertEqual(store.recruitment_draft(100,41)[0],QUESTIONS)
            store.cancel_recruitment_draft(100,41,version)
            with store.db() as db:
                self.assertEqual(tuple(db.execute("SELECT photo,filename FROM rc8_legacy_draft_attachments").fetchone()),
                                 (b"RC8 fixture","legacy.png"))
            store.recruitment_draft(100,41,QUESTIONS,answers)
            first=store.recruitment_submit(100,41)
            store.recruitment_action(100,first,41,"cancelled","Кандидат отменил подачу")
            store.recruitment_draft(100,41,QUESTIONS,answers)
            self.assertNotEqual(store.recruitment_submit(100,41),first)

    def test_windows_restores_saved_channels_and_warns_about_disappearing_destination(self):
        from PySide6.QtWidgets import QApplication
        from majestic.ui import GarpiWindow

        app=QApplication.instance() or QApplication([])
        with TemporaryDirectory() as folder:
            store=Store(Path(folder)/"layout.sqlite3")
            store.remember_guild(100,"TEST")
            saved={"membership_log":115,"recruitment_log":116}
            store.save_discord_routes(100,92,{},saved)
            win=GarpiWindow(Store(store.path),Path(folder),smoke=True)
            win.timer.stop()
            try:
                row={"id":100,"name":"TEST","available":True,"roles":[],"voice":[],
                     "channels":[(115,"входы",False,[]),(116,"решения",True,[])]}
                win.receive_inventory([row])
                win.go("Каналы и права")
                self.assertEqual({key:picker.currentData() for key,picker in win.log_channels.items()},saved)
                win.receive_inventory([row|{"channels":row["channels"][1:]}])
                missing=win.log_channels["membership_log"]
                self.assertEqual(missing.currentData(),115)
                self.assertIn("недоступен",win.log_route_note.text())
                self.assertEqual(store.discord_routes(100),saved)
            finally:
                win.close()
                app.processEvents()
