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
from majestic.capt_results import TXT_HEADER
from majestic.payout_discord import selected_page
from majestic.store import Store


class RC6Tests(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store=Store(Path(folder.name)/"isolated.sqlite3")
        self.store.update_settings(100,family_roles=[77],zone="Europe/Moscow")
        self.store.update_directory(100,[(p,f"Игрок {p}","Семья","",False,True) for p in range(1,27)],
            profiles=[(p,f"Игрок {p}",str(423304+p),"",{77:["Семья",""]},"","") for p in range(1,27)])
        self.day=datetime.now(ZoneInfo("Europe/Moscow")).date().isoformat()

    def event(self,kills,kind="win"):
        start=int(time.time())+10
        event=self.store.create(guild=100,channel=20,organizer=1,role=0,title="Тест",description="",starts=start,
            place="",kind="Капт",mandatory=False,emergency=False,members=[(1,"Игрок")],event_type="capt")
        self.store.signup(event,1,"Игрок",[77])
        self.store.checkin(event,1,now=start)
        self.store.finish_capt(100,event,3,kind)
        rev=self.store.capt_detail(100,event)["revision"]
        self.store.capt_change(100,event,1,"submit",expected=rev,member=1,value=kills)
        self.store.capt_change(100,event,3,"approve",expected=rev+1)
        return event

    def test_independent_calc_preview_idempotency_exact_txt_and_paid_history(self):
        fields=dict(amount="1000000",percent="35",comment="Премия семьи",members=[1,2,3,4,5])
        preview=self.store.payout_preview(100,**fields)
        self.assertEqual((preview["fund"],preview["each"],preview["remainder"]),("350000",70000,"650000"))
        self.assertTrue(preview["text"].startswith(TXT_HEADER))
        self.assertEqual(set(preview["text"].splitlines()[1:]),{f"{423304+i};70000;Премия семьи" for i in range(1,6)})
        repeat=lambda _: self.store.payout_action(100,4,"draft",operation="a"*32,digest=preview["digest"],parameters=fields)
        with ThreadPoolExecutor(4) as pool:
            records=list(pool.map(repeat,range(4)))
        number=records[0]["id"]
        self.assertEqual({row["id"] for row in records},{number})
        self.assertRaises(ValueError,self.store.payout_record,101,number)
        self.store.payout_action(100,4,"approve",number=number)
        saved=self.store.payout_action(100,4,"export",number=number)
        self.assertEqual(saved["state"],"exported")
        self.store.payout_action(100,4,"pay",number=number,reason="Проверено")
        self.assertRaises(ValueError,self.store.payout_action,100,4,"cancel",number=number,reason="Отмена")
        reopened=Store(self.store.path).payout_action(100,4,"export",number=number)
        self.assertTrue(reopened["repeated"])
        self.assertEqual(reopened["snapshot"]["text"],preview["text"])

    def test_decimal_validation_zero_and_selection_on_other_page(self):
        rows=self.store.payout_candidates(100)
        selected=selected_page(set(),rows[:20],[str(rows[0]["member"])])
        selected=selected_page(selected,rows[20:],[str(rows[-1]["member"])])
        self.assertEqual(selected,{rows[0]["member"],rows[-1]["member"]})
        preview=self.store.payout_preview(100,"100","10.5","Тест",[1,2,3])
        self.assertEqual((preview["each"],preview["fund_remainder"]), (3,"0.5"))
        self.assertFalse(self.store.payout_preview(100,"100","0","Тест",[1])["text"])
        for values in (("nan","10","Тест"),("0","101","Тест"),("10","35","Оплата;копия"),("10","35","a\nb")):
            self.assertRaises(ValueError,self.store.payout_preview,100,*values,[1])
        self.assertRaises(ValueError,self.store.payout_preview,100,"100","50","Тест",[5000])

    def test_global_rate_is_atomic_rejects_old_plan_and_keeps_paid_and_loss(self):
        win=self.event(9)
        loss=self.event(5,"loss")
        paid=self.event(1)
        def exported(event):
            preview=self.store.capt_preview(100,self.day,[event])
            draft=self.store.capt_sheet_action(100,9,"draft",day=self.day,events=[event],digest=preview["digest"])
            self.store.capt_sheet_action(100,9,"approve",sheet=draft["id"])
            return self.store.capt_sheet_action(100,9,"export",sheet=draft["id"])
        old=exported(win)
        locked=exported(paid)
        self.store.capt_sheet_action(100,9,"pay",sheet=locked["id"],reason="Сверено")
        plan=self.store.capt_rate_preview(100,25000)
        self.assertEqual((plan["before"],plan["after"]),(0,0))
        self.assertEqual({row["reason"] for row in plan["exclusions"]},{"В экспортированном TXT","Оплачено","Поражение"})
        self.assertEqual(self.store.settings(100)["capt_rate"],20000)
        self.store.capt_rate_apply(100,9,25000,digest=plan["digest"],reason="Ставка",cancel_sheets=True)
        self.assertRaises(ValueError,self.store.capt_rate_apply,100,9,25000,digest=plan["digest"],reason="Старая форма")
        self.assertEqual(self.store.capt_sheet(100,old["id"])["state"],"exported")
        self.assertEqual(self.store.capt_sheet(100,old["id"])["file_text"],old["file_text"])
        self.assertEqual(self.store.capt_detail(100,loss)["rate"],20000)
        self.assertEqual(self.store.capt_sheet(100,locked["id"])["file_text"],locked["file_text"])

    def test_correction_while_closed_and_atomic_delete_with_sheet(self):
        event=self.event(2)
        rev=self.store.capt_detail(100,event)["revision"]
        self.store.capt_change(100,event,9,"correct",expected=rev,member=1,value=3,reason="Проверка")
        detail=self.store.capt_detail(100,event)
        self.assertTrue(detail["approved"])
        self.assertRaises(ValueError,self.store.capt_change,100,event,1,"submit",
                          expected=detail["revision"],member=1,value=7)
        self.store.capt_change(100,event,9,"rate",expected=detail["revision"],value=10000,reason="Исключение")
        self.assertEqual(len(self.store.capt_rate_preview(100,25000)["exclusions"]),1)
        self.assertEqual(len(self.store.capt_rate_preview(100,25000)["events"]),0)
        cfg=self.store.capt_detail(100,event)
        self.store.capt_change(100,event,9,"global_rate",expected=cfg["revision"],reason="Общая")
        preview=self.store.capt_preview(100,self.day,[event])
        draft=self.store.capt_sheet_action(100,9,"draft",day=self.day,events=[event],digest=preview["digest"])
        self.store.capt_sheet_action(100,9,"approve",sheet=draft["id"])
        self.assertRaises(ValueError,self.store.trash_operation,100,[event],9,"delete",
                          cancel_sheets=[draft["id"]],reason="Тест отмены")
        self.store.trash_operation(100,[event],9,"delete")
        self.assertIsNone(self.store.event(event))
        self.assertEqual(self.store.capt_sheet(100,draft["id"])["state"],"approved")

    def test_large_roster_uses_one_list_without_files(self):
        event=self.event(3)
        async def run():
            async with FamilyBot(self.store) as bot:
                card=await bot.presentation(self.store.event(event))
                self.assertIn("Киллы: 3",card["embed"].description)
                self.assertIn("Игрок 1",card["embed"].description)
                self.assertNotIn("files",card)
                self.assertIn(f"cramer:roster:{event}",[button.custom_id for button in card["view"].children])
        asyncio.run(run())
