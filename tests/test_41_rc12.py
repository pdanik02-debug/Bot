"""Rev2 rank, HTTP boundary, presentation and publishing regressions."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, Mock, patch
import time
import unittest

import discord

from majestic.bot import FamilyBot
from majestic.family_hub import hub_embed
from majestic.personnel import rank_for
from majestic.rank_catalog import catalog_of,next_rank,normalize_catalog
from majestic.rc12_discord import RC12Actions, publication_filter, rank_catalog_plan
from majestic.store import Store
from test_41_rc11 import promotion_settings


class RC12Data(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)/"fixture.sqlite"
        self.db=Store(self.path)
        self.db.save_people_config(10,99,"promotion",promotion_settings(),0)
        self.db.save_people_config(20,99,"promotion",promotion_settings(),0)

    def apply(self,rows,*,initial=1,operation="a"*32,revision=0,affected=()):
        self.db.prepare_rank_operation(10,99,operation,revision,1,{"initial":initial,"rows":rows},list(affected))
        return self.db.finish_rank_operation(10,operation)

    def test_g08_g09_g10_rank_ids_stable_order_and_legacy_write_guard(self):
        db=self.db
        current=db.rank_catalog(10)
        self.assertEqual([row["id"] for row in current["rows"]],list(range(1,10)))
        db.people_baseline(10,18,1,101,int(time.time())-100,99)
        rows=current["rows"]
        add={"name":"Координатор","role":123,"application":True,"rules":[]}
        rows.insert(1,add)
        self.apply(rows)
        after=Store(self.path).people_config(10,"promotion")
        self.assertEqual(rank_for(after,{30,123}),10)
        self.assertEqual(next_rank(after,1)["id"],10)
        self.assertEqual(after["ranks"]["1"],101)
        self.assertEqual(after["catalog"]["initial"],1)
        self.assertEqual(db.rank_catalog(20)["revision"],0)
        with self.assertRaises(ValueError):
            db.save_people_config(10,99,"promotion",promotion_settings()|{"ranks":{"1":555}},1)
        with self.assertRaisesRegex(ValueError,"Каталог|изменились"):
            self.apply(rows,operation="b"*32)
        self.assertTrue(db.people_progress(10,18,{30,101})["since"])

    def test_g11_g13_g14_archive_identity_and_invalid_role(self):
        current=self.db.rank_catalog(10)
        rows=current["rows"]
        with self.assertRaises(ValueError):
            normalize_catalog({"initial":1,"rows":rows+[dict(name="Дубль",role=rows[0]["role"])]},current,10)
        with self.assertRaises(ValueError):
            normalize_catalog({"initial":1,"rows":rows[1:]},current,10)
        self.apply(rows[1:],initial=2)
        final=self.db.rank_catalog(10)
        archived=next(row for row in final["rows"] if row["id"]==1)
        self.assertTrue(archived["archived"])
        self.assertEqual(archived["role"],101)
        self.assertEqual(final["initial"],2)

    def test_g15_g16_g17_g20_evaluation_order_disabled_and_unknown(self):
        current=self.db.rank_catalog(10)
        rows=current["rows"]
        target=rows[1]
        target["rules"]=[
            {"kind":"rate","title":"Явка","period":"all","threshold":50},
            {"kind":"family_days","title":"Стаж","period":"all","threshold":1,"enabled":False},
            {"kind":"manual","title":"Уровень","evidence":"number"},
        ]
        self.apply(rows)
        qualified=self.db.people_progress(10,13,{30,101})
        self.assertEqual([item["status"] for item in qualified["checks"]],["unknown","disabled","review"])
        self.assertIn("нет подтверждённых данных",qualified["reason"])
        multiple=self.db.people_progress(10,13,{30,101,102})
        self.assertIn("несколько ранговых",multiple["reason"])
        self.assertIn("Назначается руководством",self.db.people_progress(10,13,{30,106})["reason"])
        self.assertIn("Максимальный",self.db.people_progress(10,13,{30,109})["reason"])

    def test_g18_g21_g22_application_snapshot_and_evidence(self):
        cat=self.db.rank_catalog(10)
        rows=cat["rows"]
        rows[1]["rules"]=[{"kind":"manual","title":"Проверенный уровень","evidence":"number"}]
        self.apply(rows)
        request=self.db.promotion_submit(10,12,{30,101},"","Проверяемое достижение")
        snap=self.db.promotion_snapshot(10,request)
        self.assertEqual((snap["current_rank"],snap["target_rank"],snap["catalog_revision"]),(1,2,1))
        self.assertEqual(snap["requirements"]["checks"][0]["status"],"review")
        with self.assertRaisesRegex(ValueError,"активная"):
            Store(self.path).promotion_submit(10,12,{30,101},"","Повтор")
        roles={30,101}
        with self.assertRaisesRegex(ValueError,"ручное условие"):
            self.db.promotion_decide(10,request,99,"accept","Проверено",
                roles=roles,plan={"revision":1,"catalog_revision":1,"evidence":{"0":"не число"}})
        self.db.promotion_decide(10,request,99,"accept","Проверено",
                roles=roles,plan={"revision":1,"catalog_revision":1,"evidence":{"0":11}})
        self.assertEqual(self.db.promotion_snapshot(10,request)["evidence"],{"0":11})
        self.assertEqual(self.db.promotion(10,request)["state"],"sync")

    def test_g02_g06_saved_channel_policy_and_publication_key(self):
        publication={"destinations":[80,81],"panel":83,"audit":84}
        self.db.save_people_config(10,99,"publication",publication,0)
        self.assertEqual(self.db.people_config(10,"publication")["policy"],"selected")
        self.db.save_people_config(10,99,"publication",publication|{"policy":"all"},1)
        with self.assertRaisesRegex(ValueError,"RC12"):
            self.db.save_people_config(10,99,"publication",publication,2)
        data={"kind":"text","text":"Проверка"}
        draft=self.db.publication_draft(10,99,80,data,key="a"*32)
        self.db.publication_begin(10,draft["id"],99,0)
        after=Store(self.path).publication_draft(10,99,80,data,key="a"*32)
        self.assertEqual(after["id"],draft["id"])
        self.assertEqual(after["state"],"sending")
        with self.assertRaises(ValueError):
            self.db.publication_draft(10,99,81,data,key="a"*32)
        self.assertNotEqual(self.db.publication_draft(20,99,81,data,key="a"*32)["id"],draft["id"])

    def test_g12_atomic_fulfillment_keeps_verified_seniority(self):
        db=self.db
        db.people_baseline(10,18,1,101,int(time.time())-1000,99)
        before=db.people_progress(10,18,{30,101})["since"]
        rows=db.rank_catalog(10)["rows"]
        rows[0]["role"]=123
        db.prepare_rank_operation(10,99,"c"*32,0,1,{"initial":1,"rows":rows},
                                  [{"member":18,"remove":101,"add":123,"previous_id":1,"rank_id":1}])
        self.assertEqual(Store(self.path).rank_catalog(10)["rows"][0]["role"],101)
        self.assertEqual(self.db.people_progress(10,18,{30,101})["reason"],"Ранговые роли ожидают сверки.")
        db.finish_rank_operation(10,"c"*32)
        db.finish_rank_operation(10,"c"*32)
        self.assertEqual(db.people_progress(10,18,{30,123})["since"],before)
        self.assertEqual(db.rank_catalog(10)["revision"],1)

    def test_g14_archival_checks_pending_applications_in_transaction(self):
        db=self.db
        rows=db.rank_catalog(10)["rows"]
        rows[1]["rules"]=[]
        self.apply(rows)
        db.promotion_submit(10,12,{30,101},"","Повышение")
        rows=[rank for rank in db.rank_catalog(10)["rows"] if rank["id"]!=2]
        with self.assertRaisesRegex(ValueError,"активной заявке"):
            self.apply(rows,operation="d"*32,revision=1)


class RC12Windows(unittest.TestCase):
    def test_remote_window_starts_before_version_is_known(self):
        from PySide6.QtWidgets import QApplication
        from majestic.remote_desktop import RemoteStore
        from majestic.ui import GarpiWindow

        app=QApplication.instance() or QApplication([])
        with TemporaryDirectory() as temp:
            root=Path(temp)
            connection=Mock()
            store=RemoteStore(connection,Store(root/"test.sqlite"))
            window=GarpiWindow(store,root,smoke=True)
            self.assertFalse(window.remote_capabilities)
            self.assertEqual(window.rc12_section,"Обзор")
            connection.call.assert_not_called()
            window.timer.stop()
            window.remote_render_timer.stop()
            window.hide()
            store.executor.shutdown()

    def test_a10_composer_restores_drafts_only_on_their_server(self):
        from PySide6.QtWidgets import QApplication
        from majestic.ui import GarpiWindow

        app=QApplication.instance() or QApplication([])
        with TemporaryDirectory() as temp:
            root=Path(temp)
            store=Store(root/"test.sqlite")
            for guild in (11,22):
                store.update_settings(guild,zone="UTC")
            window=GarpiWindow(store,root,smoke=True)
            window.receive_inventory([dict(id=guild,name=f"Тест {guild}",owner_access=True,available=True,
                                           channels=[],roles=[],voice=[]) for guild in (11,22)])
            window.server.setCurrentIndex(window.server.findData(11))
            form=window.rc12_compose
            form["channel"].addItem("#объявления",71)
            form["channel"].setCurrentIndex(form["channel"].findData(71))
            form["message"].setPlainText("Только для 11")
            window.server.setCurrentIndex(window.server.findData(22))
            self.assertEqual(form["message"].toPlainText(),"")
            self.assertEqual(form["channel"].findData(71),-1)
            form["message"].setPlainText("Только для 22")
            window.server.setCurrentIndex(window.server.findData(11))
            self.assertEqual(form["channel"].currentData(),71)
            self.assertEqual(form["message"].toPlainText(),"Только для 11")
            window.server.setCurrentIndex(window.server.findData(22))
            self.assertEqual(form["message"].toPlainText(),"Только для 22")
            for query,route in (
                ("лог входов",("Discord","Журналы")),
                ("рекрутер",("Рекрутинг","Рекрутеры")),
                ("выплата",("Финансы","Ведомости")),
                ("войс",("Discord","Голосовые")),
                ("бронежилеты",("Правила семьи","Взыскания и ресурсы")),
            ):
                window.global_search.setText(query)
                window.find_page()
                self.assertEqual((window.rc12_section,window.rc12_tab),route)
            window.open_rc12_route("Статистика","Капты")
            self.assertEqual(window.stats_event_type.currentData(),"capt")
            window.open_rc12_route("Статистика","Явки")
            self.assertEqual(window.stats_event_type.currentData(),"regular")
            window.open_rc12_route("Состав семьи","Руководство")
            self.assertEqual(window.family_table.rowCount(),0)
            window.timer.stop()
            window.hide()


class RC12Async(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store=Store(Path(temp.name)/"data.sqlite")
        self.store.update_settings(10,zone="UTC")
        self.bot=FamilyBot(self.store)

    async def test_g01_g03_channel_permission_and_policy(self):
        actor,bot=Obj(id=90),Obj(id=2)
        guild=Obj(id=10,me=bot)
        allowed=Obj(view_channel=True,send_messages=True)
        denied=Obj(view_channel=False,send_messages=True)
        channel=Mock(spec=discord.TextChannel)
        channel.id,channel.guild=66,guild
        channel.permissions_for.return_value=allowed
        config={"panel":61,"audit":62,"destinations":[],"policy":"selected"}
        self.assertFalse(publication_filter(guild,channel,actor,config))
        self.assertTrue(publication_filter(guild,channel,actor,config|{"policy":"all"}))
        channel.permissions_for.side_effect=lambda member:denied if member is actor else allowed
        self.assertFalse(publication_filter(guild,channel,actor,config|{"policy":"all"}))
        channel.guild=Obj(id=20)
        self.assertFalse(publication_filter(guild,channel,actor,config|{"policy":"all"}))

    async def test_g01_target_inventory_has_more_than_25_with_category_and_exact_id(self):
        service=RC12Actions()
        service.bot=self.bot
        actor=Obj(id=90)
        guild=Obj(id=10,me=Obj(id=2),fetch_roles=AsyncMock(return_value=[]))
        permitted=Obj(view_channel=True,send_messages=True)
        category=Mock(spec=discord.CategoryChannel)
        category.id,category.name=99,"Два одинаковых названия"
        channels=[]
        for index in range(55):
            channel=Mock(spec=discord.TextChannel)
            channel.id,channel.name,channel.category_id,channel.guild=100+index,"новости",99,guild
            channel.permissions_for.return_value=permitted
            channels.append(channel)
        guild.fetch_channels=AsyncMock(return_value=[category,*channels])
        configuration={"panel":152,"audit":153,"destinations":[],"mentions":[],"policy":"all"}
        service._rc12_publisher=AsyncMock(return_value=(guild,actor,configuration))
        result=await service.rc12_publication_targets(10)
        ids={row["id"] for row in result["channels"]}
        self.assertEqual(len(ids),53)
        self.assertIn(154,ids)
        self.assertNotIn(152,ids)
        self.assertTrue(all(row["category"]==category.name for row in result["channels"]))

    async def test_g25_g27_hub_reflects_saved_catalog_only(self):
        self.store.save_people_config(10,90,"promotion",promotion_settings(),0)
        before=await hub_embed(self.bot,Obj(id=10))
        rows=self.store.rank_catalog(10)["rows"]
        rows.append({"role":1210,"name":"Десятый","application":True,"rules":[]})
        self.store.prepare_rank_operation(10,90,"a"*32,0,1,{"initial":1,"rows":rows},[])
        waiting=await hub_embed(self.bot,Obj(id=10))
        self.assertEqual(before.to_dict(),waiting.to_dict())
        self.store.finish_rank_operation(10,"a"*32)
        updated=await hub_embed(self.bot,Obj(id=10))
        self.assertIn("· 10",updated.fields[-1].value)
        self.assertNotIn("Static",str(updated.to_dict()))

    async def test_g04_g05_publication_preview_and_explicit_send_use_same_identity(self):
        remote=RC12Actions()
        remote.bot=self.bot
        guild=Obj(id=10,me=Obj(id=7))
        actor=Obj(id=99)
        channel=Obj(id=71,name="общественный")
        self.store.save_people_config(10,99,"publication",{"policy":"all"},0)
        cfg=self.store.people_config(10,"publication")
        remote._rc12_publisher=AsyncMock(return_value=(guild,actor,cfg))
        result={}
        async def delivered(bot,guild,row,**_):
            result["actor"]=row["actor"]
            return self.store.publication_delivered(guild.id,row["id"],551)
        with (patch("majestic.rc12_discord.publication_channel",new=AsyncMock(return_value=channel)),
              patch("majestic.rc12_discord.verify_mentions",new=AsyncMock()),
              patch("majestic.rc12_discord.deliver_publication",new=AsyncMock(side_effect=delivered)) as send):
            raw={"channel":71,"kind":"text","text":"Сообщение @everyone"}
            preview=await remote.rc12_publication(10,"preview",raw)
            self.assertNotIn("@everyone",preview["content"])
            send.assert_not_awaited()
            data=raw|{"digest":preview["digest"],"key":"b"*32}
            with self.assertRaises(ValueError):
                await remote.rc12_publication(10,"send",data|{"text":"Другой текст"})
            receipt=await remote.rc12_publication(10,"send",data)
            repeated=await remote.rc12_publication(10,"send",data)
            self.assertEqual(receipt["message"],repeated["message"])
            self.assertEqual(result["actor"],99)
            self.assertEqual(send.await_count,1)
