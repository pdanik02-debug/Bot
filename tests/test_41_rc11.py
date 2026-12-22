"""RC11 acceptance regressions with isolated SQLite and Discord doubles."""
import asyncio
from io import BytesIO

from PIL import Image
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import AsyncMock, patch

from majestic.bot import FamilyBot
from majestic.personnel import DISCIPLINE, THRESHOLDS, normalize_config
from majestic.personnel_discord import family_pages, synchronize_promotion, validate_role_assignment
from majestic.publication_discord import deliver_publication, managed_attachment, message_payload
from majestic.store import Store


def sample_proof():
    image = BytesIO()
    Image.new("RGB", (12, 8), "red").save(image, format="PNG")
    return image.getvalue()


def promotion_settings():
    return dict(enabled=True, family=30, ranks={str(n): 100+n for n in range(1,10)},
                caller=120, recruiter=121, review=40, audit=41, reviewers=[109],
                recommend=[105], approve=[109], leaders=[109], duties=[109], baseline=[109])


def discipline_settings():
    return dict(enabled=True, appeals=True, panel=50, review=51, audit=41,
                issue=[109], remove=[109], verify=[109], appeal=[109])


def publication_settings():
    return dict(enabled=True, panel=60, audit=61, destinations=[63], publish=[109],
                edit=[109], delete=[109], mentions=[30])


class DataTests(unittest.TestCase):
    guild, member, officer = 10, 15, 99

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/"copy.sqlite3"
        self.store = Store(self.path)
        self.now = int(time.time())
        self.store.save_people_config(self.guild,self.officer,"promotion",promotion_settings(),0)
        self.store.save_people_config(self.guild,self.officer,"discipline",discipline_settings(),0)
        self.store.save_people_config(self.guild,self.officer,"publication",publication_settings(),0)

    def case(self, template=1, overrides=None, *, stamp=None):
        store=self.store
        return store.sanction_issue(self.guild,self.officer,self.member,template,"Причина",
            overrides or {},store.people_config(self.guild,"discipline")["revision"],now=stamp or self.now)

    def event(self, member, *, index=0, kind="regular", marked=True, reserved=False):
        store=self.store
        event=store.create(guild=self.guild, channel=200, organizer=self.officer, role=0,
            title="Мероприятие", description="", starts=self.now+500+index, place="", kind="Тест",
            mandatory=False, emergency=False, members=[], event_type=kind)
        with store.db() as db:
            db.execute("UPDATE events SET state='completed',completed_at=? WHERE id=?",(self.now+30+index,event))
            if not reserved:
                db.execute("INSERT INTO completed_lineup VALUES(?,?)",(event,member))
            db.execute("INSERT INTO checkins VALUES(?,?,?,?)",
                       (event,member,"attendance" if marked else "ready",self.now+20))
        return event

    def test_t17_t19_members_are_unique_searchable_and_grouped(self):
        config=promotion_settings()
        for size in (0,30,31,157):
            with self.subTest(size=size):
                rows=[dict(member=i,name=f"Игрок {i:04d} "+ "Ю"*105,static_id=str(i),
                           roles={30,104,105,120,121} if i%2 else {30}) for i in range(size)]
                total,count,page,pages,entries=family_pages(rows+rows,"",config,100)
                self.assertEqual((total,count,page),(size,size,pages-1))
                self.assertEqual(sum(len(family_pages(rows,"",config,n)[4]) for n in range(pages)),size)
                self.assertTrue(all(row["level"] in (0,5) for row in entries))
                if size:
                    self.assertIn(size-1,[row["member"] for row in family_pages(rows,f"{size-1:04d}",config)[4]])
                    self.assertEqual(family_pages(rows,str(size-1),config)[0],size)

    def test_t24_t25_t26_thresholds_resets_reserve_duplicates_and_unknown_date(self):
        for target, threshold in THRESHOLDS.items():
            rank=int(target)-1
            member=self.member+rank
            role=100+rank
            self.assertIn("не установлено",self.store.people_progress(self.guild,member,{30,role})["reason"])
            self.store.people_baseline(self.guild,member,rank,role,self.now-100,self.officer)
            events=[self.event(member,index=index,kind="capt" if index%2==0 else "regular")
                    for index in range(threshold-1)]
            self.event(member,index=50,kind="capt",marked=False)
            self.event(member,index=51,kind="capt",reserved=True)
            self.assertIn("Не хватает",self.store.people_progress(self.guild,member,{30,role})["reason"])
            events.append(self.event(member,index=52))
            with self.store.db() as db:
                db.execute("INSERT INTO statistics_reset VALUES(?)",(events[0],))
            progress=Store(self.path).people_progress(self.guild,member,{30,role})
            self.assertEqual(progress["count"],threshold)
            self.assertFalse(progress["reason"])
            with self.store.db() as db:
                db.execute("INSERT INTO hidden_events VALUES(?)",(events[0],))
            self.assertEqual(self.store.people_progress(self.guild,member,{30,role})["count"],threshold-1)

    def test_t27_t30_t33_promotion_lifecycle_duties_revisions_and_guild(self):
        store=self.store
        roles={30,105}
        self.assertIn("недоступна",store.people_progress(10,15,{30,106})["reason"])
        self.assertIn("недоступна",store.people_progress(10,15,{30,109})["reason"])
        number=store.promotion_submit(10,15,roles,"both","Могу работать в обоих направлениях")
        with self.assertRaisesRegex(ValueError,"активная"):
            store.promotion_submit(10,15,roles,"caller","Коллер")
        with self.assertRaises(ValueError):
            store.promotion(11,number)
        with self.assertRaises(ValueError):
            store.promotion_decide(10,number,15,"reject","Отказ")
        with self.assertRaisesRegex(ValueError,"Причина"):
            store.promotion_decide(10,number,99,"reject")
        store.promotion_decide(10,number,15,"cancel")
        number=store.promotion_submit(10,15,roles,"recruiter","Рекрут")
        store.promotion_decide(10,number,99,"reject","Требуется опыт")
        self.assertEqual(store.promotion_current(10,15)["state"],"rejected")
        number=store.promotion_submit(10,15,roles,"recruiter","Готов")
        with self.assertRaisesRegex(ValueError,"ранг изменился"):
            store.promotion_decide(10,number,99,"accept","Проверено",plan={},roles={30,104})
        with self.assertRaisesRegex(ValueError,"изменились"):
            store.promotion_decide(10,number,99,"accept","Проверено",plan={"revision":0},roles=roles)

    def test_t29_t44_recommendation_and_new_active_blocker(self):
        store=self.store
        store.people_baseline(10,15,3,103,self.now-100,99)
        for index in range(20):
            self.event(15,index=index)
        number=store.promotion_submit(10,15,{30,103},"","Обоснование")
        plan={"revision":1}
        with self.assertRaisesRegex(ValueError,"рекомендация"):
            store.promotion_decide(10,number,99,"accept","Сверено",plan=plan,roles={30,103})
        store.promotion_decide(10,number,99,"recommend")
        case=self.case()
        with self.assertRaisesRegex(ValueError,"взыскание"):
            store.promotion_decide(10,number,99,"accept","Сверено",plan=plan,roles={30,103})
        store.sanction_remove(10,case,99,"Основания устранены")
        self.assertEqual(store.promotion(10,number)["state"],"pending")

    def test_t34_t38_sanction_snapshots_overlap_expiry_and_partial_progress(self):
        store=self.store
        warning=self.case(0,{"days":0})
        assert store.sanction(10,warning)["ends"] is None
        case=self.case()
        second=self.case(2,{"days":1})
        config=discipline_settings()|{"templates":[row|{"amount":200} for row in DISCIPLINE]}
        store.save_people_config(10,99,"discipline",config,1)
        self.assertEqual(store.sanction(10,case)["terms"]["amount"],150)
        first=store.sanction_claim(10,case,15,"transfer",60,"Первая передача",evidence=sample_proof())
        self.assertEqual(store.sanction(10,case)["confirmed"],0)
        store.sanction_review(10,first,99,True,"")
        self.assertEqual(store.sanction(10,case)["confirmed"],60)
        self.assertEqual(store.sanction(10,case)["state"],"active")
        store=Store(self.path)
        second_transfer=store.sanction_claim(10,case,15,"transfer",90,"Вторая передача",evidence=sample_proof())
        store.sanction_review(10,second_transfer,99,True,"")
        self.assertEqual((store.sanction(10,case)["confirmed"],store.sanction(10,case)["state"]),(150,"fulfilled"))
        self.assertEqual(store.people_progress(10,15,{30,105})["blocks"],1)
        store.sanctions_expire(10, self.now+90000)
        self.assertEqual(store.sanction(10,second)["state"],"expired")
        self.assertEqual(store.people_progress(10,15,{30,105},self.now+90000)["blocks"],0)
        self.assertEqual(store.sanction(10,warning)["state"],"active")

    def test_t37_t43_invalid_and_concurrent_transfers_appeals_permissions(self):
        store=self.store
        case=self.case()
        for amount in (0,-1,0.5,151):
            with self.assertRaises(ValueError):
                store.sanction_claim(10,case,15,"transfer",amount,"",evidence=sample_proof())
        for guild, member in ((10,16),(11,15)):
            with self.assertRaises(ValueError):
                store.sanction_claim(guild,case,member,"transfer",1,"",evidence=sample_proof())
        gate=threading.Barrier(2)

        def send():
            gate.wait(timeout=5)
            try:
                return store.sanction_claim(10,case,15,"transfer",100,"",evidence=sample_proof())
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:send(),range(2)))
        self.assertEqual(sum(value is not None for value in results),1)
        number=next(value for value in results if value is not None)
        for actor,approve,reason in ((15,True,""),(99,False,""),(99,True,"")):
            with self.assertRaises(ValueError):
                store.sanction_review(10,number,actor,approve,reason,amount=1 if actor==99 and approve else None)
        store.sanction_review(10,number,99,True,"Фактически передано меньше",amount=35)
        with self.assertRaises(ValueError):
            store.sanction_review(10,number,99,True,"")
        appeal=store.sanction_claim(10,case,15,"appeal",0,"Прошу пересмотреть")
        with self.assertRaises(ValueError):
            store.sanction_claim(10,case,15,"appeal",0,"Повтор")
        store.sanction_review(10,appeal,99,True,"Рассмотрено")
        self.assertEqual(store.sanction(10,case)["state"],"active")
        store.save_people_config(10,99,"discipline",discipline_settings()|{"appeals":False},1)
        with self.assertRaises(ValueError):
            store.sanction_claim(10,case,15,"appeal",0,"Апелляция выключена")
        pending=store.sanction_claim(10,case,15,"transfer",50,"",evidence=sample_proof())
        for actor,reason in ((15,"Своё"),(99,"")):
            with self.assertRaises(ValueError):
                store.sanction_remove(10,case,actor,reason)
        store.sanction_remove(10,case,99,"Принято решение")
        self.assertEqual(store.sanction(10,case)["confirmed"],35)
        self.assertIn(pending,[row["id"] for row in store.sanction_claims(10,sanction=case) if row["state"]=="closed"])

    def test_transfer_requires_real_screenshot_and_keeps_it_private(self):
        case = self.store.sanction_issue(10, 99, 15, 1, "Причина", {}, 1)
        for evidence in (None, b"not an image"):
            with self.assertRaises(ValueError):
                self.store.sanction_claim(10, case, 15, "transfer", 20, "", evidence=evidence)
        self.assertEqual(self.store.sanction_claims(10, sanction=case), [])
        claim = self.store.sanction_claim(10, case, 15, "transfer", 20, "", evidence=sample_proof())
        reopened = Store(self.path)
        self.assertIsNone(reopened.sanction_evidence(11, claim))
        self.assertEqual(reopened.sanction_evidence(10, claim), sample_proof())
        self.assertEqual(reopened.sanction(10, case)["confirmed"], 0)
        reopened.sanction_review(10, claim, 99, True, "")
        self.assertEqual(reopened.sanction(10, case)["confirmed"], 20)

    def test_discipline_notice_is_claimed_once_across_restarts(self):
        first = self.store.sanction_issue(10, 99, 15, 1, "Причина", {}, 1, operation="issue-1")
        restarted = Store(self.path)
        self.assertEqual(restarted.sanction_issue(10, 99, 15, 1, "Причина", {}, 1, operation="issue-1"), first)
        self.assertFalse(restarted.discipline_dm_claim(11, first))
        self.assertEqual(restarted.discipline_dm_pending(10), [first])
        self.assertTrue(restarted.discipline_dm_claim(10, first))
        self.assertFalse(Store(self.path).discipline_dm_claim(10, first))
        self.assertEqual(restarted.discipline_dm_status(10, first)["state"], "uncertain")
        restarted.discipline_dm_record(10, first, "forbidden")
        self.assertEqual(Store(self.path).discipline_dm_status(10, first)["state"], "forbidden")
        self.assertEqual(restarted.sanction(10, first)["state"], "active")

    def test_t51_t53_settings_concurrency_audit_and_disable(self):
        store=self.store
        settings=store.people_config(10,"promotion")
        self.assertFalse(store.people_config(11,"promotion")["enabled"])
        self.assertEqual(normalize_config("promotion",settings,10)["ranks"],settings["ranks"])
        for changes in ({"family":101},{"review":0},{"leaders":[10]}):
            with self.assertRaises(ValueError):
                store.save_people_config(10,99,"promotion",promotion_settings()|changes,1)
        with self.assertRaisesRegex(ValueError,"изменились"):
            store.save_people_config(10,99,"promotion",settings,0)
        baseline=store.combined_log_routes(10)
        extra=({"personnel_log":71,"publication_log":72},baseline["revisions"])
        store.save_discord_routes(10,99,baseline["legacy"],{"membership_log":73,"recruitment_log":74},extra=extra)
        with self.assertRaises(ValueError):
            store.save_discord_routes(10,99,baseline["legacy"],{"membership_log":75,"recruitment_log":76},extra=extra)
        current=Store(self.path).combined_log_routes(10)
        self.assertEqual(current["personnel_log"],71)
        self.assertEqual(current["legacy"]["membership_log"],73)
        self.assertEqual(store.people_config(10,"discipline")["audit"],71)
        self.assertEqual(store.people_config(10,"promotion")["approve"],[109])
        self.assertFalse(store.people_audit_pending(10))
        rows = Store(self.path).people_audit(10)
        self.assertEqual({row["area"] for row in rows}, {"administration"})
        self.assertEqual(sum(row["action"] == "Канал журнала изменён" for row in rows), 3)
        self.assertTrue(all("редакция" in row["detail"] for row in rows))
        self.assertFalse(store.people_audit_pending(11))

    def test_legacy_administration_history_is_preserved_but_not_queued(self):
        with self.store.db() as db:
            db.executemany(
                """INSERT INTO rc11_audit(guild,area,actor,member,action,detail,stamp,channel)
                   VALUES(10, ?, 99, NULL, ?, ?, ?, 71)""",
                [
                    ("promotion", "Настройки изменены", "3", self.now),
                    ("discipline", "Настройки изменены", "1", self.now),
                    ("promotion", "Подана заявка на повышение", "2", self.now),
                ],
            )
        reopened = Store(self.path)
        history = reopened.people_audit(10)
        pending = reopened.people_audit_pending(10)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["action"], "Подана заявка на повышение")
        self.assertEqual(reopened.people_audit_pending(11), [])
        reopened.people_audit_delivered(10, pending[0]["id"], 701)
        reopened.people_audit_delivered(10, pending[0]["id"], 702)

        reopened = Store(self.path)
        self.assertEqual(reopened.people_audit_pending(10), [])
        updated = reopened.people_audit(10)
        self.assertEqual(updated[0]["delivery"], 701)
        self.assertEqual(updated[1:], history[1:])

    def test_t12_t16_persistent_card_queue_and_reminder_deduplication(self):
        store=self.store
        number=store.create(guild=10,channel=202,organizer=99,role=0,title="Сбор",description="",
            starts=self.now+90,place="",kind="Тест",mandatory=False,emergency=False,members=[],
            registration={"capacity":30,"closes":self.now+60,"extras":{"rc4_finish_minutes":5}})
        store.message(number,444)
        with self.assertRaises(ValueError):
            store.registration_state(number,99,"tag")
        store.auto_close(self.now+700)
        checkpoint=store.queued_regular_cards()[number]
        Store(self.path).auto_finish(self.now+700)
        store.regular_card_delivered(number,checkpoint)
        revision=store.queued_regular_cards()[number]
        self.assertGreater(revision,checkpoint)
        store.regular_card_delivered(number,revision)
        self.assertNotIn(number,store.queued_regular_cards())
        self.assertTrue(store.claim_event_reminder(number,15,self.now))
        self.assertFalse(Store(self.path).claim_event_reminder(number,15,self.now+1))
        self.assertTrue(store.claim_event_reminder(number,15,self.now+310))

    def test_t45_t50_t61_publication_private_state_and_idempotent_history(self):
        store=self.store
        payload=dict(kind="text",text="Тест @everyone <@15> <@&30>",mentions=[30])
        content=message_payload(payload,ping=True)
        self.assertTrue(content["content"].startswith("<@&30>\n"))
        self.assertNotIn("@everyone",content["content"])
        self.assertNotIn("<@15>",content["content"])
        self.assertEqual(content["content"].count("<@&30>"),1)
        self.assertEqual(content["allowed_mentions"].to_dict(),{"roles":[30],"parse":[]})
        self.assertEqual(message_payload(payload)["allowed_mentions"].to_dict(),{"parse":[]})
        row=store.publication_draft(10,99,63,payload)
        number=row["id"]
        self.assertFalse(store.publication_history(10,15))
        self.assertEqual(store.publication_history(10,99,"Тест")[0]["id"],number)
        with self.assertRaises(ValueError):
            store.publication_begin(10,number,15,0)
        sending=store.publication_begin(10,number,99,0)
        with self.assertRaises(ValueError):
            Store(self.path).publication_begin(10,number,99,0)
        receipt=store.publication_delivered(10,number,412)
        self.assertEqual(receipt["state"],"published")
        self.assertEqual(store.publication_begin(10,number,99,0)["nonce"],sending["nonce"])
        self.assertEqual(store.publication_delivered(10,number,444)["message"],412)
        with self.assertRaises(ValueError):
            store.publication_mutation(11,number,99,0,payload)
        intent=store.publication_mutation(10,number,99,0,payload|{"text":"Правка"})
        with self.assertRaises(ValueError):
            store.publication_mutation(10,number,99,0,payload)
        self.assertEqual(store.publication_mutated(10,number,intent["revision"])["content"]["text"],"Правка")
        store.publication_mutation(10,number,99,1)
        self.assertEqual(store.publication_mutated(10,number,2)["state"],"deleted")
        self.assertEqual(len(store.publication_changes(10,number)),2)


class Role:
    def __init__(self,identifier, manage=True, *, managed=False, admin=False):
        self.id, self.managed = identifier, managed
        self.permissions=Obj(administrator=admin, manage_roles=manage)
    def is_default(self):
        return False
    def __ge__(self,other):
        return self.id>=other.id


class DiscordMocks(unittest.IsolatedAsyncioTestCase):
    async def test_t31_t32_role_write_resume_preserves_unrelated_roles(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path=Path(temp.name)/"copy.sqlite3"
        store=Store(path)
        store.save_people_config(10,99,"promotion",promotion_settings(),0)
        old,new,caller,family,other=map(Role,(105,106,120,30,330))
        actor=Obj(id=99,roles=[Role(109),Role(800)],top_role=Role(800))
        target=Obj(id=15,roles=[old,family,other],guild_permissions=Obj(administrator=False))

        async def add(role,**_):
            target.roles.append(role)

        async def remove(role,**_):
            target.roles.remove(role)

        target.add_roles=AsyncMock(side_effect=add)
        target.remove_roles=AsyncMock(side_effect=OSError())
        guild=Obj(id=10,owner_id=99,me=Obj(top_role=Role(900),guild_permissions=Obj(manage_roles=True)),
                  fetch_roles=AsyncMock(return_value=[old,new,caller,family,other]),
                  fetch_member=AsyncMock(return_value=target))
        plan=dict(remove=[105],add=[106,120],before=[30,105,330],protected=list(range(101,110))+[120,121],
                  family=30,target=106,revision=1)
        number=store.promotion_submit(10,15,{30,105},"caller","Обоснование")
        store.promotion_decide(10,number,99,"accept","Фото не требуется",plan=plan,roles={30,105})
        with patch("majestic.personnel_discord.authorized",new=AsyncMock(return_value=(actor,
                   store.people_config(10,"promotion")))):
            bot=FamilyBot(store)
            with self.assertRaises(OSError):
                await synchronize_promotion(bot,guild,number)
            self.assertEqual(store.promotion(10,number)["state"],"sync")
            self.assertEqual(target.add_roles.await_count,2)
            target.remove_roles=AsyncMock(side_effect=remove)
            restarted=FamilyBot(Store(path))
            await synchronize_promotion(restarted,guild,number)
            await synchronize_promotion(restarted,guild,number)
        self.assertEqual(store.promotion(10,number)["state"],"accepted")
        self.assertEqual({role.id for role in target.roles},{30,106,120,330})
        self.assertEqual(target.add_roles.await_count,2)
        self.assertEqual(target.remove_roles.await_count,1)
        self.assertTrue(store.people_progress(10,15,{30,106})["since"])
        with self.assertRaises(ValueError):
            validate_role_assignment(Role(104,managed=True),guild,actor)

    async def test_t46_t48_attachment_and_uncertain_send_reconcile(self):
        body=b"\x89PNG\r\n\x1a\nsynthetic"
        good=Obj(content_type="image/png",url="https://cdn.discordapp.com/attachments/1/2/demo.png",
                 size=len(body),read=AsyncMock(return_value=body))
        self.assertEqual(await managed_attachment(good),("image.png",body))
        good.url="https://example.com/attachments/1/2/demo.png"
        with self.assertRaises(ValueError):
            await managed_attachment(good)
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store=Store(Path(temp.name)/"test.sqlite")
        store.save_people_config(10,99,"publication",publication_settings(),0)
        draft=store.publication_draft(10,99,63,dict(kind="embed",title="Заголовок",text="Текст"))
        row=store.publication_begin(10,draft["id"],99,draft["revision"])
        message=Obj(id=400,nonce=row["nonce"],author=Obj(id=700))

        async def history(**_):
            yield message

        channel=Obj(send=AsyncMock(side_effect=OSError()),history=history)
        bot=Obj(user=Obj(id=700),call=AsyncMock(side_effect=lambda method,*args,**kwargs:getattr(store,method)(*args,**kwargs)))
        config=store.people_config(10,"publication")
        with (patch("majestic.publication_discord.authorized",new=AsyncMock(return_value=(Obj(id=99),config))),
              patch("majestic.publication_discord.checked_channel",new=AsyncMock(return_value=channel)),
              patch("majestic.publication_discord.publication_channel",new=AsyncMock(return_value=channel))):
            self.assertEqual((await deliver_publication(bot,Obj(id=10),row))["state"],"sending")
            self.assertEqual((await deliver_publication(bot,Obj(id=10),row,retry=True))["message"],400)
        self.assertEqual(channel.send.await_count,1)

class GatewayChecks(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp=TemporaryDirectory()
        self.addAsyncCleanup(asyncio.to_thread,temp.cleanup)
        self.store=Store(Path(temp.name)/"guild.sqlite")
        self.store.save_people_config(10,99,"publication",publication_settings(),0)
        self.store.update_settings(10,family_roles=[30],zone="UTC")
        self.store.update_directory(10,[(15,"Nova","Семья","",False,True)],
            profiles=[(15,"Nova","123456","",{30:["Семья",""]},"Nova | 123456","")])
        self.bot=FamilyBot(self.store)

    async def test_t02_t03_week_boundaries_unreported_results_and_inactive_events(self):
        from datetime import datetime,timezone
        from unittest.mock import patch
        from majestic.family_hub import hub_embed
        from majestic.statistics_rc4 import week_bounds
        sunday=datetime(2026,12,20,23,59,tzinfo=timezone.utc)
        monday=datetime(2026,12,21,0,1,tzinfo=timezone.utc)
        self.assertLess(week_bounds(sunday)[0],week_bounds(monday)[0])
        current=int(time.time())
        for state in ("active","completed","cancelled","hidden"):
            event=self.store.create(guild=10,channel=80,organizer=15,role=0,title=state,description="",
                starts=current+1000,place="",kind="Тест",mandatory=False,emergency=False,members=[])
            self.store.message(event,event+300)
            if state in ("completed","cancelled"):
                self.store.transition(event,state)
            elif state=="hidden":
                with self.store.db() as db:
                    db.execute("INSERT INTO hidden_events VALUES(?)",(event,))
        self.assertEqual([row["title"] for row in self.store.hub_events(10,current)],["active"])
        real=self.bot.call

        async def call(method,*values,**kwargs):
            if method=="capt_statistics":
                return {"win":9,"loss":3,"unknown":2}
            return await real(method,*values,**kwargs)

        empty=await hub_embed(self.bot,Obj(id=10))
        self.assertEqual(empty.fields[2].value,"**—**")
        with patch.object(self.bot,"call",new=call):
            filled=await hub_embed(self.bot,Obj(id=10))
        self.assertEqual(filled.fields[1].value,"**14**")
        self.assertEqual(filled.fields[2].value,"**75%**")
        self.assertNotIn("cancelled",str(filled.fields[4].value))

    async def test_t07_finance_pages_empty_and_private(self):
        from majestic.personal_finance import show_payments
        now=int(time.time())
        records=[dict(title=f"Запись {n}",stamp=now,amount=10,paid=True,detail="",invalid=False) for n in range(11)]
        ready=AsyncMock()
        target=Obj(guild_id=10,user=Obj(id=15))
        real=self.bot.call

        async def call(method,*args,**kwargs):
            return records if method=="personal_finances" else await real(method,*args,**kwargs)

        self.bot.call=call
        with patch("majestic.personal_finance.wizard_reply",new=ready):
            await show_payments(self.bot,target,10,15,mode="all",page=1)
            self.assertIn("2/3",ready.call_args.kwargs["embed"].fields[-1].name)
            self.assertIn("Запись 9",ready.call_args.kwargs["embed"].fields[-1].value)
            self.assertNotIn("Запись 10",ready.call_args.kwargs["embed"].fields[-1].value)
            records.clear()
            await show_payments(self.bot,target,10,15)
            self.assertTrue(ready.call_args.kwargs["embed"].fields[-1].value.startswith("Нет выплат"))
            with self.assertRaises(ValueError):
                await show_payments(self.bot,Obj(guild_id=10,user=Obj(id=16)),10,15)

    async def test_t19_t45_t52_incomplete_inventory_permissions_and_missing_role(self):
        import discord
        from unittest.mock import Mock
        from majestic.personnel_discord import authorized, checked_channel, guild_roster, validate_settings
        me=Obj(id=2)
        actor=Obj(id=99,bot=False,pending=False,roles=[Obj(id=109)])
        channel=Mock(spec=discord.TextChannel)
        channel.id=60
        guild=Obj(id=10,me=me,default_role=Obj(id=10),fetch_member=AsyncMock(return_value=actor),
                  fetch_channel=AsyncMock(return_value=channel),unavailable=True)
        channel.guild=guild
        channel.permissions_for.side_effect=lambda member:Obj(view_channel=member is not guild.default_role,
                  send_messages=True,embed_links=True,read_message_history=True)
        rows,_,complete=await guild_roster(self.bot,guild)
        self.assertFalse(complete)
        self.assertEqual(rows[0]["member"],15)
        with self.assertRaisesRegex(ValueError,"канал"):
            await authorized(self.bot,guild,99,"publication","publish",context=(999,("panel",)))
        actor.roles=[]
        with self.assertRaisesRegex(ValueError,"разрешения"):
            await authorized(self.bot,guild,99,"publication","publish",context=(60,("panel",)))
        actor.roles=[Obj(id=109)]
        self.assertEqual((await authorized(self.bot,guild,99,"publication","publish",context=(60,("panel",))))[0].id,99)
        with self.assertRaisesRegex(ValueError,"Канал не настроен"):
            await checked_channel(guild,0)
        guild.fetch_roles=AsyncMock(return_value=[Obj(id=109)])
        with self.assertRaisesRegex(ValueError,"Удалённые роли"):
            await validate_settings(guild,actor,"publication",publication_settings())

    async def test_t50_reconciliation_does_not_touch_another_bot(self):
        from majestic.publication_discord import deliver_publication
        draft=self.store.publication_draft(10,99,63,dict(kind="text",text="Тест"))
        self.store.publication_begin(10,draft["id"],99,0)
        self.store.publication_delivered(10,draft["id"],402)
        intent=self.store.publication_mutation(10,draft["id"],99,0)
        discord_message=Obj(id=402,author=Obj(id=5),delete=AsyncMock(),channel=Obj(id=63))
        channel=Obj(id=63,fetch_message=AsyncMock(return_value=discord_message))
        config=self.store.people_config(10,"publication")
        fake=Obj(user=Obj(id=4),call=self.bot.call)
        with (patch("majestic.publication_discord.authorized",new=AsyncMock(return_value=(Obj(id=99),config))),
              patch("majestic.publication_discord.checked_channel",new=AsyncMock(return_value=channel)),
              patch("majestic.publication_discord.publication_channel",new=AsyncMock(return_value=channel))):
            with self.assertRaisesRegex(ValueError,"только своими"):
                await deliver_publication(fake,Obj(id=10),intent)
        discord_message.delete.assert_not_awaited()
        self.assertEqual(self.store.publication(10,draft["id"])["state"],"deleting")

    async def test_t61_duplicate_sanction_confirmation_has_one_audit_record(self):
        self.store.save_people_config(10,99,"discipline",discipline_settings(),0)
        values=await asyncio.gather(*(asyncio.to_thread(self.store.sanction_issue,10,99,15,0,
            "Причина",{},1,operation="same-confirmation") for _ in range(2)))
        self.assertEqual(values[0],values[1])
        self.assertEqual(len(self.store.sanctions(10,15)),1)
        self.assertEqual(len(self.store.people_audit(10,15)),1)
