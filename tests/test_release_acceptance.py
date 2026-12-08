import asyncio
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock

from majestic.desktop_actions import DesktopActions
from majestic.store import Store


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "release.sqlite")
        self.starts = int(time.time())+1800
        self.store.update_settings(10,family_roles=[8,9])

    def event(self, title="ТЕСТ 01"):
        event = self.store.create(guild=10, channel=11, organizer=1, role=0, title=title, description="",
                                  starts=self.starts, place="", kind="Сбор", mandatory=False, emergency=False,
                                  members=[(i, str(i)) for i in range(1, 6)],
                                  registration=dict(capacity=2, closes=self.starts-400))
        self.store.message(event, 900)
        return event

    def test_timer_offer_expiry_manual_add_and_restart(self):
        event = self.event()
        self.store.save_rank_priorities(10, True, [9,8])
        for member, roles in ((1,[]),(2,[]),(3,[8]),(4,[9]),(5,[9])):
            self.store.signup(event, member, str(member), roles, now=self.starts-900)
        self.store.ready(event, 3)
        self.store.ready(event, 4)
        self.assertTrue(self.store.checkin(event, 1, now=self.starts-1799))
        self.assertEqual(self.store.auto_close(self.starts-400), [event])
        with self.assertRaisesRegex(ValueError, "закрыта"):
            self.store.signup(event, 6, "Поздний", [], now=self.starts-399)
        now = self.starts-300
        changes, first = self.store.process_replacements(now)
        self.assertEqual(changes, [event])
        self.assertEqual(first[0][4], 4)
        self.assertEqual([row["member"] for row in self.store.lineup(event) if not row["reserved"]], [1])
        reopened = Store(self.store.path)
        self.assertEqual(reopened.process_replacements(now+59), ([], []))
        _, second = reopened.process_replacements(now+60)
        self.assertEqual(second[0][4], 3)
        with self.assertRaises(ValueError):
            reopened.accept_replacement(event, 4, now+60)

        def accept(_):
            try:
                reopened.accept_replacement(event, 3, now+61)
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(accept, range(12))), 1)
        self.assertTrue(reopened.checkin(event,3,now=now+62))
        self.assertEqual(reopened.event(event)["state"], "active")
        reopened.set_registration(event, 1, capacity=3, closes=self.starts-400)
        self.assertFalse(reopened.signup(event,6,"Поздний",[],now=now+62,added_by=1))
        self.assertTrue(any("по таймеру" in row["action"] for row in reopened.audit(10)))
        self.assertTrue(any("предложенное место" in row["action"] for row in reopened.audit(10)))

    def test_payout_rejects_invalid_and_is_idempotent_for_final_lineup(self):
        event = self.event()
        for member in (2,1,3):
            self.store.signup(event, member, str(member), [])
        self.store.checkin(event, 2)
        self.store.ready(event, 3)
        self.store.transition(event, "completed")

        def profile(member, nickname, static):
            return (member, "", static, "", {}, nickname, "")

        self.store.update_directory(10, [], profiles=[profile(2,"Игрок | 00265","00265"),
                                                     profile(1,"Старый | 423305 | Имя","423305")])
        with self.assertRaisesRegex(ValueError, "никнеймы"):
            self.store.contract_payout(10,event,1)
        self.store.update_directory(10, [], profiles=[profile(1,"Игрок | 265","265")])
        with self.assertRaisesRegex(ValueError, "повторяющиеся"):
            self.store.contract_payout(10,event,1)
        self.store.update_directory(10, [], profiles=[profile(1,"Игрок | 423305","423305"),
                                                     profile(3,"Резерв | 781204","781204")])
        expected = "00265;;ТЕСТ 01\r\n423305;;ТЕСТ 01\r\n"
        self.assertEqual(self.store.contract_payout(10,event,1), (expected,True))
        self.assertEqual(Store(self.store.path).contract_payout(10,event,1), (expected,False))
        with self.assertRaises(ValueError):
            self.store.contract_payout(11,event,1)
        self.assertEqual(sum("Сформирована выплата" in row["action"] for row in self.store.audit(10)),1)
        self.assertEqual(self.store.analytics(10)[0]["present"], 1)
        self.assertEqual(self.store.analytics(10)[0]["eligible"], 2)

    def test_bot_profile_verifies_readback_and_reports_server_nickname(self):
        async def run():
            worker = DesktopActions()
            worker.resolve_guild = lambda guild: Obj(id=guild,me=Obj(nick="Серверный ник"))
            worker.operator = AsyncMock()
            saved = Obj(name="Cramer", avatar="test-avatar",global_name=None)
            current = Obj(name="Garpi Helper",id=99,edit=AsyncMock(return_value=saved))
            worker.bot = Obj(user=current,fetch_user=AsyncMock(return_value=saved))
            result = await worker.update_bot_identity(10,"Cramer",b"example")
            self.assertIn("Серверный ник",result)
            current.edit.assert_awaited_once_with(username="Cramer",avatar=b"example")
            worker.bot.fetch_user.return_value = Obj(name="Garpi Helper",avatar=None)
            with self.assertRaisesRegex(ValueError,"не совпадают"):
                await worker.update_bot_identity(10,"Cramer")
        asyncio.run(run())
