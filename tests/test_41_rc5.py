"""Regression scenarios from the RC.5 acceptance plan."""
import asyncio
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4
import time

import discord

from majestic.bot import FamilyBot
from majestic.capt_discord import capt_administrator
from majestic.control import EventControl, can_report_interaction_error
from majestic.event_wizard import EventDraft, RoutingForm
from majestic.family_hub import hub_embed, hub_view
from majestic.family_features import QUESTIONS
from majestic.manager_protocol import ManagerConnection
from majestic.store import Store


class RC5Tests(unittest.TestCase):
    def setUp(self):
        directory=TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path=Path(directory.name)/"test.sqlite3"
        self.db=Store(self.path)
        self.db.update_settings(100,zone="UTC",family_roles=[91],channels={"dashboard":121})
        self.db.update_directory(100,[(1,"Первый","Участник","",True,True),(2,"Второй","Участник","",True,True)],
            profiles=[(1,"Первый","1234","",{91:["Семья",""]},"Первый | 1234",""),
                      (2,"Второй","2345","",{91:["Семья",""]},"Второй | 2345","")])
        self.now=int(time.time())

    def event(self,kind="regular",*,minutes=5,capacity=20):
        return self.db.create(guild=100,channel=110,organizer=1,role=0,title=f"Тест {kind}",description="",
                              starts=self.now+300,place="",kind="Тест",mandatory=False,emergency=False,members=[],
                              event_type=kind,registration={"capacity":capacity,
                              "extras":{"rc4_finish_minutes":minutes,"rc5_event":True}})

    def confirm(self, action, **options):
        plan=self.db.statistics_reset_plan(100,action,**options)
        return self.db.apply_statistics_reset(100,1,action,plan["digest"],uuid4().hex,
                                              confirmation="СБРОСИТЬ" if action=="all" else "",**options)

    def regular(self):
        event=self.event()
        for member in (1,2):
            self.db.signup(event,member,str(member),[91])
        self.db.transition(event,"completed")
        return event

    def capture(self, outcome="win"):
        event=self.event("capt")
        for member in (1,2):
            self.db.signup(event,member,str(member),[91])
            self.db.checkin(event,member,now=self.now)
        self.db.finish_capt(100,event,1,outcome)
        return event

    def test_statistics_masks_are_independent_and_do_not_reopen_paid_items(self):
        event=self.regular()
        capt=self.capture()
        self.db.capt_change(100,capt,1,"submit",expected=self.db.capt_detail(100,capt)["revision"],
                            member=1,value=2,damage=0)
        for action in ("close_intake","approve"):
            self.db.capt_change(100,capt,1,action,expected=self.db.capt_detail(100,capt)["revision"])
        paid=self.db.settlement_export(100,1,event,uuid4().hex,[1,2],mode="premium",profit=1000000,percent=30)
        self.db.settlement_action(100,1,paid["id"],"pay")
        self.confirm("capt")
        self.assertEqual(self.db.capt_statistics(100,0,self.now+300)["win"],0)
        self.assertEqual(self.db.attendance_summary(100,0,self.now+300)["regular"]["visits"],2)
        self.assertEqual(self.db.family_rating(100,0,self.now+300,"kills")[0]["score"],2)
        self.confirm("rating")
        self.assertEqual(self.db.family_rating(100,0,self.now+300,"kills"),[])
        self.confirm("attendance",event=event,member=1)
        self.assertEqual(self.db.attendance_summary(100,0,self.now+300)["regular"]["visits"],1)
        self.assertEqual(len(self.db.event_scope(event)[2]),2)
        self.confirm("player",member=2,category="regular")
        self.assertEqual(self.db.attendance_summary(100,0,self.now+300,member=2)["regular"]["events"],0)
        self.assertEqual(self.db.attendance_summary(100,0,self.now+300)["regular"]["events"],1)
        self.confirm("history",event=event)
        self.assertNotIn(event,[row["id"] for row in self.db.event_cards(100,history=True)])
        self.assertEqual(self.db.settlement(100,paid["id"])["snapshot"]["text"],paid["snapshot"]["text"])
        self.assertNotIn(event,[row["id"] for row in self.db.settlement_events(100)])
        self.assertEqual(self.db.personal_paid(100,1),(150000,0,0))
        self.db=Store(self.path)
        self.assertEqual(self.db.attendance_summary(100,0,self.now+300)["regular"]["visits"],1)

    def test_period_full_reset_safe_retry_and_new_events(self):
        old=self.regular()
        active=self.event()
        self.confirm("period")
        self.assertEqual(self.db.statistics_periods(100)[0]["summary"]["attendance"],2)
        self.assertEqual(self.db.attendance_summary(100,0,self.now+300)["regular"]["events"],0)
        self.assertIn(old,[row["id"] for row in self.db.event_cards(100,history=True)])
        with self.assertRaises(ValueError):
            self.db.statistics_reset_plan(200,"history",event=old)
        plan=self.db.statistics_reset_plan(100,"all")
        receipt=uuid4().hex
        with self.assertRaisesRegex(ValueError,"СБРОСИТЬ"):
            self.db.apply_statistics_reset(100,1,"all",plan["digest"],receipt)
        with patch.object(self.db,"_verified_backup",side_effect=OSError("unavailable")):
            with self.assertRaisesRegex(ValueError,"копия"):
                self.db.apply_statistics_reset(100,1,"all",plan["digest"],receipt,confirmation="СБРОСИТЬ")
        self.assertTrue(self.db.statistics_periods(100))
        result=self.db.apply_statistics_reset(100,1,"all",plan["digest"],receipt,confirmation="СБРОСИТЬ")
        with patch.object(self.db,"_verified_backup",side_effect=AssertionError("second backup")):
            self.assertEqual(self.db.apply_statistics_reset(100,1,"all",plan["digest"],receipt,
                                                            confirmation="СБРОСИТЬ"),result)
        self.assertEqual(self.db.statistics_periods(100),[])
        self.assertEqual(self.db.event(active)["state"],"active")
        self.assertEqual(self.db.directory(100)[0]["static_id"],"2345")
        self.db.signup(active,1,"Первый",[91])
        self.db.transition(active,"completed")
        self.assertEqual(self.db.attendance_summary(100,0,self.now+300)["regular"]["visits"],1)
        restored=Store(self.path.parent/"backups"/result["backup"])
        self.assertTrue(restored.statistics_periods(100))

    def test_capture_default_readiness_mark_and_defeat(self):
        settings=self.db.settings(100)
        interaction=SimpleNamespace(guild_id=100,user=SimpleNamespace(id=1))
        draft=EventDraft(None,interaction,settings,"capt",{"capacity":1,"reserve":0,"individual":[1,1]})
        self.assertEqual((draft.capacity,draft.reserve,draft.individual),(20,None,None))
        event=self.event("capt",capacity=1)
        self.db.signup(event,1,"A",[91])
        self.db.signup(event,2,"B",[91])
        self.assertTrue(self.db.ready(event,1,now=self.now))
        with self.assertRaises(ValueError):
            self.db.checkin(event,2,now=self.now)
        self.db.ready(event,2,now=self.now)
        self.db.leave(event,1)
        person,=self.db.lineup(event)
        self.assertFalse(person["reserved"])
        self.assertFalse(person["present"])
        self.db.checkin(event,2,now=self.now)
        self.db.finish_capt(100,event,1,"loss")
        row=self.db.capt_detail(100,event)
        self.assertTrue(row["intake_closed"])
        self.assertEqual(row["players"][0]["amount"],0)
        with self.assertRaises(ValueError):
            self.db.capt_change(100,event,2,"submit",expected=row["revision"],member=2,value=5)

    def test_manual_recruitment_acceptance_is_durable(self):
        answers={question["id"]:"5678" if question["type"]=="number" else "Тест" for question in QUESTIONS}
        self.db.recruitment_draft(100,2,QUESTIONS,answers)
        application=self.db.recruitment_submit(100,2,b"isolated","test.png")
        self.assertEqual(self.db.accept_recruitment_by_membership(200,[2]),[])
        self.assertEqual(self.db.accept_recruitment_by_membership(100,[2]),[application])
        self.assertEqual(Store(self.path).accept_recruitment_by_membership(100,[2]),[])
        self.assertEqual(self.db.recruitment_status(100,2)["status"],"accepted")
        self.confirm("recruiters")
        self.assertEqual(self.db.recruitment_status(100,2)["status"],"accepted")

    def test_hub_uses_public_totals_and_persistent_controls(self):
        async def scenario():
            async with FamilyBot(self.db) as bot:
                guild=SimpleNamespace(id=100,name="TEST",chunked=False,unavailable=False)
                hub=await hub_embed(bot,guild)
                self.assertEqual(hub.title,"CRAMER | FAMILY HUB")
                self.assertIn(("🟢 В сети Discord","Нет данных"),[(part.name,part.value) for part in hub.fields])
                self.assertEqual(len(hub_view(bot).children),5)
                self.assertTrue(hub_view(bot).is_persistent())
                self.assertNotIn("Выплачено",str(hub.to_dict()))
        asyncio.run(scenario())

    def test_manager_download_detects_truncation_and_age_error(self):
        peer=ManagerConnection("operator@test.example")
        data=b"age-encryption.org/v1\npayload"
        metadata={"bytes":len(data),"sha256":hashlib.sha256(data).hexdigest()}
        for raw,valid in ((json.dumps(metadata).encode()+b"\n"+data,True),
                          (json.dumps(metadata).encode()+b"\n"+data[:-1],False),
                          (b'{"error":"Invalid age key"}\n',False)):
            def request(operation,*,output,**_):
                self.assertEqual(operation,"download_verified")
                output.write(raw)
            with patch.object(peer,"request",side_effect=request):
                result=io.BytesIO()
                if valid:
                    peer.verified_download(result,backup="sample",recipient="age1...")
                    self.assertEqual(result.getvalue(),data)
                else:
                    with self.assertRaises(ValueError):
                        peer.verified_download(result,backup="sample",recipient="age1...")

    def test_native_labels_compact_management_and_ack_guard(self):
        async def scenario():
            guild=SimpleNamespace(get_channel=lambda _:None,get_role=lambda _:None)
            draft=EventDraft(None,SimpleNamespace(guild_id=100,user=SimpleNamespace(id=1)),
                             self.db.settings(100),"regular")
            routing=RoutingForm(draft,guild)
            self.assertEqual([label.text for label in routing.children],
                             ["Кто может участвовать","Кого уведомить","Голосовой канал","Канал публикации"])
            view=EventControl(None,1)
            view.simple=True
            view.build()
            self.assertEqual(len(view.children),8)
            view.closed=True
            view.build()
            self.assertEqual(len(view.children),5)
            interaction=SimpleNamespace(response=SimpleNamespace(type=discord.InteractionResponseType.channel_message))
            self.assertFalse(can_report_interaction_error(interaction,AttributeError()))
        asyncio.run(scenario())

    def test_capture_review_requires_leadership_after_role_check(self):
        async def scenario():
            member=SimpleNamespace(id=3)
            ctx=SimpleNamespace(user=member)
            bot=SimpleNamespace(system_owner_id=AsyncMock(return_value=1),tier=AsyncMock(return_value=1))
            with patch("majestic.capt_discord.reviewer",new=AsyncMock()) as reviewer:
                with self.assertRaisesRegex(ValueError,"руководству"):
                    await capt_administrator(bot,ctx)
                bot.tier.return_value=2
                await capt_administrator(bot,ctx)
                reviewer.assert_awaited_with(bot,ctx)
        asyncio.run(scenario())
