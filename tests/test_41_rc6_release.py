"""Isolated RC6 acceptance cases for financial previews and full resets."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from majestic.desktop_actions import DesktopActions
from majestic.family_features import QUESTIONS
from majestic.rate_preview import event_lines,summary_lines
from majestic.reset_discord import reconcile_resets
from majestic.server import Server
from majestic.store import Store
from scripts.server_backup import restore_bundle


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path=Path(folder.name)/"isolated.sqlite3"
        self.db=Store(self.path)
        self.db.update_settings(101,zone="UTC",capt_rate=25000,capt_damage_rate=6000,channels={"dashboard":102},family_roles=[90])
        self.db.update_directory(101,[(7,"Тестовый игрок","Семья","",False,True)],
            profiles=[(7,"Тестовый игрок","1234","",{90:["Семья",""]},"","")])
        self.now=int(time.time())

    def event(self, title, kind="regular", guild=101):
        return self.db.create(guild=guild,channel=102,organizer=7,role=0,title=title,description="",
            starts=self.now+600,place="",kind="Тест",mandatory=False,emergency=False,members=[],
            event_type=kind,registration={"extras":{"rc5_event":True}})

    def completed(self,title,kind,guild=101):
        number=self.event(title,kind,guild)
        self.db.transition(number,"completed")
        return number

    def combat(self,title,kills,damage,outcome="win"):
        number=self.event(title,"capt")
        self.db.signup(number,7,"Тестовый игрок",[90])
        self.db.checkin(number,7,now=self.now+600)
        self.db.finish_capt(101,number,7,outcome)
        revision=self.db.capt_detail(101,number)["revision"]
        self.db.capt_change(101,number,7,"submit" if outcome=="win" else "correct",
                            expected=revision,member=7,value=kills,damage=damage)
        self.db.capt_change(101,number,7,"approve",expected=revision+1)
        return number

    def application(self,member):
        answers={q["id"]:str(member+1000) if q["type"]=="number" else "Тест" for q in QUESTIONS}
        self.db.recruitment_draft(101,member,QUESTIONS,answers)
        return self.db.recruitment_submit(101,member,b"photo","player.png")

    def prepare(self,guild=101):
        plan=self.db.statistics_reset_plan(guild,"all")
        receipt=uuid4().hex
        self.db.prepare_full_reset(guild,7,receipt,plan["digest"])
        return plan,receipt

    def reset(self,plan,receipt,guild=101):
        return self.db.apply_statistics_reset(guild,7,"all",plan["digest"],receipt,confirmation="СБРОС")

    def test_t01_to_t05_shared_finance_preview(self):
        kills=self.combat("Киллы",3,1000)
        damage=self.combat("Урон",0,1000)
        loss=self.combat("Поражение",2,2500,"loss")
        unknown=self.event("Нет результата","capt")
        with self.db.db() as db:
            self.db._transition(db,unknown,"completed",automatic=True)
        preview=self.db.capt_rate_preview(101,20000,False,5000)
        self.assertEqual((preview["before"],preview["after"],preview["delta"]),(87000,70000,-17000))
        items={row["event"]:row for row in preview["events"]}
        self.assertEqual((items[kills]["before"],items[kills]["after"]),(75000,60000))
        self.assertEqual((items[damage]["before"],items[damage]["after"]),(12000,10000))
        self.assertEqual({row["event"] for row in preview["exclusions"]},{loss,unknown})
        self.assertIn("87 000 → 70 000",summary_lines(preview)[2])
        self.assertIn("75 000 → 60 000",list(event_lines(preview))[0][1][2])
        result=self.db.capt_rate_apply(101,7,20000,digest=preview["digest"],reason="Тест",damage_rate=5000)
        self.assertEqual(result["after"],70000)
        self.assertEqual(self.db.capt_detail(101,kills)["players"][0]["kills"],3)
        with self.assertRaisesRegex(ValueError,"свежий предпросмотр"):
            self.db.capt_rate_apply(101,7,20000,digest=preview["digest"],reason="Двойной клик",damage_rate=5000)

    def test_t03_damage_boundaries(self):
        events=[self.combat(str(damage),0,damage) for damage in (499,500,999)]
        rows={row["event"]:row for row in self.db.capt_rate_preview(101,20000,False,5000)["events"]}
        self.assertEqual([(rows[i]["before"],rows[i]["after"]) for i in events],[(0,0),(6000,5000),(6000,5000)])

    def test_t09_hub_reuses_card_and_moves_without_duplicate_controls(self):
        from majestic.family_hub import refresh_hub
        from majestic.control import card

        async def exercise():
            previous=Obj(id=210,author=Obj(id=5),components=[1],edit=AsyncMock())
            current=Obj(id=211,author=Obj(id=5),components=[1],edit=AsyncMock())
            guild=Obj(id=101)
            async def history_empty(limit):
                for candidate in ():
                    yield candidate
            old=Obj(id=102,guild=guild,send=AsyncMock(return_value=previous),history=history_empty,
                    get_partial_message=lambda _:previous,fetch_message=AsyncMock(return_value=previous))
            new=Obj(id=103,guild=guild,send=AsyncMock(return_value=current),history=history_empty,
                    get_partial_message=lambda _:current)
            guild.get_channel_or_thread=lambda key:{102:old,103:new}.get(key)
            bot=Obj(user=Obj(id=5),hub_signatures={},event_lock=lambda key:asyncio.Lock(),
                    call=AsyncMock(side_effect=lambda method,*a:getattr(self.db,method)(*a)))
            with patch("majestic.channels.configured_text_channel",new=AsyncMock(side_effect=lambda _,__,key,___:
                       {102:old,103:new}[key])), patch("majestic.family_hub.hub_embed",new=AsyncMock(return_value=card("Hub","Тест"))):
                await refresh_hub(bot,guild,force=True)
                await refresh_hub(bot,guild,force=True)
                old.send.assert_awaited_once()
                self.assertEqual(self.db.service_panel(101,"family_hub")["message"],210)
                self.db.update_settings(101,channels={"dashboard":103,"control":104,"history":105})
                await refresh_hub(bot,guild,force=True)
                await refresh_hub(bot,guild,force=True)
                new.send.assert_awaited_once()
                self.assertIsNone(previous.edit.call_args.kwargs["view"])
            reopened=Store(self.path)
            self.assertEqual(reopened.settings(101)["channels"]["control"],104)
            self.assertEqual(reopened.service_panel(101,"family_hub")["message"],211)

        asyncio.run(exercise())

    def test_t10_to_t16_terminal_only_multi_guild_and_finance(self):
        accepted=[self.application(n) for n in range(10,12)]
        self.db.accept_recruitment_by_membership(101,[10,11])
        for n in range(12,16):
            self.db.recruitment_action(101,self.application(n),7,"rejected","Тест")
        waiting=self.application(16)
        interview=self.application(17)
        self.db.recruitment_action(101,interview,7,"interview")
        interview_before=self.db.recruitment_row(101,interview)
        archived_event=self.completed("Завершён","regular")
        pending_debt=self.event("Есть обязательство")
        self.db.signup(pending_debt,7,"Игрок",[90])
        self.db.checkin(pending_debt,7,now=self.now)
        self.db.transition(pending_debt,"completed")
        cancelled=self.event("Отмена","capt")
        self.db.transition(cancelled,"cancelled")
        self.db.trash_operation(101,[cancelled],7,"trash")
        active=[self.event("Активный"),self.event("Активный капт","capt")]
        other_guild=self.completed("Другой сервер","regular",guild=201)
        expected=self.db.settings(101)
        plan,receipt=self.prepare()
        self.assertEqual(plan["removed"],dict(events=3,applications=6,periods=0))
        self.assertEqual(plan["preserved"]["applications"],2)
        self.reset(plan,receipt)
        self.db=Store(self.path)
        self.assertEqual({row["id"] for row in self.db.events(101)},set(active))
        self.assertEqual({row["id"] for row in self.db.event_cards(101,history=True)},set(active))
        self.assertEqual(self.db.event_cards(101,trash=True),[])
        with self.assertRaisesRegex(ValueError,"недоступно"):
            self.db.trash_operation(101,[cancelled],7,"restore")
        self.assertEqual(self.db.settlement_events(101),[])
        self.assertIn(pending_debt,{row["id"] for row in self.db.settlement_events(101,archived=True)})
        with self.assertRaisesRegex(ValueError,"актуальный раздел"):
            self.db.settlement_players(101,pending_debt)
        self.assertEqual(self.db.settlement_players(101,pending_debt,archived=True)[0],"Есть обязательство")
        self.assertEqual(self.db.recruitment_row(101,interview),interview_before)
        stats=self.db.recruitment_report(101,0,self.now+120)["overall"]
        self.assertEqual((stats["accepted"],stats["rejected"],stats["interviews"],stats["finished"]),(0,0,0,0))
        self.db.recruitment_lifecycle(101,interview,7,"finish_interview")
        self.assertEqual(self.db.recruitment_report(101,0,self.now+120)["overall"]["finished"],1)
        self.assertEqual(self.db.directory(101)[0]["present"],0)
        self.assertFalse(self.db.player_rankings(101))
        self.assertEqual({row["id"] for row in self.db.recruitment_rows(101)},{waiting,interview})
        self.assertIsNone(self.db.recruitment_row(101,accepted[0]))
        self.assertIsNone(self.db.recruitment_status(101,10))
        self.assertNotEqual(self.application(10),accepted[0])
        self.assertIsNotNone(self.db.event(other_guild))
        self.assertIsNone(self.db.event(archived_event))
        server=Server(self.db,"isolated")
        for method in ("lineup","registration","event_scope","event_detail"):
            with self.assertRaisesRegex(ValueError,"недоступно"):
                server.read_value(method,[archived_event],{})
        self.assertEqual(self.db.settings(101),expected)
        self.assertEqual(self.db.reset_revision(101),2)
        self.assertEqual(self.db.reset_revision(201),0)

    def test_t18_t19_stale_corrupt_atomic_and_idempotent(self):
        terminal=self.completed("Старая запись","regular")
        plan,receipt=self.prepare()
        with self.assertRaisesRegex(ValueError,"резервную копию"):
            self.reset(plan,receipt,201)
        self.completed("Новое завершение","regular")
        with self.assertRaisesRegex(ValueError,"изменился"):
            self.reset(plan,receipt)
        plan,receipt=self.prepare()
        with patch.object(self.db,"_log",side_effect=RuntimeError("rollback fixture")):
            with self.assertRaises(RuntimeError):
                self.reset(plan,receipt)
        self.assertIsNotNone(self.db.event(terminal))
        self.assertFalse(self.db.reset_sync_jobs())
        with ThreadPoolExecutor(max_workers=2) as pool:
            first,second=pool.map(lambda _:self.reset(plan,receipt),range(2))
        self.assertEqual(first,second)
        self.assertEqual(self.db.reset_revision(101),1)
        restore_bundle(Path(first["backup"]),self.path.parent/"restored")
        self.assertIsNotNone(Store(self.path.parent/"restored"/"database.sqlite3").event(terminal))

    def test_t18_owner_context_and_copied_archive_required(self):
        plan,receipt=self.prepare()
        with self.db.db() as db:
            backup=db.execute("SELECT backup FROM rc6_reset_preparations WHERE receipt=?",(receipt,)).fetchone()[0]
        Path(backup).write_bytes(b"invalid")
        with self.assertRaisesRegex(ValueError,"Контрольная сумма"):
            self.reset(plan,receipt)
        worker=DesktopActions()
        worker.bot=Obj(is_ready=lambda:True)
        worker.resolve_guild=lambda number:Obj(id=number)
        worker.operator=AsyncMock(side_effect=ValueError("доступны только владельцу"))
        with self.assertRaisesRegex(ValueError,"владельцу"):
            asyncio.run(worker.statistics_reset(101,"all"))
        worker.test_profile=Obj(guild_id=101)
        with self.assertRaisesRegex(ValueError,"профиль TEST"):
            asyncio.run(worker.statistics_reset(201,"all"))

    def test_t20_discord_offline_queue_then_reconnect(self):
        terminal=self.completed("Карточка","regular")
        self.db.message(terminal,200)
        plan,receipt=self.prepare()
        self.reset(plan,receipt)
        message=Obj(author=Obj(id=5),components=[1],edit=AsyncMock())
        channel=Obj(id=102,guild=Obj(id=101),fetch_message=AsyncMock(return_value=message))
        guild=Obj(id=101,unavailable=True,get_channel_or_thread=lambda _:channel)
        bot=Obj(get_guild=lambda _:guild,user=Obj(id=5),call=AsyncMock(side_effect=lambda method,*a:getattr(self.db,method)(*a)))
        with patch("majestic.statistics_rc4.refresh_statistics",new_callable=AsyncMock) as stats, \
             patch("majestic.family_hub.refresh_hub",new_callable=AsyncMock) as hub:
            asyncio.run(reconcile_resets(bot))
            self.assertEqual(len(self.db.reset_sync_jobs()),2)
            self.db=Store(self.path)
            guild.unavailable=False
            asyncio.run(reconcile_resets(bot))
            self.assertFalse(self.db.reset_sync_jobs())
            stats.assert_awaited_once()
            hub.assert_awaited_once()
            message.edit.assert_awaited_once()
            self.assertIsNone(message.edit.call_args.kwargs["view"])
        self.assertIsNone(self.db.event(terminal))
