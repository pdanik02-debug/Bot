import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from majestic.desktop_actions import DesktopActions
from majestic.store import Store


class FamilyIntegrationTests(unittest.TestCase):
    def test_identity_audit_and_existing_name_survive_reopening(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.sqlite3"
            store = Store(path)
            store.update_settings(100, family_roles=[101])
            store.update_directory(100, [(42, "Старый ник", "Семья", "", False, True)])
            store.edit_profile_identity(100, 42, "Ник", "4", "Сохранённое имя")
            store.save_family_identity(100, 42, 9, "Новый ник", "23")
            reopened = Store(path)
            player, = reopened.directory(100)
            self.assertEqual((player["nickname"], player["static_id"], player["real_name"]),
                             ("Новый ник", "23", "Сохранённое имя"))
            self.assertIn("личном деле", reopened.family_history(100, 42)[0]["action"])
            self.assertFalse(reopened.family_history(200, 42))
            with self.assertRaises(ValueError):
                reopened.save_family_identity(100, 42, 9, "Ник", "invalid")

    def test_roles_apply_only_for_owner_with_current_baseline(self):
        async def run():
            class Role:
                def __init__(self, identifier, assignable=True):
                    self.id, self.name, self.assignable = identifier, str(identifier), assignable

                def __ge__(self, other):
                    return self.id >= other.id

                def is_assignable(self):
                    return self.assignable

            family, caller, managed = Role(101), Role(102), Role(103, False)
            member = NS(id=42, roles=[family, managed], top_role=managed, bot=False, pending=False,
                        add_roles=AsyncMock(), remove_roles=AsyncMock())
            guild = NS(id=100, owner_id=9, roles=[family, caller, managed], fetch_member=AsyncMock(return_value=member),
                       me=NS(id=8, guild_permissions=NS(manage_roles=True), top_role=Role(999)))
            actions = DesktopActions()
            actions.bot = NS(call=AsyncMock(return_value={"family_roles": [101]}),
                             event_lock=lambda _key: asyncio.Lock())
            actions.resolve_guild = lambda _: guild
            actions.operator = AsyncMock(return_value=(NS(id=9), 3))
            with patch("majestic.desktop_actions.sync_directory", new_callable=AsyncMock) as sync:
                with self.assertRaisesRegex(ValueError, "изменились"):
                    await actions.change_family_roles(100, 42, {102}, {101})
                with self.assertRaisesRegex(ValueError, "Доступ"):
                    await actions.change_family_roles(100, 42, {101}, {101, 103})
                member.add_roles.assert_not_awaited()
                await actions.change_family_roles(100, 42, {101}, {101, 102})
                member.add_roles.assert_awaited_once_with(caller, reason="Cramer Helper · оператор 9")
                member.remove_roles.assert_not_awaited()
                actions.operator.assert_awaited_with(guild, administrator=True)
                sync.assert_awaited_once()
                self.assertIn("Участник 42", actions.bot.call.await_args.args[-1])
        asyncio.run(run())
