import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

from majestic.bot import FamilyBot
from majestic.capt_discord import reviewer
from majestic.capt_results import TXT_HEADER
from majestic.server import Server
from majestic.server_api import PROTOCOL, pack, unpack
from majestic.ssh_tunnel import arguments
from majestic.store import Store
from majestic.test_profile import TestProfile
from scripts.server_backup import bundle, restore_bundle


class CaptureTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = Store(self.root/"test.sqlite")
        self.store.update_settings(100,family_roles=[91],zone="Europe/Moscow",capt_review_roles=[93])
        self.save_profiles()
        self.day = datetime.now(ZoneInfo("Europe/Moscow")).date().isoformat()

    def save_profiles(self,ids=("423305","123456")):
        self.store.update_directory(100,[(i,f"Игрок {i}","Семья","",False,True) for i in (1,2)], profiles=[
            (i,f"Игрок {i}",value,"",{91:["Семья",""]},f"Игрок {i}","") for i,value in enumerate(ids,1)])

    def make(self,kind="capt",members=(1,),visits=(1,)):
        start = int(time.time())+30
        event = self.store.create(guild=100,channel=74,organizer=10,role=0,title="Капт",description="",starts=start,
            place="",kind="Сбор",mandatory=False,emergency=False,members=[(p,str(p)) for p in members],event_type=kind)
        for player in members:
            self.store.signup(event,player,str(player),[91])
        for player in visits:
            self.store.checkin(event,player,now=start)
        return event

    def action(self,event,key,actor=10,**fields):
        row = self.store.capt_detail(100,event)
        return self.store.capt_change(100,event,actor,key,expected=row["revision"],**fields)

    def finish(self,outcome,kills,*,rate=None):
        if rate is not None:
            self.store.update_settings(100,capt_rate=rate)
        event = self.make()
        self.store.finish_capt(100,event,10,outcome)
        self.action(event,"submit",actor=1,member=1,value=kills)
        self.action(event,"approve")
        return event

    def draft(self,*events):
        preview = self.store.capt_preview(100,self.day,events)
        return self.store.capt_sheet_action(100,10,"draft",day=self.day,events=events,digest=preview["digest"])

    def test_kills_and_rate_are_separate_from_attendance_and_losing_payouts(self):
        win = self.finish("win",3)
        loss = self.finish("loss",5)
        zero = self.finish("win",0)
        second = self.finish("win",2)
        newer = self.finish("win",2,rate=25_000)
        self.assertEqual(self.store.capt_preview(100,self.day,[win])["total"],60_000)
        self.assertEqual(self.store.capt_preview(100,self.day,[loss,zero])["total"],0)
        example = self.store.capt_preview(100,self.day,[win,loss,second])
        self.assertEqual(example["total"],100_000)
        self.assertEqual([(p["visits"],p["kills"],p["paid_kills"]) for p in example["entries"]],[(3,10,5)])
        self.assertEqual(example["text"],TXT_HEADER+"423305;100000;Капты\r\n")
        self.assertEqual(self.store.capt_preview(100,self.day,[win,newer])["total"],110_000)
        self.assertEqual(self.store.capt_detail(100,win)["rate"],20_000)
        self.assertRaises(ValueError,self.store.bonus_preview,100,win,100_000,35)

    def test_requires_outcome_and_nonempty_results_with_restart_and_lock(self):
        event = self.make(members=(1,2),visits=(1,))
        with self.assertRaisesRegex(ValueError,"победу"):
            self.store.transition(event,"completed")
        self.store.finish_capt(100,event,10,"win")
        self.store = Store(self.store.path)
        self.assertIsNone(self.store.capt_detail(100,event)["players"][0]["kills"])
        self.assertRaises(ValueError,self.action,event,"approve")
        self.assertRaises(ValueError,self.action,event,"submit",actor=2,member=2,value=3)
        self.assertRaises(ValueError,self.action,event,"submit",actor=2,member=1,value=3)
        self.action(event,"correct",member=1,value=0,reason="Подтверждённый ноль")
        self.assertRaises(ValueError,self.action,event,"submit",actor=1,member=1,value=4)
        self.action(event,"unlock",member=1,reason="Проверка")
        current = self.store.capt_detail(100,event)["revision"]
        self.action(event,"submit",actor=1,member=1,value=3)
        self.assertRaises(ValueError,self.store.capt_change,100,event,10,"rate",expected=current,value=10,reason="Проверка")
        self.action(event,"approve")
        self.action(event,"rate",value=25_000,reason="Проверка ставки")
        self.assertIsNotNone(self.store.capt_detail(100,event)["approved"])
        self.assertEqual(self.store.capt_preview(100,self.day,[event])["total"],75_000)
        self.assertRaises(ValueError,self.store.capt_detail,101,event)

    def test_two_parallel_sheets_cancel_export_pay_and_keep_snapshots(self):
        event = self.finish("win",3)
        drafts = [self.draft(event)["id"],self.draft(event)["id"]]
        def approve(sheet):
            try:
                return self.store.capt_sheet_action(100,10,"approve",sheet=sheet)
            except ValueError:
                return None
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(approve,drafts))
        first, = [row for row in outcomes if row]
        other = next(number for number in drafts if number!=first["id"])
        self.store.capt_sheet_action(100,10,"cancel",sheet=first["id"],reason="Отмена")
        self.assertTrue(approve(other))
        initial = self.store.capt_sheet_action(100,10,"export",sheet=other)
        repeated = self.store.capt_sheet_action(100,10,"export",sheet=other)
        self.assertTrue(repeated["repeated"])
        self.assertEqual(initial["file_text"],repeated["file_text"])
        self.store.capt_sheet_action(100,10,"pay",sheet=other,reason="Перевод проверен")
        self.assertRaises(ValueError,self.store.capt_sheet_action,100,10,"cancel",sheet=other,reason="Отмена")
        self.assertRaises(ValueError,self.store.capt_sheet,101,other)
        self.action(event,"correct",member=1,value=7,reason="Исправление после оплаты")
        self.assertEqual(self.store.capt_detail(100,event)["players"][0]["kills"],3)
        self.store.trash_operation(100,[event],10,"delete")
        self.assertEqual(self.store.capt_sheet(100,other)["file_text"],initial["file_text"])
        self.assertRaises(ValueError,self.store.capt_detail,100,event)

    def test_confirmed_draft_replay_survives_approval_and_restart(self):
        event=self.finish("win",3)
        preview=self.store.capt_preview(100,self.day,[event])
        fields={"day":self.day,"events":[event],"digest":preview["digest"],"operation":"discord-55"}
        with ThreadPoolExecutor(2) as pool:
            tasks=[pool.submit(self.store.capt_sheet_action,100,10,"draft",**fields) for _ in range(2)]
            first,second=[task.result() for task in tasks]
        self.assertEqual(first["id"],second["id"])
        self.store.capt_sheet_action(100,10,"approve",sheet=first["id"])
        reopened=Store(self.store.path)
        replay=reopened.capt_sheet_action(100,10,"draft",**fields)
        self.assertEqual((replay["id"],replay["state"],replay["repeated"]),(first["id"],"approved",True))
        with self.assertRaisesRegex(ValueError,"другого расчёта"):
            reopened.capt_sheet_action(100,10,"draft",**(fields|{"digest":"different"}))

    def test_conflicting_and_missing_static_are_reported(self):
        self.save_profiles(("", ""))
        event = self.finish("win",3)
        result = self.store.capt_preview(100,self.day,[event])
        self.assertEqual(result["total"],60_000)
        self.assertTrue(result["problems"])
        self.assertFalse(result["text"])
        self.save_profiles(("423305","423305"))
        other = self.make(members=(1,2),visits=(1,2))
        self.store.finish_capt(100,other,10,"win")
        for player in (1,2):
            self.action(other,"submit",actor=player,member=player,value=4)
        self.action(other,"approve")
        self.assertIn("у разных Discord",self.store.capt_preview(100,self.day,[other])["problems"][0])

    def test_timer_waits_for_outcome_and_legacy_payment_blocks_reopening(self):
        event = self.make()
        self.store.update_settings(100,auto_finish_capt=True)
        self.store.registration_state(event,10,"quiet")
        self.assertEqual(self.store.auto_finish(int(time.time())+301),[event])
        self.assertIsNone(self.store.capt_detail(100,event)["outcome"])
        self.assertRaises(ValueError,self.store.capt_preview,100,self.day,[event])
        self.store.finish_capt(100,event,10,"loss",historical=True,reason="Итог подтверждён")
        legacy = self.make()
        self.store.finish_capt(100,legacy,10,"win")
        with self.store.db() as db:
            db.execute("DELETE FROM capt_results WHERE event=?",(legacy,))
            db.execute("INSERT INTO contract_payouts VALUES(?,?,?,?)",(legacy,"423305;;Капт",10,0))
        self.assertRaises(ValueError,self.store.finish_capt,100,legacy,10,"win",historical=True,reason="Проверка")
        cancelled = self.make()
        self.store.transition(cancelled,"cancelled")
        self.assertNotIn(cancelled,[row["id"] for row in self.store.capt_day(100,self.day)[0]])

    def test_attendance_is_split_and_recalculates_after_removal(self):
        regular = self.make("regular")
        capt = self.make()
        self.store.transition(regular,"completed")
        self.store.finish_capt(100,capt,10,"loss")
        with self.store.db() as db:
            for event,count,marks in ((regular,10,2),(capt,5,3)):
                db.execute("UPDATE attendance_capture SET state='known' WHERE event=?",(event,))
                db.execute("DELETE FROM attendance_scope WHERE event=?",(event,))
                db.executemany("INSERT INTO attendance_scope VALUES(?,?,'[]')",((event,p) for p in range(1,count+1)))
                for member in range(2,marks+1):
                    db.execute("INSERT OR IGNORE INTO completed_lineup VALUES(?,?)",(event,member))
                    db.execute("INSERT INTO checkins VALUES(?,?,?,?)",(event,member,"attendance",0))
        summary = self.store.attendance_summary(100,0,2**62)
        self.assertEqual((summary["regular"]["rate"],summary["capt"]["rate"]),(.2,.6))
        self.store.remove_visit(100,capt,3,10)
        self.assertEqual(self.store.attendance_summary(100,0,2**62)["capt"]["rate"],.4)

    def test_backup_and_restore_database_with_images(self):
        image = self.root/"design-images"/"logo.png"
        image.parent.mkdir()
        image.write_bytes(b"fixture")
        event = self.finish("win",3)
        saved = bundle(self.store.path,self.root/"backups")
        recovered = restore_bundle(saved,self.root/"recovered")
        self.assertEqual((recovered/"design-images"/"logo.png").read_bytes(),b"fixture")
        self.assertEqual(Store(recovered/"database.sqlite3").capt_detail(100,event)["players"][0]["kills"],3)
        self.assertRaises(ValueError,restore_bundle,saved,recovered)

    def test_actual_reviewer_roles_and_in_memory_ephemeral_updates(self):
        async def scenario():
            async with FamilyBot(self.store) as bot:
                bot.system_owner_id = AsyncMock(return_value=10)
                player = Obj(id=1,roles=[Obj(id=91)],bot=False,pending=False)
                g = Obj(id=100,fetch_member=AsyncMock(return_value=player))
                edit = AsyncMock()
                message = Obj(edit=edit)
                def interaction():
                    return Obj(guild=g,guild_id=100,user=player,
                               response=Obj(is_done=lambda: False,defer=AsyncMock()),
                               followup=Obj(send=AsyncMock(return_value=message)))
                with self.assertRaisesRegex(ValueError,"роль проверки"):
                    await reviewer(bot,interaction())
                player.roles = [Obj(id=93)]
                await reviewer(bot,interaction())
                event = self.make()
                first,second,third = (interaction() for _ in range(3))
                await bot.personal_status(first,event,"Первое")
                await bot.personal_status(second,event,"Повтор")
                self.store.leave(event,1)
                await bot.personal_status(third,event,"Выход")
                first.followup.send.assert_awaited_once()
                second.followup.send.assert_not_called()
                third.followup.send.assert_not_called()
                third.response.defer.assert_awaited_once()
                edit.assert_awaited_once()
        asyncio.run(scenario())

    def test_test_api_scopes_capt_and_rejects_privilege_bypass(self):
        from aiohttp.test_utils import TestClient, TestServer
        async def run():
            server = Server(self.store,"a"*64,TestProfile(100,200))
            async with TestClient(TestServer(server.app())) as client:
                headers = {"Authorization":"Bearer "+"a"*64}
                async def request(kind,method,args,**kwargs):
                    reply = await client.post("/v1/rpc",headers=headers,json=pack([PROTOCOL,kind,method,args,kwargs]))
                    return reply.status,unpack(await reply.json())
                self.assertEqual((await request("read","capt_day",[100,self.day]))[0],200)
                self.assertEqual((await request("read","capt_day",[101,self.day]))[0],409)
                self.assertEqual((await request("write","update_settings",[100],capt_review_roles=[1]))[0],409)
        asyncio.run(run())
        self.assertIn("StrictHostKeyChecking=yes",arguments("cramer@host","https://tls.example:8443"))
        self.assertRaises(ValueError,arguments,"root@host","https://tls.example:8443")
