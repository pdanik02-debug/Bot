import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock

from majestic.control import wizard_reply
from majestic.desktop_actions import DesktopActions
from majestic.store import Store


class RC4Regressions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.sqlite"
        self.store = Store(self.path)
        self.store.update_settings(100, family_roles=[91])

    def event(self, title, kind="regular"):
        return self.store.create(guild=100, channel=74, organizer=1, role=0, title=title,
                                 description="", starts=int(time.time()) + 600, place="",
                                 kind="Сбор", mandatory=False, emergency=False,
                                 members=[(1, "Игрок")], event_type=kind)

    def profile(self, guild, static):
        self.store.update_directory(guild, [(1, "Игрок", "Семья", "", False, True)], profiles=[
            (1, "Игрок", static, "", {91: ["Семья", ""]}, "Игрок", ""),
        ])

    def test_static_supplement_is_scoped_confirmed_and_keeps_exports(self):
        event = self.event("БАНК")
        self.profile(200, "9988")
        self.store.signup(event, 1, "Игрок", [91])
        self.store.transition(event, "completed")
        self.assertFalse(self.store.finance_defaults(100, event)[1][0]["suggested_static"])
        self.profile(100, "423305")
        roster = self.store.finance_defaults(100, event)[1]
        self.assertEqual(roster[0]["suggested_static"], "423305")
        with self.assertRaisesRegex(ValueError, "Static ID"):
            self.store.bonus_preview(100, event, 100000, 35)
        with self.assertRaisesRegex(ValueError, "Профиль Discord изменился"):
            self.store.bonus_preview(100, event, 100000, 35, static_ids={1: "9988"})
        data, created = self.store.bonus_export(100, event, 1, 100000, 35, static_ids={1: "423305"})
        self.assertTrue(created)
        self.assertEqual(data["text"], "staticId;amount;comment\r\n423305;35000;БАНК\r\n")
        with self.assertRaisesRegex(ValueError, "TXT премии"):
            self.store.contract_payout(100, event, 1, static_ids={1: "423305"})
        contract = self.event("Контракт")
        self.store.signup(contract, 1, "Игрок", [91])
        self.store.transition(contract, "completed")
        self.assertEqual(self.store.contract_payout(100, contract, 1),
                         ("423305;;Контракт\r\n", True))
        self.profile(100, "9999")
        self.assertFalse(self.store.finance_lineup(100, event)[1][0]["static_id"])
        self.assertEqual(self.store.bonus_export(100, event, 1), (data, False))
        self.assertEqual(self.store.contract_payout(100, contract, 1, static_ids={}),
                         ("423305;;Контракт\r\n", False))

    def test_existing_snapshot_reports_conflict_and_preserves_id(self):
        self.profile(100, "423305")
        event = self.event("Тест выплат")
        self.store.signup(event, 1, "Игрок", [91])
        self.store.transition(event, "completed")
        self.profile(100, "9999")
        roster = self.store.finance_defaults(100, event)[1]
        self.assertEqual(roster[0]["static_conflict"], "9999")
        self.assertFalse(roster[0]["suggested_static"])
        self.assertEqual(self.store.contract_payout(100, event, 1, static_ids={}),
                         ("423305;;Тест выплат\r\n", True))

    def test_close_timer_cancel_restart_types_and_legacy(self):
        legacy = self.event("Старый закрытый")
        capt = self.event("Капт", "capt")
        regular = self.event("Сбор")
        self.store.registration_state(legacy, 1, "quiet")
        self.store.update_settings(100, auto_finish_regular=True, auto_finish_capt=False)
        self.store.registration_state(capt, 1, "quiet")
        self.store.registration_state(regular, 1, "tag")
        self.store.registration_state(regular, 1, "open")
        restarted = Store(self.path)
        future = int(time.time()) + 301
        self.assertEqual(restarted.auto_finish(future), [])
        restarted.registration_state(regular, 1, "quiet")
        self.assertEqual(restarted.auto_finish(future - 3), [])
        self.assertEqual(Store(self.path).auto_finish(future), [regular])
        self.assertEqual(restarted.auto_finish(future), [])
        self.assertEqual(restarted.event(regular)["state"], "completed")
        self.assertEqual(restarted.event(legacy)["state"], "active")
        self.assertEqual(restarted.event(capt)["state"], "active")

    def test_owner_desktop_preview_does_not_depend_on_discord_finance_role(self):
        async def run():
            member = Obj(id=1, roles=[])
            guild = Obj(id=100, unavailable=False, fetch_member=AsyncMock(return_value=member))
            bot = Obj(get_guild=lambda _: guild, is_ready=lambda: True,
                      application_info=AsyncMock(return_value=Obj(owner=member)),
                      system_owner_id=AsyncMock(return_value=1), require_guild=AsyncMock(),
                      call=AsyncMock(return_value={"each": 35000}))
            worker = DesktopActions()
            worker.bot = bot
            self.assertEqual(await worker.desktop_bonus(100, 10, profit=100000, percent=35), {"each": 35000})
            bot.call.assert_awaited_once_with("bonus_preview", 100, 10, 100000, 35, None, static_ids=None)
            bot.system_owner_id.return_value = 2
            with self.assertRaisesRegex(ValueError, "владельцу Cramer"):
                await worker.desktop_bonus(100, 10, profit=100000, percent=35)
            self.assertEqual(bot.call.await_count, 1)
        asyncio.run(run())

    def test_wizard_never_edits_public_launcher(self):
        async def run():
            response = Obj(is_done=lambda: False, edit_message=AsyncMock(), send_message=AsyncMock())
            interaction = Obj(message=Obj(flags=Obj(ephemeral=False)), response=response)
            await wizard_reply(interaction, "Первый шаг")
            response.send_message.assert_awaited_once()
            response.edit_message.assert_not_awaited()
            interaction.message.flags.ephemeral = True
            await wizard_reply(interaction, "Следующий шаг")
            response.edit_message.assert_awaited_once()
        asyncio.run(run())
