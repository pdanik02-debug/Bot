import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from majestic.bot import FamilyBot
from majestic.capt_discord import CaptCompletion
from majestic.capt_results import capt_payment, combat_number
from majestic.family_features import QUESTIONS
from majestic.manager_protocol import silent_process_options
from majestic.store import Store
from test_audit_scenarios import Interaction
from test_discord_inventory import Gateway, guild_payload


class RC3Tests(unittest.TestCase):
    def setUp(self):
        work=TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.store=Store(Path(work.name)/"test.sqlite")
        self.store.update_settings(100,zone="UTC",family_roles=[101],access={"caller":[102]})

    def event(self,count=34,**params):
        when=int(time.time())+60
        participants=[(n,f"Игрок {n}") for n in range(1,count+1)]
        self.store.update_directory(100,[],profiles=[
            (n,name,str(40000+n),"",{101:["Семья",""]},name,"") for n,name in participants])
        event=self.store.create(guild=100,channel=110,organizer=92,role=0,title="Капт",description="",
                starts=when,place="",kind="Капт",mandatory=False,emergency=False,members=participants,
                registration={"capacity":count-1,"closes":when},event_type="capt",**params)
        for n,name in participants:
            self.store.signup(event,n,name,[101])
            if n<count-1:
                self.store.checkin(event,n,now=when-1)
        self.store.ready(event,count,now=when-1)
        return event

    def test_formula_includes_every_example_and_rejects_invalid_input(self):
        rows=[("3","1500","win",60000),("2","2000","win",40000),("0","1500","win",15000),
              ("0","750","win",5000),("0","499","win",0),("0","500","win",5000),("1","5000","win",20000),
              ("","1000","win",10000),("2","","win",40000),("","","win",0),("5","3000","loss",0)]
        for kills,damage,outcome,expected in rows:
            with self.subTest(kills=kills,damage=damage,outcome=outcome):
                self.assertEqual(capt_payment(outcome,combat_number(kills),combat_number(damage),20000,5000)[0],expected)
        for value in ("-1","1.5","abc","٢",True,1.5,1_000_000_001):
            with self.subTest(value=value),self.assertRaises(ValueError):
                combat_number(value)

    def test_completion_and_paid_snapshot_with_32_attendees_and_restart(self):
        event=self.event()
        entries={1:(3,1900),32:(0,1500)}
        preview=self.store.capt_finish_preview(100,event,"win",entries)
        self.assertEqual(len(preview["players"]),32)
        self.assertEqual(preview["total"],75000)
        self.assertRaises(ValueError,self.store.complete_capt_results,100,event,92,"win",entries,digest="stale")
        def finish():
            try:
                self.store.complete_capt_results(100,event,92,"win",entries,digest=preview["digest"])
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(lambda _:finish(),range(2))),[False,True])
        reopened=Store(self.store.path)
        row=reopened.capt_detail(100,event)
        self.assertEqual(row["players"][-1]["basis"],"damage")
        self.assertEqual(row["players"][-1]["damage"],1500)
        self.assertEqual(reopened.event_scope(event)[2],set(range(1,33)))
        from datetime import datetime,timezone
        day=datetime.fromtimestamp(row["completed_at"],timezone.utc).date().isoformat()
        statement=reopened.capt_preview(100,day,[event])
        self.assertEqual(statement["text"],"staticId;amount;comment\r\n40001;60000;Капты\r\n40032;15000;Капты\r\n")
        draft=reopened.capt_sheet_action(100,92,"draft",day=day,events=[event],digest=statement["digest"])
        for action in ("approve","export","pay"):
            reopened.capt_sheet_action(100,92,action,sheet=draft["id"],reason="Тест")
        plan=reopened.capt_rate_preview(100,25000,damage_rate=1000)
        reopened.capt_rate_apply(100,92,25000,damage_rate=1000,digest=plan["digest"],reason="Тест")
        self.assertEqual(reopened.capt_detail(100,event)["damage_rate"],5000)
        self.assertEqual(reopened.capt_sheet(100,draft["id"])["file_text"],statement["text"])

    def test_discord_pagination_preserves_first_and_last_page_values(self):
        async def run():
            event=self.event()
            guild=Gateway(self.store,[guild_payload(100,"TEST")]).guilds[0]
            actor=guild.get_member(92)
            async with FamilyBot(self.store) as bot:
                def interaction():
                    return Interaction(guild,actor)
                first=interaction()
                session=CaptCompletion(bot,first,event,"win")
                await session.show(first)
                def use(current,text):
                    return next(item for item in current.response_view().children if getattr(item,"label","")==text)
                first_pick=first.response_view().children[0]
                first_pick._values=["1"]
                editor=interaction()
                await first_pick.callback(editor)
                modal=editor.response.send_modal.call_args.args[0]
                modal.kills._value="2"
                modal.damage._value="10000"
                current=interaction()
                await modal.on_submit(current)
                for _ in range(6):
                    following=interaction()
                    await use(current,"Далее ›").callback(following)
                    current=following
                last_pick=current.response_view().children[0]
                last_pick._values=["32"]
                editor=interaction()
                await last_pick.callback(editor)
                modal=editor.response.send_modal.call_args.args[0]
                modal.kills._value=""
                modal.damage._value="501"
                updated=interaction()
                await modal.on_submit(updated)
                summary=interaction()
                await use(updated,"Предпросмотр выплат").callback(summary)
                await use(summary,"Подтвердить завершение").callback(interaction())
                self.assertEqual(sum(p["amount"] for p in self.store.capt_detail(100,event)["players"]),45000)
        asyncio.run(run())

    def test_recruitment_versions_and_legacy_draft_attachment_survive_submission(self):
        answers={q["id"]:"43" if q["type"]=="number" else "Test" for q in QUESTIONS}
        _,_,first=self.store.recruitment_draft(100,93,QUESTIONS,answers,versioned=True)
        with self.store.db() as db:
            db.execute("INSERT INTO rc3_recruitment_photo VALUES(?,?,?,?)",(100,93,b"old bytes","character.png"))
        _,_,second=self.store.recruitment_draft(100,93,answers={"age":"44"},expected=first,versioned=True)
        self.assertIsNone(self.store.recruitment_status(100,93))
        with self.assertRaises(ValueError):
            self.store.recruitment_submit(100,93,expected=first)
        number=self.store.recruitment_submit(100,93,expected=second)
        self.assertIsNone(self.store.recruitment_row(100,number)["photo"])
        with self.store.db() as db:
            archived=db.execute("SELECT photo,filename FROM rc8_legacy_draft_attachments WHERE draft_key=?",(first[0],)).fetchone()
            self.assertEqual(tuple(archived),(b"old bytes","character.png"))
        self.assertIsNone(self.store.recruitment_status(999,93))
        self.assertEqual(self.store.recruitment_status(100,93)["status"],"pending")
        self.store.recruitment_draft(100,93,QUESTIONS,answers)
        with self.assertRaisesRegex(ValueError,"активная"):
            self.store.recruitment_submit(100,93)

    def test_publication_receipt_and_preferences_are_scoped_after_restart(self):
        args=dict(guild=100,channel=110,organizer=92,role=0,title="Сбор",description="",
                  starts=int(time.time())+60,place="",kind="Сбор",mandatory=False,emergency=False,
                  members=[],request="receipt",preferences={"capacity":22})
        first=self.store.create(**args)
        reopened=Store(self.store.path)
        self.assertEqual(reopened.create(**args),first)
        self.assertEqual(reopened.event_preferences(100,92,"regular"),{"capacity":22})
        self.assertEqual(reopened.event_preferences(100,92,"capt"),{})
        self.assertEqual(reopened.event_preferences(100,93,"regular"),{})
        self.assertNotEqual(reopened.create(**(args|{"guild":101})),first)

    def test_silent_windows_background_option(self):
        with patch("majestic.manager_protocol.subprocess.CREATE_NO_WINDOW",0x08000000,create=True):
            self.assertEqual(silent_process_options(),{"creationflags":0x08000000})
