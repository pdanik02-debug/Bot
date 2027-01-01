"""Discord interactions are local fakes. SQLite and registration are real."""
import asyncio
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Obj
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

from majestic.bot import FamilyBot
from majestic.custom_panels import panel_spec, panel_view
from majestic.section_panels import preset, SECTIONS
from majestic.store import Store


class Sections(IsolatedAsyncioTestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Store(Path(folder.name)/"panels.sqlite")
        self.db.update_settings(11, family_roles=[30])
        self.member = Obj(id=85, roles=[Obj(id=30)], display_name="Тест", bot=False,
                          pending=False, is_timed_out=lambda:False)
        self.allowed = True
        channel = Obj(permissions_for=lambda member:Obj(view_channel=self.allowed))
        self.guild = Obj(id=11,fetch_member=AsyncMock(return_value=self.member), get_channel_or_thread=lambda cid:channel)
        self.user = Obj(guild=self.guild,guild_id=11,channel_id=61,user=self.member,message=Obj(id=91),
                        response=Obj(is_done=lambda:False,send_message=AsyncMock(),send_modal=AsyncMock(),defer=AsyncMock()))
        async def call(method,*args,**kwargs):
            return getattr(self.db,method)(*args,**kwargs)
        self.bot = Obj(require_guild=AsyncMock(),call=call,event_lock=lambda k:asyncio.Lock(),queue_card=Mock())
        self.bot.player_action = lambda *args:FamilyBot.player_action(self.bot,*args)

    def view(self,name):
        spec = panel_spec(preset(name)|{"roles":[30],"channel":61},11)
        key = f"{list(SECTIONS).index(name)+1:032x}"
        self.db.custom_panel_save(11,key,None,spec,91)
        return panel_view(self.bot,key,spec,1)

    def last(self):
        result=self.user.response.send_message.call_args.kwargs
        self.assertTrue(result["ephemeral"])
        return result["view"]

    def event(self):
        return self.db.create(guild=11,channel=61,organizer=100,role=0,title="Сбор",description="",
                              starts=int(time.time())+3600,place="",kind="Сбор",mandatory=False,
                              emergency=False,members=[(85,"Тест")])

    async def test_restart_and_stale_message(self):
        for name in SECTIONS:
            self.view(name)
        rows=Store(self.db.path).custom_panels(11)
        self.assertEqual(len(rows),6)
        ids=set()
        for row in rows:
            view=panel_view(self.bot,row["id"],row["config"],row["revision"])
            self.assertTrue(view.is_persistent())
            self.user.message.id=92
            for button in view.children:
                self.assertNotIn(button.custom_id,ids)
                ids.add(button.custom_id)
                with self.assertRaisesRegex(ValueError,"действующую"):
                    await button.callback(self.user)

    async def test_signup_and_cancel_via_actual_bot_actions(self):
        event=self.event()
        view=self.view("Мероприятия")
        for index in (1,2):
            await view.children[index].callback(self.user)
            await self.last().children[0].callback(self.user)
            confirm=self.last().children[0]
            self.assertEqual(len(self.db.panel_events(11,85,True)),index-1)
            self.assertFalse(self.db.panel_events(11,84,True))
            await confirm.callback(self.user)
            await confirm.callback(self.user)
            self.assertEqual(len(self.db.panel_events(11,85,True)),2-index)
        self.assertEqual(self.bot.queue_card.call_count,2)
        self.bot.queue_card.assert_called_with(event)

    async def test_revoke_while_confirming_and_hidden_channel(self):
        self.event()
        view=self.view("Мероприятия")
        self.allowed=False
        await view.children[1].callback(self.user)
        self.assertIsNone(self.last())
        self.allowed=True
        await view.children[1].callback(self.user)
        await self.last().children[0].callback(self.user)
        self.member.roles=[]
        with self.assertRaisesRegex(ValueError,"нет доступа"):
            await self.last().children[0].callback(self.user)
        self.assertFalse(self.db.panel_events(11,85,True))

    async def test_leave_form_and_no_pending_cancellation(self):
        view=self.view("Отпуска")
        await view.children[0].callback(self.user)
        self.user.response.send_modal.assert_awaited_once()
        await view.children[2].callback(self.user)
        self.assertIsNone(self.last())
        self.assertFalse(self.db.leave_rows(11,85))

    async def test_personal_queues_and_finance(self):
        self.db.update_directory(11,[(85,"Тест","Семья","",False,True)])
        for name,indices in (("Дисциплина",[0,1,2]),("Финансы",[0,1]),("Заявки",[1,2])):
            view=self.view(name)
            for index in indices:
                self.user.response.send_message.reset_mock()
                await view.children[index].callback(self.user)
                self.last()

    async def test_extra_button_role_cannot_override_panel_role(self):
        config=preset("Отпуска") | {"roles":[30],"channel":61}
        config["buttons"][0]["roles"]=[42]
        key="a"*32
        spec=panel_spec(config,11)
        self.db.custom_panel_save(11,key,None,spec,91)
        view=panel_view(self.bot,key,spec,1)
        for combination in ([30],[42],[]):
            self.member.roles=[Obj(id=rid) for rid in combination]
            with self.assertRaisesRegex(ValueError,"нет доступа"):
                await view.children[0].callback(self.user)
        self.member.roles=[Obj(id=30),Obj(id=42)]
        await view.children[0].callback(self.user)
        self.user.response.send_modal.assert_awaited_once()
        config["buttons"][0]["roles"]=[11]
        with self.assertRaises(ValueError):
            panel_spec(config,11)

    async def test_promotion_without_rank_does_not_create_application(self):
        view=self.view("Повышения")
        for index in (0,1,2):
            await view.children[index].callback(self.user)
            self.last()
        self.assertIsNone(self.db.promotion_current(11,85))
        self.user.response.send_modal.assert_not_awaited()

    async def test_private_request_only_author_and_recheck_at_modal(self):
        view=self.view("Дисциплина")
        await view.children[3].callback(self.user)
        modal=self.user.response.send_modal.call_args.args[0]
        self.user.response.defer=AsyncMock()
        self.user.id=520
        self.member.roles=[]
        with self.assertRaisesRegex(ValueError,"нет доступа"):
            await modal.callback(self.user,"Личное")
        self.member.roles=[Obj(id=30)]
        await modal.callback(self.user,"Личное")
        await modal.callback(self.user,"Личное")
        self.assertEqual(len(self.db.request_list(11,"discipline",85)),1)
        for args in ((11,"discipline",84),(11,"finance",85),(12,"discipline",85)):
            self.assertFalse(self.db.request_list(*args))
        await view.children[4].callback(self.user)
        await self.last().children[0].callback(self.user)
        self.assertIn("Личное",self.user.response.send_message.call_args.kwargs["embed"].description)

    async def test_finance_no_rows_cannot_send_unlinked_report(self):
        view=self.view("Финансы")
        await view.children[2].callback(self.user)
        self.assertIsNone(self.last())
        self.user.response.send_modal.assert_not_awaited()
        self.assertEqual(self.db.request_list(11,"finance",85),[])
