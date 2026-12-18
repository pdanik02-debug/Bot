"""RC7 contracts exercised with synthetic SQLite and mocked Discord traffic."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import discord

from majestic.capt_status import status_model
from majestic.control import wizard_reply
from majestic.discord_admin import FinanceCleanupModal,authorize
from majestic.discord_logs import member_embed,decision_embed,reconcile_discord_logs
from majestic.discord_response import committed,report_error
from majestic.family_features import QUESTIONS
from majestic.server import Server
from majestic.service_discord import answer_fields,answer_pages,application_caption,review_embed,service_embed,ServicePanel,require_candidate
from majestic.store import Store


class RC7Tests(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path=Path(folder.name)/"test.sqlite3"
        self.store=Store(self.path)
        self.now=int(time.time())
        for guild in (101,201):
            self.store.update_settings(guild,zone="UTC",family_roles=[90],capt_rate=25000,capt_damage_rate=6000,
                recruitment={"voice":115,"grant_roles":[90],"review":112,"public":113})
            self.store.update_directory(guild,[(7,"Игрок","Семья","",False,True)],
                profiles=[(7,"Игрок","1234","",{90:["Семья",""]},"","")])

    def routes(self,guild=101):
        self.store.save_discord_routes(guild,7,[{},{"review":112,"public":113}],
            {"membership_log":110,"recruitment_log":111},{"review":112,"public":113})

    def application(self,member,guild=101):
        answers={q["id"]:str(member+1000) if q["type"]=="number" else f"Кандидат {member}" for q in QUESTIONS}
        draft=self.store.recruitment_draft(guild,member,QUESTIONS,answers,versioned=True)
        return self.store.recruitment_submit(guild,member,b"original-png","photo.png",expected=draft[2])

    def event(self,kind="regular",guild=101,active=False):
        number=self.store.create(guild=guild,channel=102,organizer=7,role=0,title="Событие",description="",starts=self.now+60,
                                place="",kind="Событие",mandatory=False,emergency=False,members=[],event_type=kind,
                                registration={"capacity":20,"extras":{"rc5_event":True,"rc4_finish_minutes":5}})
        self.store.signup(number,7,"Игрок",[90])
        if active:
            return number
        if kind=="regular":
            self.store.transition(number,"completed")
        else:
            self.store.checkin(number,7,now=self.now)
            self.store.finish_capt(guild,number,7,"win")
            rev=self.store.capt_detail(guild,number)["revision"]
            self.store.capt_change(guild,number,7,"submit",member=7,expected=rev,value=3,damage=1000)
            self.store.capt_change(guild,number,7,"close_intake",expected=rev+1)
            self.store.capt_change(guild,number,7,"approve",expected=rev+2)
        return number

    def test_T01_T02_T03_membership_repeat_reopen_and_separate_routes(self):
        self.routes()
        event={"name":"@everyone Alice","avatar":"https://cdn.discordapp.com/example.png",
               "joined":self.now-3600,"created":self.now-10000,"total":22}
        self.assertTrue(self.store.discord_membership_event(101,7,True,event))
        self.assertFalse(self.store.discord_membership_event(101,7,True,event))
        self.store=Store(self.path)
        self.assertTrue(self.store.discord_membership_event(101,7,False,event|{"total":21}))
        self.assertTrue(self.store.discord_membership_event(101,7,True,event|{"joined":self.now}))
        self.assertTrue(self.store.discord_membership_event(201,7,True,event))
        jobs=self.store.discord_delivery()
        self.assertEqual([(job["guild"],job["kind"]) for job in jobs],[(101,"membership")]*3)
        texts=[member_embed(job["payload"],job["stamp"]).to_dict() for job in jobs]
        self.assertEqual(sum("Присоединился" in data["title"] for data in texts),2)
        self.assertTrue(all(data["thumbnail"]["url"]==event["avatar"] for data in texts))
        self.assertTrue(any(field["name"]=="На сервере" for data in texts for field in data["fields"]))
        self.store.update_settings(101,recruitment={"review":114,"voice":115})
        self.assertEqual(self.store.discord_routes(101),{"membership_log":110,"recruitment_log":111})
        self.assertFalse(self.store.discord_routes(201))

    def test_T04_T05_T06_T08_T09_T10_T13_recruitment_cards_and_lifecycle(self):
        self.routes()
        self.assertEqual(service_embed("recruitment",{"description":"Своя фраза"}).description,"Своя фраза")
        self.assertEqual(service_embed("recruitment",{}).title,"Набор в семью")
        async def public():
            self.assertEqual([child.label for child in ServicePanel(None,"recruitment").children],
                             ["Подать заявку","Моя заявка"])
        asyncio.run(public())
        qs=[{"id":str(i),"label":str(i)} for i in range(12)]
        ans={str(i):"Я"*1000+str(i) for i in range(12)}
        pages=answer_pages(answer_fields(qs,ans))
        self.assertGreater(len(pages),1)
        self.assertEqual([value for page in pages for _,value,_ in page],[ans[str(i)] for i in range(12)])
        with self.assertRaisesRegex(ValueError,"фотографию"):
            self.store.recruitment_submit(101,88)
        number=self.application(88)
        self.assertTrue(self.store.recruitment_status(101,88)["created"])
        self.store.recruitment_action(101,number,7,"interview")
        self.assertEqual(self.store.recruitment_voice_state(101,88,"waiting",115),number)
        record=self.store.recruitment_row(101,number)
        self.assertIn("голосовом",application_caption(record)[0])
        self.assertEqual(record["photo"],b"original-png")
        embed=review_embed(record,115)
        self.assertEqual(embed.title,"Кандидат 88 | 1088")
        self.assertTrue(any(field.value=="<@7>" for field in embed.fields))
        self.assertEqual(self.store.discord_delivery(),[])
        self.store.recruitment_voice_state(101,88,"left",115)
        self.assertIn("Покинул",application_caption(self.store.recruitment_row(101,number))[0])
        self.store.recruitment_action(101,number,7,"claim")
        self.store.recruitment_action(101,number,7,"accepted",roles=[90])
        data=decision_embed(self.store.recruitment_row(101,number)).to_dict()
        self.assertEqual(data["title"],"✅ Принят в семью")
        self.assertTrue(any(field["value"]=="<@&90>" for field in data["fields"]))
        self.assertNotIn("thumbnail",data)
        self.assertEqual(len(self.store.discord_delivery()),1)
        self.assertNotEqual(self.application(88),number)
        self.assertEqual(self.store.accept_recruitment_by_membership(101,[88]),[number+1])
        manual=self.store.recruitment_row(101,number+1)
        self.assertIn("исполнитель неизвестен"," ".join(field.value for field in decision_embed(manual).fields))
        cancellation=self.application(89)
        self.store.recruitment_action(101,cancellation,89,"cancelled","Кандидат отменил подачу")
        self.assertEqual(self.store.recruitment_status(101,89)["decision"],"cancelled")

    def test_T13_revalidated_role_and_changed_review_route(self):
        self.routes()
        number=self.application(88)
        self.store.recruitment_message(101,number,112,900)
        self.assertFalse(self.store.recruitment_pending_messages())
        self.store.save_discord_routes(101,7,[self.store.discord_routes(101),{"review":112,"public":113}],
            {"membership_log":110,"recruitment_log":111},{"review":114,"public":113})
        self.assertIn((101,number),self.store.recruitment_pending_messages())
        member=Obj(roles=[Obj(id=90)],bot=False,pending=False)
        with self.assertRaisesRegex(ValueError,"семейной роли"):
            require_candidate(101,member,self.store.settings(101))
        member.roles=[]
        require_candidate(101,member,self.store.settings(101))

    def test_T07_submission_single_row_under_concurrency(self):
        member=98
        answers={q["id"]:"4242" if q["type"]=="number" else "Ник" for q in QUESTIONS}
        _,_,version=self.store.recruitment_draft(101,member,QUESTIONS,answers,versioned=True)
        def submit(_):
            try:
                return self.store.recruitment_submit(101,member,b"synthetic-photo","photo.png",expected=version)
            except ValueError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            numbers=list(pool.map(submit,range(2)))
        self.assertEqual(len([number for number in numbers if number]),1)
        self.assertEqual(len(self.store.recruitment_rows(101)),1)
        self.assertEqual(len(Store(self.path).recruitment_pending_messages()),1)

    def test_T11_commit_reply_uses_original_and_safe_failure_is_private(self):
        async def run():
            interaction=Obj(extras={},response=Obj(is_done=lambda:True,
                type=discord.InteractionResponseType.deferred_channel_message),
                edit_original_response=AsyncMock(),followup=Obj(send=AsyncMock()))
            committed(interaction)
            await report_error(interaction,OSError("delivery failed"))
            self.assertIn("сохранено",interaction.edit_original_response.call_args.kwargs["content"])
            interaction.followup.send.assert_not_awaited()
            await wizard_reply(interaction,"Подтверждено")
            self.assertEqual(interaction.edit_original_response.call_args.kwargs["content"],"Подтверждено")
        asyncio.run(run())

    def test_T12_decision_delivery_retry_and_owned_source_cleanup(self):
        self.routes()
        number=self.application(81)
        self.store.recruitment_message(101,number,112,412)
        self.store.recruitment_action(101,number,7,"rejected","Причина")
        async def run():
            source=Obj(author=Obj(id=1),delete=AsyncMock())
            source_channel=Obj(guild=Obj(id=101),fetch_message=AsyncMock(return_value=source))
            target=Obj(id=111,send=AsyncMock(side_effect=OSError("offline")))
            async def history(**kwargs):
                for item in ():
                    yield item
            target.history=history
            guild=Obj(id=101,unavailable=False,get_channel_or_thread=lambda _:source_channel)
            bot=Obj(user=Obj(id=1),get_guild=lambda _:guild,event_lock=lambda _:asyncio.Lock(),
                    call=AsyncMock(side_effect=lambda name,*a,**kw:getattr(self.store,name)(*a,**kw)))
            with patch("majestic.discord_logs.configured_text_channel",new=AsyncMock(return_value=target)), \
                 patch("majestic.service_discord.private_channel"):
                await reconcile_discord_logs(bot)
                source.delete.assert_not_awaited()
                self.store=Store(self.path)
                with self.store.db() as db:
                    db.execute("UPDATE rc7_delivery SET due=0")
                target.send.side_effect=None
                target.send.return_value=Obj(id=518)
                await reconcile_discord_logs(bot)
                source.delete.assert_awaited_once()
                self.assertFalse(self.store.discord_delivery())
                await reconcile_discord_logs(bot)
                source.delete.assert_awaited_once()
        asyncio.run(run())

    def test_T16_to_T19_personal_state_reserve_and_attendance_are_independent(self):
        event={"starts":1000,"state":"active"}
        config={"rc4_finish_minutes":5,"capacity":20,"closes":1000,"auto_finish_due":1300}
        base={"member":7,"reserved":False,"present":False,"ready":False}
        self.assertEqual(status_model(event,config,[],7,650)[2],("join",))
        self.assertEqual(status_model(event,config,[base],7,699)[2],("leave",))
        self.assertEqual(status_model(event,config,[base],7,700)[2],("check","leave"))
        self.assertEqual(status_model(event,config,[base],7,1300)[2],("leave",))
        reserve=base|{"reserved":True}
        self.assertEqual(status_model(event,config,[reserve],7,700)[2],("ready","leave"))
        self.assertEqual(status_model(event,config,[reserve|{"ready":True}],7,700)[2],("leave",))
        self.assertEqual(status_model(event,config,[base|{"ready":True}],7,700)[2],("check","leave"))
        self.assertIn("явка",status_model(event,config,[base|{"present":True}],7,700)[0])
        self.assertEqual(status_model(event|{"state":"completed"},config,[base],7,1300)[2],())
        self.assertEqual(status_model(event|{"state":"cancelled"},config,[base],7,1300)[2],())

    def test_T20_T21_T22_deletion_preserves_old_debt_outside_main_list(self):
        regular=self.event()
        capture=self.event("capt")
        day=datetime.fromtimestamp(self.now,timezone.utc).date().isoformat()
        self.assertEqual([row["id"] for row in self.store.discord_regular_dues(101)],[regular])
        self.assertEqual(self.store.discord_capture_dues(101,day)[0]["amount"],75000)
        preview=self.store.capt_preview(101,day,[capture])
        statement=self.store.capt_sheet_action(101,7,"quick_export",day=day,events=[capture],
                                               digest=preview["digest"],operation="fixture")
        self.assertFalse(self.store.discord_capture_dues(101,day))
        self.assertEqual(self.store.event_deletion_preview(101,capture)["amount"],75000)
        self.store.trash_operation(101,[regular,capture],7,"delete")
        self.store=Store(self.path)
        self.assertFalse(self.store.event_cards(101,history=True))
        self.assertFalse(self.store.discord_regular_dues(101))
        self.assertEqual([row["id"] for row in self.store.discord_regular_dues(101,archived=True)],[regular])
        self.assertEqual(self.store.capt_sheet(101,statement["id"])["file_text"],statement["file_text"])
        self.assertEqual(Server(self.store,"test-only").read_value("capt_blocking_sheets",[101,[capture]],{}),[])
        with self.assertRaises(ValueError):
            self.store.capt_preview(101,day,[capture],archived=True)
        with self.assertRaises(ValueError):
            self.store.trash_operation(101,[regular],7,"restore")

    def cleanup(self,mode,guild=101):
        plan=self.store.finance_cleanup_plan(guild,mode)
        receipt=uuid4().hex
        self.store.prepare_finance_cleanup(guild,7,mode,receipt,plan["digest"])
        return plan,receipt

    def test_T23_T24_T25_T26_cleanup_preserves_stats_and_blocks_financial_replay(self):
        settled=self.event()
        old=self.store.settlement_export(101,7,settled,"a"*32,[7],mode="premium",profit=10000,percent=25)
        self.store.settlement_action(101,7,old["id"],"pay")
        due=self.event("capt")
        statement=self.event()
        exported=self.store.settlement_export(101,7,statement,"b"*32,[7],mode="premium",profit=40000,percent=50)
        active=self.event(active=True)
        foreign=self.event(guild=201)
        day=datetime.fromtimestamp(self.now,timezone.utc).date().isoformat()
        stats=self.store.capt_statistics(101,0,self.now+120)
        plan,receipt=self.cleanup("closed")
        def commit(guild=101,phrase="ОЧИСТИТЬ ВЫПЛАТЫ",renounce=False):
            return self.store.apply_finance_cleanup(guild,7,"closed",receipt,plan["digest"],phrase,renounce=renounce)
        with self.assertRaises(ValueError):
            commit(201)
        with self.assertRaises(ValueError):
            commit(phrase="СБРОС")
        with patch.object(self.store,"_log",side_effect=RuntimeError("transaction fault")):
            with self.assertRaises(RuntimeError):
                commit()
        self.assertEqual(len(self.store.finance_history(101)),2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first,second=pool.map(lambda _:commit(),range(2))
        self.assertEqual(first,second)
        self.assertEqual([x["number"] for x in self.store.finance_history(101)],[exported["id"]])
        self.assertEqual(self.store.personal_paid(101,7)[0],0)
        self.assertEqual(self.store.discord_capture_dues(101,day)[0]["id"],due)
        plan,receipt=self.cleanup("full")
        with self.assertRaises(ValueError):
            self.store.apply_finance_cleanup(101,7,"full",receipt,plan["digest"],"ОЧИСТИТЬ ВЫПЛАТЫ")
        self.store.apply_finance_cleanup(101,7,"full",receipt,plan["digest"],"ОЧИСТИТЬ ВЫПЛАТЫ",renounce=True)
        self.assertEqual(self.store.finance_history(101),[])
        self.assertEqual(self.store.discord_capture_dues(101,day),[])
        self.assertEqual(self.store.capt_statistics(101,0,self.now+120),stats)
        self.assertEqual(self.store.event(active)["state"],"active")
        self.assertIsNotNone(self.store.event(foreign))
        with self.assertRaises(ValueError):
            self.store.capt_preview(101,day,[due])
        with self.assertRaises(ValueError):
            self.store.settlement_action(101,7,exported["id"],"pay")
        with self.store.db() as db:
            self.assertEqual(db.execute("SELECT state FROM rc4_settlements WHERE id=?",(exported["id"],)).fetchone()[0],"exported")

    def test_T25_backup_corruption_and_discord_owner_scope(self):
        self.event("capt")
        plan,receipt=self.cleanup("full")
        with self.store.db() as db:
            file=db.execute("SELECT backup FROM rc7_finance_operations").fetchone()[0]
        Path(file).write_bytes(b"corrupted")
        with self.assertRaisesRegex(ValueError,"Контрольная сумма"):
            self.store.apply_finance_cleanup(101,7,"full",receipt,plan["digest"],"ОЧИСТИТЬ ВЫПЛАТЫ",renounce=True)

        async def run():
            bot=Obj(require_owner=AsyncMock(side_effect=ValueError("Владелец")),require_guild=AsyncMock())
            current=Obj(guild_id=101,user=Obj(id=7))
            with self.assertRaisesRegex(ValueError,"Владелец"):
                await authorize(bot,current,(101,7),owner=True)
            with self.assertRaisesRegex(ValueError,"собственное"):
                await authorize(bot,current,(201,7),owner=True)
            modal=FinanceCleanupModal(bot,(101,7),"full",receipt,plan["digest"])
            self.assertEqual(len(modal.children),2)
        asyncio.run(run())
