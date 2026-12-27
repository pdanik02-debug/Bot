from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

from aiohttp.test_utils import TestClient, TestServer

from majestic.server import Server
from majestic.staff_server import StaffServer


class StaffAccessTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.members = {
            1: self.member(11), 2: self.member(12), 3: self.member(13), 4: self.member(30),
        }
        guild = NS(id=30, name="Test", unavailable=False,
                   fetch_member=AsyncMock(side_effect=lambda user: self.members[user]))
        store = Mock()
        store.directory.return_value = [
            {"member": 71, "nickname": "Тест", "static_id": "4", "real_name": "Private", "family": True},
            {"member": 72, "nickname": "Посторонний", "static_id": "5", "family": False},
        ]
        self.owner = Server(store, "owner-test")
        self.owner.bot = NS(is_ready=lambda: True, get_guild=lambda number: guild if number == 30 else None,
                            require_guild=AsyncMock(), system_owner_id=AsyncMock(return_value=3))
        self.staff = StaffServer(self.owner, "123", "test", "https://staff.example/staff/callback",
                                 {30: frozenset((11, 12))})
        self.staff.identify = AsyncMock(side_effect=lambda code: int(code))
        self.client = TestClient(TestServer(self.staff.app()))
        self.admin = TestClient(TestServer(self.owner.app(self.staff)))
        await self.client.start_server()
        await self.admin.start_server()
        self.addAsyncCleanup(self.client.close)
        self.addAsyncCleanup(self.admin.close)

    @staticmethod
    def member(role):
        return NS(bot=False, pending=False, is_timed_out=lambda: False, roles=[NS(id=role)])

    @staticmethod
    def bearer(token):
        return {"Authorization": f"Bearer {token}"}

    async def login(self, member):
        start = await (await self.client.post("/staff/login")).json()
        callback = await self.client.get("/staff/callback", params={"state": start["state"], "code": member})
        self.assertEqual(callback.status, 200)
        params = {"state": start["state"]}
        response = await self.client.post("/staff/session", params=params, headers=self.bearer(start["client_key"]))
        return start, response

    async def test_equal_roles_scope_and_immediate_role_check(self):
        for member in (1, 2, 3):
            with self.subTest(member=member):
                _, response = await self.login(member)
                self.assertEqual(response.status, 200)
                headers = self.bearer((await response.json())["token"])
                permitted = await self.client.get("/staff/guilds/30/directory", headers=headers)
                self.assertEqual(await permitted.json(), [{"id": "71", "nickname": "Тест", "static_id": "4"}])
                self.assertEqual((await self.client.get("/staff/guilds/31/directory", headers=headers)).status, 403)
                self.assertEqual((await self.admin.post("/v1/rpc", headers=headers)).status, 401)
                if member != 3:
                    self.members[member].roles.clear()
                    self.assertEqual((await self.client.get("/staff/guilds/30/directory", headers=headers)).status, 403)
        _, denied = await self.login(4)
        self.assertEqual(denied.status, 403)

    async def test_one_time_state_and_owner_revocation(self):
        start = await (await self.client.post("/staff/login")).json()
        params = {"state": start["state"]}
        headers = self.bearer(start["client_key"])
        self.assertEqual((await self.client.post("/staff/session", params=params, headers=headers)).status, 202)
        self.assertEqual((await self.client.get("/staff/callback", params={"state": "wrong", "code": 1})).status, 400)
        callback = {"state": start["state"], "code": 1}
        self.assertEqual((await self.client.get("/staff/callback", params=callback)).status, 200)
        self.assertEqual((await self.client.get("/staff/callback", params=callback)).status, 400)
        self.assertEqual((await self.client.post("/staff/session", params=params, headers=self.bearer("wrong"))).status, 401)
        session = await (await self.client.post("/staff/session", params=params, headers=headers)).json()
        self.assertEqual((await self.client.post("/staff/session", params=params, headers=headers)).status, 401)
        bearer = self.bearer(session["token"])
        self.assertEqual((await self.admin.post("/v1/staff/revoke", headers=bearer)).status, 401)
        self.assertEqual((await self.admin.post("/v1/staff/revoke", headers=self.bearer("owner-test"))).status, 204)
        self.assertEqual((await self.client.get("/staff/guilds", headers=bearer)).status, 401)

    async def test_expired_state_session_and_unavailable_gateway(self):
        start = await (await self.client.post("/staff/login")).json()
        self.staff.pending[start["state"]].expires = 0
        expired = await self.client.get("/staff/callback", params={"state": start["state"], "code": 1})
        self.assertEqual(expired.status, 400)
        self.staff.identify.assert_not_awaited()
        _, response = await self.login(1)
        token = (await response.json())["token"]
        headers = self.bearer(token)
        self.owner.bot.is_ready = lambda: False
        unavailable = await self.client.get("/staff/guilds/30/directory", headers=headers)
        self.assertEqual(unavailable.status, 403)
        self.owner.store.directory.assert_not_called()
        self.staff.sessions[token] = (1, 0)
        expired = await self.client.get("/staff/guilds", headers=headers)
        self.assertEqual(expired.status, 401)

    async def test_promotion_evidence_rechecks_policy_and_guild(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from majestic.store import Store

        with TemporaryDirectory() as directory:
            store = Store(Path(directory) / "test.sqlite3")
            with store.db() as db:
                db.execute("""INSERT INTO rc11_promotions(guild,member,rank,direction,reason,stamp,revision)
                              VALUES(30,1,'member','','test',1,1)""")
                db.execute("INSERT INTO rc13_promotion_proof VALUES(1,0,?)", (b"image bytes",))
            self.assertEqual(store.promotion_proof(31, 1), [])
            self.assertIsNone(store.promotion_proof(31, 1, 0))
            self.owner.store.promotion_proof.side_effect = store.promotion_proof
            self.owner.store.people_config.return_value = {"enabled": True, "reviewers": [11, 12]}
            for member in (1, 2):
                _, response = await self.login(member)
                headers = self.bearer((await response.json())["token"])
                path = "/staff/guilds/30/promotions/1/evidence"
                self.assertEqual(await (await self.client.get(path, headers=headers)).json(), [0])
                image = await self.client.get(path + "/0", headers=headers)
                self.assertEqual(image.content_type, "image/png")
                self.assertEqual(await image.read(), b"image bytes")
                self.assertEqual((await self.client.get(path + "/1", headers=headers)).status, 404)
                self.members[member].roles.clear()
                self.assertEqual((await self.client.get(path + "/0", headers=headers)).status, 403)

    async def test_transfer_review_policy_for_both_roles_and_actor_binding(self):
        self.owner.store.people_config.return_value = {"enabled": True, "verify": [11]}
        self.owner.store.sanction_evidence.return_value = b"test screenshot bytes"
        _, response = await self.login(1)
        headers = self.bearer((await response.json())["token"])
        base = "/staff/guilds/30/claims/72"
        self.assertEqual((await self.client.get(base + "/evidence", headers=headers)).status, 403)
        self.owner.store.sanction_evidence.assert_not_called()
        self.owner.store.people_config.return_value["verify"].append(12)
        evidence = await self.client.get(base + "/evidence", headers=headers)
        self.assertEqual((evidence.status, evidence.content_type), (200, "image/png"))
        self.assertEqual(await evidence.read(), b"test screenshot bytes")
        decision = {"approve": True, "reason": "Проверено", "amount": 10}
        invalid = await self.client.post(base + "/decision", json=decision | {"actor": 2}, headers=headers)
        self.assertEqual(invalid.status, 400)
        self.owner.store.sanction_review.assert_not_called()
        valid = await self.client.post(base + "/decision", json=decision, headers=headers)
        self.assertEqual(valid.status, 204)
        self.owner.store.sanction_review.assert_called_once_with(30, 72, 1, True, "Проверено",
                                                                amount=10, kind="transfer")

    async def test_leave_decision_uses_current_staff_role_and_session_actor(self):
        _, response = await self.login(2)
        headers = self.bearer((await response.json())["token"])
        path = "/staff/guilds/30/leave/72/decision"
        decision = {"action": "approve", "revision": 1, "reason": "Проверено"}
        self.assertEqual((await self.client.post(path, json=decision | {"actor": 3}, headers=headers)).status, 400)
        self.owner.store.leave_action.assert_not_called()
        self.assertEqual((await self.client.post(path, json=decision, headers=headers)).status, 204)
        self.owner.store.leave_action.assert_called_once_with(30, 72, 2, "approve", 1, "Проверено",
                                                              staff=True, end_date=None)
        self.members[2].roles.clear()
        self.assertEqual((await self.client.post(path, json=decision, headers=headers)).status, 403)
        self.assertEqual(self.owner.store.leave_action.call_count, 1)

    async def test_event_action_scopes_record_and_accepts_only_supported_transitions(self):
        from asyncio import Lock

        _, response = await self.login(1)
        headers = self.bearer((await response.json())["token"])
        bot = self.owner.bot
        bot.event_lock = Mock(return_value=Lock())
        bot.queue_card = Mock()
        bot.call = AsyncMock(return_value=None)
        path = "/staff/guilds/30/work/events/99"
        body = {"action": "completed", "reason": ""}
        self.assertEqual((await self.client.post(path, json=body, headers=headers)).status, 409)
        bot.call.assert_awaited_once_with("event", 99, 30)
        bot.queue_card.assert_not_called()
        bot.call.reset_mock()
        bot.call.side_effect = [{"event_type": "capt", "state": "active"}]
        self.assertEqual((await self.client.post(path, json=body, headers=headers)).status, 409)
        bot.call.assert_awaited_once_with("event", 99, 30)
        bot.call.reset_mock()
        bot.call.side_effect = [{"event_type": "regular", "state": "active"}, True, None]
        self.assertEqual((await self.client.post(path, json=body, headers=headers)).status, 204)
        self.assertEqual(bot.call.await_args_list[2].args, ("audit", 30, 99, 1, "Сбор завершён"))
        bot.queue_card.assert_called_once_with(99)
        self.assertEqual((await self.client.post(path, json={"action": "hide", "reason": ""},
                                                headers=headers)).status, 400)

    async def test_finance_requires_grant_for_both_operational_roles(self):
        _, response = await self.login(2)
        headers = self.bearer((await response.json())["token"])
        self.owner.bot.call = AsyncMock(return_value={"finance": {"roles": [12]}})
        path = "/staff/guilds/30/work/finance"
        self.assertEqual((await self.client.get(path, headers=headers)).status, 403)
        self.owner.store.finance_overview.assert_not_called()
        self.owner.bot.call.return_value["finance"]["roles"].append(11)
        self.owner.store.finance_overview.return_value = {"accrued": 3, "paid": 2, "reserved": 1, "unpriced": 0}
        result = await self.client.get(path, headers=headers)
        self.assertEqual((await result.json())[0]["paid"], 2)
