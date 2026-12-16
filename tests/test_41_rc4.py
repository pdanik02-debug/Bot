from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest import TestCase
from unittest.mock import patch

from majestic.store import Store
from majestic.discord_profiles import parse_nickname


class RC4Tests(TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db=Store(Path(folder.name)/"test.sqlite")
        self.db.update_settings(100,zone="UTC",family_roles=[20])
        self.db.update_directory(100,[(i,f"P{i}","Семья","",0,1) for i in range(1,5)],profiles=[
            (i,f"P{i}",str(1000+i),"",{20:["Семья",""]},f"P{i} | {1000+i}","") for i in range(1,5)])
        self.now=int(time.time())

    def event(self,kind="regular",minutes=5,capacity=3):
        return self.db.create(guild=100,channel=55,organizer=4,role=0,title="Тест",description="",
            starts=self.now+60,place="",kind="Тест",mandatory=False,emergency=False,members=[],
            event_type=kind,registration={"capacity":capacity,"extras":{"rc4_finish_minutes":minutes}})

    def test_regular_enrollment_marks_attendance_and_times_out_after_explicit_close(self):
        for delay in (5,10):
            event=self.event(minutes=delay,capacity=2)
            self.assertEqual(self.db.lineup(event),[])
            self.assertEqual(self.db.auto_close(self.now+60),[])
            self.db.signup(event,1,"One",[20],now=self.now+61)
            self.db.signup(event,2,"Two",[20],now=self.now+62,added_by=4)
            self.assertTrue(self.db.lineup(event)[0]["present"])
            self.assertFalse(self.db.lineup(event)[1]["present"])
            with self.assertRaisesRegex(ValueError,"свободных"):
                self.db.signup(event,3,"Three",[20],now=self.now+63)
            self.db.leave(event,1)
            self.db.signup(event,3,"Three",[20],now=self.now+64)
            with patch("majestic.registration.time.time",return_value=self.now+65):
                self.db.registration_state(event,4,"quiet")
            self.db=Store(self.db.path)
            self.assertEqual(self.db.auto_finish(self.now+65+delay*60-1),[])
            self.assertEqual(self.db.auto_finish(self.now+65+delay*60),[event])
            self.assertEqual(self.db.event_scope(event)[2],{3})
            with self.assertRaises(ValueError):
                self.db.signup(event,1,"One",[20])

    def test_capture_window_intake_and_approval_are_separate(self):
        event=self.event("capt",capacity=2)
        for i in range(1,4):
            self.db.signup(event,i,str(i),[20],now=self.now)
        self.assertTrue(self.db.ready(event,3,now=self.now))
        with self.assertRaises(ValueError):
            self.db.checkin(event,1,now=self.now-241)
        for i in (1,2):
            self.db.checkin(event,i,now=self.now-240)
        self.assertEqual(self.db.auto_close(self.now+60),[event])
        with self.assertRaises(ValueError):
            self.db.checkin(event,2,now=self.now+360)
        self.db.finish_capt(100,event,4,"win")
        row=self.db.capt_detail(100,event)
        with self.assertRaises(ValueError):
            self.db.capt_change(100,event,3,"submit",member=1,expected=row["revision"],value=1,damage=0)
        self.db.capt_change(100,event,1,"submit",member=1,expected=row["revision"],value=0,damage=1250)
        row=self.db.capt_detail(100,event)
        with self.assertRaisesRegex(ValueError,"Сначала"):
            self.db.capt_change(100,event,4,"approve",expected=row["revision"])
        self.db.capt_change(100,event,4,"close_intake",expected=row["revision"])
        row=self.db.capt_detail(100,event)
        self.assertEqual([(p["kills"],p["damage"],p["amount"]) for p in row["players"]],[(0,1250,10000),(0,0,0)])
        with self.assertRaisesRegex(ValueError,"Приём"):
            self.db.capt_change(100,event,1,"submit",member=1,expected=row["revision"],value=1,damage=0)
        self.db.capt_change(100,event,4,"approve",expected=row["revision"])
        day=datetime.now(timezone.utc).date().isoformat()
        preview=self.db.capt_preview(100,day,[event])
        sheet=self.db.capt_sheet_action(100,4,"quick_export",day=day,events=[event],
                                       digest=preview["digest"],operation="receipt")
        self.assertEqual(sheet["state"],"exported")
        self.assertIn("1001;10000;",sheet["file_text"])
        self.db.capt_sheet_action(100,4,"cancel",sheet=sheet["id"])
        self.assertEqual(self.db.capt_preview(100,day,[event])["total"],10000)

    def test_payout_conflicts_one_source_rounding_and_cancel(self):
        event=self.event()
        for i in (1,2,3):
            self.db.signup(event,i,str(i),[20])
        self.db.update_settings(100,finance={"exclude_users":[3]})
        self.db.transition(event,"completed")
        self.assertEqual([p["selected"] for p in self.db.settlement_players(100,event)[1]],[True,True,False])
        def export(receipt):
            try:
                return self.db.settlement_export(100,4,event,receipt,[1,2,3],mode="premium",profit="10",percent="100")
            except ValueError:
                return None
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(export,["a"*32,"b"*32]))
        item,=[row for row in results if row is not None]
        self.assertEqual(item["snapshot"]["text"].splitlines()[1:],["1001;4;Тест","1002;3;Тест","1003;3;Тест"])
        self.assertEqual(self.db.settlement_events(100),[])
        self.db.settlement_action(100,4,item["id"],"cancel")
        self.assertEqual(len(self.db.settlement_events(100)),1)
        next_item=self.db.settlement_export(100,4,event,"c"*32,[1,2],mode="contract")
        self.assertEqual(next_item["snapshot"]["text"],"1001;;Тест\r\n1002;;Тест\r\n")
        self.db.settlement_action(100,4,next_item["id"],"pay")
        with self.assertRaises(ValueError):
            self.db.settlement_action(100,4,next_item["id"],"cancel")

    def test_draft_restart_static_confirmation_and_period_backup(self):
        self.db.event_draft(100,4,"regular","regular",5,{"title":"Название"})
        self.db.event_draft(100,4,"capt","capt",3,{"title":"Капт"})
        restored=Store(self.db.path)
        self.assertEqual(restored.event_draft(100,4,"regular")[2]["title"],"Название")
        self.assertEqual(restored.event_draft(100,4,"capt")[2]["title"],"Капт")
        with self.assertRaises(ValueError):
            restored.event_draft(100,4,"capt","invalid",3,{})
        self.assertEqual(parse_nickname("Alexy | 561421 | Алексей"),("Alexy","561421","Алексей"))
        self.db.save_family_identity(100,1,4,"Alexy","561421")
        self.db.update_directory(100,[(1,"Alexy","Семья","",0,1)],profiles=[
            (1,"Alexy","111222","",{20:["Семья",""]},"Alexy | 111222","")],replace=False)
        preview=self.db.payout_preview(100,"100","100","Тест",[1])
        self.assertIn("конфликт Static ID",preview["problems"][0])
        self.assertEqual(self.db.directory(100,member=1)[0]["static_id"],"561421")
        result=self.db.backup_and_start_period(100,4)
        self.assertTrue((Path(self.db.path).parent/"backups"/result["backup"]).is_file())
        self.assertEqual(self.db.statistics_period(100),result["stamp"])

    def test_selected_test_archive_preserves_paid_rows_and_unselected_history(self):
        event=self.event()
        paid=self.event()
        for item in (event,paid):
            self.db.signup(item,1,"One",[20])
            self.db.transition(item,"completed")
        first=self.db.settlement_export(100,4,event,"d"*32,[1],mode="contract")
        last=self.db.settlement_export(100,4,paid,"e"*32,[1],mode="premium",profit=100,percent=50)
        self.db.settlement_action(100,4,last["id"],"pay")
        self.assertEqual([(r["state"],r["amount"]) for r in self.db.finance_history(100)],
                         [("paid",50),("exported",None)])
        with self.assertRaisesRegex(ValueError,"Оплаченная"):
            self.db.archive_test_rows(100,4,[event],[("event",first["id"]),("event",last["id"])])
        self.assertEqual(self.db.settlement(100,first["id"])["state"],"exported")
        archive=self.db.archive_test_rows(100,4,[event],[("event",first["id"])])
        self.assertEqual(archive["count"],2)
        self.assertEqual([row["id"] for row in self.db.event_cards(100,trash=True)],[event])
        self.assertEqual([row["number"] for row in self.db.finance_history(100)],[last["id"]])
        self.assertEqual(self.db.settlement(100,first["id"])["state"],"cancelled")
        self.assertEqual(self.db.settlement(100,last["id"])["state"],"paid")
