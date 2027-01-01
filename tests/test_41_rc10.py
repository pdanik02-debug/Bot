"""RC10 presentation, attendance and financial regressions with isolated SQLite."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import AsyncMock, patch

from majestic.bot import FamilyBot
from majestic.family_hub import hub_embed, hub_view
from majestic.store import Store
from test_audit_scenarios import Interaction


class RC10Tests(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        source=Store(Path(folder.name)/"source.sqlite3")
        source.update_settings(100,zone="UTC",family_roles=[90],channels={"dashboard":102},capt_rate=20000)
        source.update_directory(100,[(n,name,"Family","",False,True) for n,name in
            ((7,"Stafan"),(8,"Diana"),(9,"Zloy"))],profiles=[
                (n,name,str(423298+n),"",{90:["Family",""]},name,"")
                for n,name in ((7,"Stafan"),(8,"Diana"),(9,"Zloy"))])
        self.path=Path(folder.name)/"copy.sqlite3"
        source.backup(self.path)
        self.db=Store(self.path)
        self.now=int(time.time())

    def event(self,kind="regular",*,minutes=5,close_offset=30):
        event=self.db.create(guild=100,channel=103,organizer=7,role=0,title="Тестовый сбор",
            description="Проверка RC3",starts=self.now+120,place="Офис семьи",kind="Тест",mandatory=False,
            emergency=False,members=[],event_type=kind,registration={"capacity":30,"roles":[90],"voice":105,
                "closes":self.now+close_offset if kind=="regular" else self.now+120,
                "extras":{"rc5_event":True,"rc4_finish_minutes":minutes}})
        self.db.message(event,2000+event)
        return event

    def test_regular_timer_recovers_marked_lineup_and_counts_it_once(self):
        event=self.event(minutes=10)
        for member in (7,8,9):
            self.db.signup(event,member,str(member),[90],added_by=7 if member!=7 else None)
        self.assertEqual(self.db.event_scope(event)[2],{7,8,9})
        self.db.leave(event,9,actor=7)
        self.assertEqual(self.db.event_scope(event)[2],{7,8})
        self.db.leave(event,7)
        self.db.signup(event,7,"Stafan",[90])
        # Simulate the old RC9 active-row defect, retaining the manual audit history.
        with self.db.db() as db:
            db.execute("DELETE FROM checkins WHERE event=? AND member=8",(event,))
        restarted=Store(self.path)
        self.assertEqual(restarted.event_scope(event)[2],{7,8})
        self.assertEqual(restarted.auto_close(self.now+29),[])
        with self.assertRaisesRegex(ValueError,"закрыта"):
            restarted.signup(event,9,"Zloy",[90],now=self.now+30)
        self.assertEqual(restarted.auto_close(self.now+650),[event])
        self.assertEqual(restarted.registration(event)["auto_finish_due"],self.now+630)
        self.assertEqual(restarted.auto_finish(self.now+650),[event])
        self.assertEqual(restarted.auto_finish(self.now+651),[])
        self.assertEqual(restarted.auto_close(self.now+651),[])
        self.assertEqual(restarted.event_scope(event)[2],{7,8})
        _,players=restarted.settlement_players(100,event)
        self.assertEqual({p["member"] for p in players},{7,8})
        async def render():
            async with FamilyBot(restarted) as bot:
                payload=await bot.presentation(restarted.event(event))
                embed=payload["embed"]
                self.assertEqual(payload["content"],"Завершён")
                self.assertIsNone(payload["view"])
                self.assertIn("Доступ для",embed.description)
                self.assertIn("Итоговый состав (2/30)",embed.description)
                self.assertIn("Всего участников: 2",embed.description)
                self.assertEqual(embed.description.count("✅"),2)
                self.assertNotIn("Запись считается",embed.description)
        asyncio.run(render())

    def capture(self,outcome="win"):
        number=self.event("capt")
        self.db.signup(number,7,"Stafan",[90])
        self.db.checkin(number,7,now=self.now)
        self.db.finish_capt(100,number,7,outcome)
        if outcome=="loss":
            return number
        rev=self.db.capt_detail(100,number)["revision"]
        self.db.capt_change(100,number,7,"submit",member=7,expected=rev,value=5,damage=0)
        self.db.capt_change(100,number,7,"close_intake",expected=rev+1)
        self.db.capt_change(100,number,7,"approve",expected=rev+2)
        return number

    def test_financial_snapshots_and_capt_cancel_do_not_duplicate_amounts(self):
        from datetime import datetime, timezone
        capt=self.capture()
        self.capture("loss")
        event=self.event()
        self.db.signup(event,7,"Stafan",[90],added_by=8)
        self.db.transition(event,"completed")
        statement=self.db.settlement_export(100,7,event,"a"*32,[7],mode="premium",profit=150000,percent=100)
        self.assertEqual(sum(p["amount"] for p in self.db.personal_finances(100,7)),250000)
        self.assertFalse(any(row["paid"] for row in self.db.personal_finances(100,7)))
        date=datetime.fromtimestamp(self.now,timezone.utc).date().isoformat()
        def export(operation):
            preview=self.db.capt_preview(100,date,[capt])
            return self.db.capt_sheet_action(100,7,"quick_export",day=date,events=[capt],digest=preview["digest"],operation=operation)
        first=export("first")
        self.assertEqual(len(self.db.personal_finances(100,7)),2)
        self.db.capt_sheet_action(100,7,"cancel",sheet=first["id"])
        rows=self.db.personal_finances(100,7)
        self.assertEqual(sum(not row["invalid"] for row in rows),2)
        self.assertEqual(sum(row["invalid"] for row in rows),1)
        second=export("second")
        self.db.capt_sheet_action(100,7,"pay",sheet=second["id"])
        self.db.settlement_action(100,7,statement["id"],"pay")
        params=dict(amount=300000,percent=100,comment="Выплата",members=[7])
        manual=self.db.payout_preview(100,**params)
        payout=self.db.payout_action(100,7,"quick_export",operation="b"*32,digest=manual["digest"],parameters=params)
        self.db.payout_action(100,7,"pay",number=payout["id"])
        rows=self.db.personal_finances(100,7)
        self.assertEqual(sum(row["amount"] for row in rows if row["paid"]),550000)
        self.assertEqual(sum(not row["invalid"] for row in rows),3)
        self.assertEqual(self.db.personal_finances(100,8),[])

    def test_hub_compact_order_and_private_finance_controls(self):
        self.capture()
        self.capture("loss")
        self.event()
        async def run():
            guild=Obj(id=100,get_channel=lambda _:Obj(id=102))
            self.db.service_panel(100,"family_hub",102,500)
            async with FamilyBot(self.db) as bot:
                embed=await hub_embed(bot,guild)
                self.assertEqual([f.name for f in embed.fields],["👥 Состав семьи","⚔️ Капты за неделю",
                                 "🏆 Процент побед","Результаты недели","📅 Ближайшие мероприятия","🔥 Лучшие игроки недели"])
                self.assertEqual(embed.fields[2].value,"**50%**")
                self.assertNotIn("онлайн",str(embed.to_dict()).lower())
                view=hub_view(bot)
                self.assertEqual([b.label for b in view.children],["Моя статистика","Мои выплаты","Мероприятия","Топ игроков","Состав семьи","Мой профиль"])
                def open_action():
                    caller=Interaction(guild,Obj(id=7))
                    caller.channel_id=102
                    return caller
                with (patch("majestic.statistics_rc4.profile",new_callable=AsyncMock) as profile,
                      patch("majestic.statistics_rc4.rating",new_callable=AsyncMock) as ranking):
                    await view.children[0].callback(open_action())
                    await view.children[3].callback(open_action())
                    self.assertEqual(profile.call_args.args[3:5],(7,7))
                    self.assertEqual(ranking.call_args.kwargs["metric"],"kills")
                for index in (2,):
                    interaction=open_action()
                    await view.children[index].callback(interaction)
                    self.assertTrue(interaction.response.send_message.call_args.kwargs["ephemeral"])
                with (patch("majestic.personnel_discord.family_directory",new_callable=AsyncMock) as directory,
                      patch("majestic.personnel_discord.personal_profile",new_callable=AsyncMock) as own):
                    await view.children[4].callback(open_action())
                    await view.children[5].callback(open_action())
                    self.assertEqual(directory.call_args.args[2],(100,7))
                    self.assertEqual(own.call_args.args[2],(100,7))
                caller=Interaction(guild,Obj(id=7))
                caller.channel_id=102
                await view.children[1].callback(caller)
                payload=caller.response.send_message.call_args.kwargs
                self.assertTrue(payload["ephemeral"])
                self.assertEqual(payload["embed"].title,"CRAMER | МОИ ВЫПЛАТЫ")
                self.assertIn("100 000 $",payload["embed"].fields[0].value)
                paid=payload["view"]
                self.assertEqual(len(paid.children),5)
                with self.assertRaisesRegex(ValueError,"собственный"):
                    await paid.children[0].callback(Interaction(guild,Obj(id=8)))
        asyncio.run(run())

    def test_v42_finance_inbox_cannot_change_payment_or_reference_another_member(self):
        event=self.event()
        self.db.signup(event,7,"Stafan",[90],added_by=8)
        self.db.transition(event,"completed")
        statement=self.db.settlement_export(100,7,event,"a"*32,[7],mode="premium",profit=150000,percent=100)
        before=self.db.personal_finances(100,7)
        ref=self.db.personal_finances(100,7,with_references=True)[0]["reference"]
        self.assertEqual(ref,f'event/{statement["id"]}')
        for guild,member,target in ((100,8,ref),(101,7,ref),(100,7,"event/9999")):
            with self.assertRaises(ValueError):
                self.db.request_create(guild,"finance",member,777,"Test",target)
        number=self.db.request_create(100,"finance",7,777,"Test",ref)
        self.db.request_review(100,"finance",21,number,1,"Reviewed")
        self.assertEqual(self.db.personal_finances(100,7),before)
        self.assertFalse(self.db.request_list(100,"discipline",7))
        self.assertEqual(self.db.request_list(100,"finance",7)[0]["source"],ref)
