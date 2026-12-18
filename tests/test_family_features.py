import asyncio
import concurrent.futures
import tempfile
import time
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from majestic.family_features import QUESTIONS, calc_bonus
from majestic.render import event_embed, guild_style
from majestic.service_discord import photo_format, recipients_page
from majestic.store import Store, registration_defaults
from majestic.workspace import month_window


class FamilyFeaturesTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "isolated.sqlite"
        self.store = Store(self.path)
        self.starts = int(time.time()) + 600

    def event(self, kind="regular"):
        return self.store.create(guild=11, channel=100, organizer=1, role=0, title="БАНК",
                                 description="", starts=self.starts, place="", kind=kind, mandatory=False,
                                 emergency=False, members=[(x,str(x)) for x in range(1,5)], event_type=kind,
                                 registration={"capacity": 2, **registration_defaults(self.store.settings(11), self.starts)})

    def test_capt_priority_displaces_checked_but_preserves_ties(self):
        self.store.save_rank_priorities(11, True, [41], capt=True)
        self.store.save_rank_priorities(11, True, [42])
        for kind in ("regular", "capt"):
            number = self.event(kind)
            for user in (1, 2):
                self.assertFalse(self.store.signup(number, user, str(user), [41] if user == 1 else []))
                self.store.checkin(number, user, "attendance")
            self.assertEqual(self.store.signup(number, 3, "Three", [41]), kind == "regular")
            self.assertTrue(self.store.signup(number, 4, "Four", [41]))
            actual = {row["member"] for row in self.store.lineup(number) if not row["reserved"]}
            self.assertEqual(actual, {1,2} if kind == "regular" else {1,3})
            self.assertIn(number, self.store.auto_close(self.starts))
            self.assertEqual(self.store.event(number)["state"], "active")
            if kind == "capt":
                self.store.finish_capt(11,number,1,"win")
            else:
                self.store.transition(number,"completed")
            self.assertEqual({row["member"] for row in self.store.finance_lineup(11, number)[1]}, actual)

    def test_bonus_snapshot_exclusion_revisions_and_parallel_confirmation(self):
        for member, static in ((1,"001"),(2,"2"),(3,"3")):
            self.store.update_directory(11, [], profiles=[(member, str(member), static, "", {}, f"{member} | {static}", "")], replace=False)
        self.store.update_settings(11, finance={"exclude_roles": [99], "exclude_users": [2]})
        number = self.event()
        for member in (1,2,3):
            self.store.signup(number, member, str(member), [99] if member == 2 else [])
        self.store.transition(number,"completed")
        self.store.update_directory(11, [], profiles=[(1,"Changed","8","",{},"Changed | 8","")], replace=False)
        preview = self.store.bonus_preview(11,number,101,"33.5")
        self.assertEqual(preview["rest"],68)
        self.assertEqual(preview["text"],"staticId;amount;comment\r\n001;33;БАНК\r\n")
        self.assertEqual(len(self.store.finance_events(11,"банк")[0]),1)
        with self.assertRaisesRegex(ValueError,"этого сервера"):
            self.store.bonus_preview(12,number,101,33,[])
        with self.assertRaisesRegex(ValueError,"получателя"):
            self.store.bonus_preview(11,number,101,33,[1,2])
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
            outcomes = list(executor.map(lambda actor:self.store.bonus_export(11,number,actor,101,"33.5",[2]),range(1,31)))
        self.assertEqual(sum(created for _, created in outcomes),1)
        self.assertEqual(len({data["text"] for data,_ in outcomes}),1)
        self.assertEqual(Store(self.path).bonus_export(11,number,1)[0],preview)
        self.store.bonus_export(11,number,1,100,50,[],correct=True,expected=1)
        with self.assertRaisesRegex(ValueError,"изменился"):
            self.store.bonus_export(11,number,1,100,50,[],correct=True,expected=1)
        self.assertEqual(calc_bonus(10,"50",2)["each"],2)

    def test_recruitment_photo_duplicate_decision_and_period(self):
        answers = {q["id"]: ("20" if q["type"]=="number" else "Player") for q in QUESTIONS}
        self.store.update_settings(11,family_roles=[57],recruitment={"recruiter_roles":[56]})
        self.store.update_directory(11,[(7,"Recruiter","","",0,1),(1,"Player","","",0,1)],
                                    profiles=[(7,"Recruiter","","",{56:["Recruiter",""]},"Recruiter","")])
        self.store.recruitment_draft(11,1,QUESTIONS,answers)
        with self.assertRaisesRegex(ValueError,"фотографию"):
            self.store.recruitment_submit(11,1,b"","")
        with self.assertRaises(ValueError):
            photo_format(b"bad image","fake.png")
        number = self.store.recruitment_submit(11,1,b"fixture","character.png")
        self.store.recruitment_draft(11,2,QUESTIONS,answers | {"static":"020"})
        with self.assertRaisesRegex(ValueError,"Static ID"):
            self.store.recruitment_submit(11,2,b"fixture","character.png")
        self.store.recruitment_draft(12,1,QUESTIONS,answers)
        self.store.recruitment_submit(12,1,b"fixture","character.png")
        with self.assertRaises(ValueError):
            self.store.recruitment_action(11,number,7,"rejected","")
        self.store.recruitment_action(11,number,7,"interview")
        self.store.recruitment_action(11,number,7,"claim")
        with self.assertRaisesRegex(ValueError,"другой"):
            self.store.recruitment_action(11,number,8,"claim")
        self.store.recruitment_action(11,number,7,"accepted")
        restart=Store(self.path)
        self.assertIsNone(restart.recruitment_row(12,number))
        self.assertEqual(restart.recruitment_row(11,number)["status"],"accepted")
        start,end=month_window("Asia/Jerusalem")
        self.assertEqual(restart.recruiter_stats(11,start,end),
                         [dict(member=7,name="Recruiter",accepted=1,rejected=0,interviews=1,retained=1)])
        self.assertEqual(restart.recruiter_stats(11,*month_window("Asia/Jerusalem",-1))[0]["accepted"],0)

    def test_completion_month_uses_server_timezone(self):
        number=self.event()
        start,end=month_window("Asia/Jerusalem")
        self.assertEqual(datetime.fromtimestamp(start).second,0)
        with patch("majestic.store.time.time",return_value=end):
            self.store.transition(number,"completed")
        self.assertEqual([row["id"] for row in self.store.analytics(11,start,end-1)],[])
        self.assertEqual([row["id"] for row in self.store.analytics(11,end,end)],[number])
        with self.store.db() as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(),[])

    def test_current_period_reset_keeps_previous_month(self):
        current = self.event()
        earlier = self.event()
        start, end = month_window("Asia/Jerusalem")
        with patch("majestic.store.time.time", return_value=start-1):
            self.store.transition(earlier,"completed")
        self.store.transition(current,"completed")
        count = self.store.clear_event_history(11,1,statistics_only=True,period=(start,end))
        self.assertEqual(count,1)
        self.assertEqual([row["id"] for row in self.store.analytics(11)],[earlier])
        self.assertIsNotNone(self.store.event(current))
        self.assertIsNotNone(self.store.finance_lineup(11,current))

    def test_schema_13_backup_and_upgrade(self):
        number = self.event()
        self.store.update_settings(11, zone="Asia/Jerusalem", channels={"public":100})
        self.store.signup(number,1,"Player",[])
        self.store.transition(number,"completed")
        with self.store.db() as db:
            db.execute("DROP VIEW rc6_visible_recruitment")
            db.execute("DROP VIEW rc6_visible_events")
            for table in ("rc6_reset_sync","rc6_reset_preparations","rc6_reset_revisions",
                          "rc6_archived_events","rc6_archived_applications"):
                db.execute(f"DROP TABLE {table}")
            for table in ("finance_lineup", "bonus_exports", "service_panels", "recruitment",
                          "recruitment_drafts", "recruitment_departed"):
                db.execute(f"DROP TABLE {table}")
            db.execute("ALTER TABLE events DROP COLUMN completed_at")
            db.execute("PRAGMA user_version=13")
        upgraded = Store(self.path)
        self.assertEqual(upgraded.settings(11)["channels"], {"public":100})
        self.assertEqual(len(upgraded.finance_lineup(11,number)[1]),1)
        backups = list(self.path.parent.glob("*.pre-2.5-*.sqlite3"))
        self.assertEqual(len(backups),1)
        import sqlite3
        with closing(sqlite3.connect(backups[0])) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (13,))
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))

    def test_paginated_finance_recipients_keep_other_pages(self):
        async def scenario():
            sender = AsyncMock()
            interaction = SimpleNamespace(user=SimpleNamespace(id=1),guild_id=11,
                response=SimpleNamespace(is_done=lambda:False,send_message=sender))
            rows = [{"nickname": f"Player {member}", "static_id": str(member), "member": member} for member in range(1,31)]
            state = {"excluded":[2, 26]}
            with patch("majestic.service_discord.check_finance",new=AsyncMock()):
                await recipients_page(None,interaction,11,77,1,"bonus",state,rows,0)
                select,next_page,*_ = sender.call_args.kwargs["view"].children
                self.assertEqual(len(select.options),25)
                self.assertFalse(select.options[1].default)
                select._values = [str(member) for member in range(2,26)]
                await select.callback(interaction)
                self.assertEqual(state["excluded"],[1,26])
                await next_page.callback(interaction)
                select = sender.call_args.kwargs["view"].children[0]
                self.assertEqual(len(select.options),5)
                self.assertFalse(select.options[0].default)
        asyncio.run(scenario())
