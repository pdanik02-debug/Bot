import asyncio
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from majestic.leave_discord import sync_leave_roles


class LeaveRoleTests(IsolatedAsyncioTestCase):
    async def test_existing_role_is_preserved_and_bot_grant_is_removed(self):
        role = NS(id=71)
        existing = NS(id=51, roles=[role], pending=False, bot=False,
                      add_roles=AsyncMock(), remove_roles=AsyncMock())
        newcomer = NS(id=52, roles=[], pending=False, bot=False,
                      add_roles=AsyncMock(), remove_roles=AsyncMock())
        members = {51: existing, 52: newcomer}
        guild = NS(id=10, fetch_roles=AsyncMock(return_value=[role]),
                   fetch_member=AsyncMock(side_effect=members.get))
        active, tracked = {51, 52}, set()

        def call(method, *args):
            if method == "leave_policy":
                return {"role": 71}
            if method == "leave_role_state":
                return active, tracked.copy()
            _, member, role_id, owned = args
            if owned:
                tracked.add((member, role_id))
            else:
                tracked.discard((member, role_id))

        lock = asyncio.Lock()
        bot = NS(call=AsyncMock(side_effect=call), event_lock=lambda _: lock)
        with patch("majestic.leave_discord.validate_leave_role", new=AsyncMock(return_value=role)):
            await sync_leave_roles(bot, guild, 1)
            self.assertEqual(tracked, {(52, 71)})
            newcomer.roles.append(role)
            active.clear()
            await sync_leave_roles(bot, guild, 2)
        existing.add_roles.assert_not_awaited()
        existing.remove_roles.assert_not_awaited()
        newcomer.add_roles.assert_awaited_once()
        newcomer.remove_roles.assert_awaited_once()
        self.assertEqual(tracked, set())
