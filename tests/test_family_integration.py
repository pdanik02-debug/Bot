import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

import discord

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
                member.roles = [family, caller, managed]
                await actions.change_family_roles(100, 42, {101, 102}, {101})
                member.remove_roles.assert_awaited_once_with(caller, reason="Cramer Helper · оператор 9")
                member.remove_roles.reset_mock()
                member.add_roles.reset_mock()
                another = Role(105)
                guild.roles.append(another)
                member.remove_roles.side_effect = discord.Forbidden(NS(status=403, reason="Forbidden"), "test")
                with self.assertRaisesRegex(ValueError, "Назначена роль «105»") as failure:
                    await actions.change_family_roles(100, 42, {101, 102}, {101, 105})
                self.assertNotIn("Снята роль «102»", str(failure.exception))
                self.assertEqual(sync.await_count, 3)
                guild.me.guild_permissions.manage_roles = False
                with self.assertRaisesRegex(ValueError, "Управлять ролями"):
                    await actions.change_family_roles(100, 42, {101, 102}, {101})
                actions.operator.side_effect = ValueError("Только владелец")
                guild.fetch_member.reset_mock()
                with self.assertRaisesRegex(ValueError, "Только владелец"):
                    await actions.change_family_roles(100, 42, {101}, {102})
                guild.fetch_member.assert_not_awaited()
        asyncio.run(run())


    def test_directory_search_filters_sorting_pagination_and_connection_status(self):
        from PySide6.QtWidgets import QApplication, QLabel, QScrollArea
        from majestic.ui import GarpiWindow

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "test.sqlite3"
            store = Store(path)
            store.update_settings(100, family_roles=[101])
            people = [(1000+i, f"Игрок {i:02}", "Семья" if i else "", "", i == 9, True) for i in range(10)]
            profiles = [(identifier, name, str(100-identifier+1000), "",
                         {101: ["Семья", "#fff"], **({102: ["Коллер", "#fff"]} if caller else {})}, name, "")
                        for identifier, name, _, _, caller, _ in people if identifier != 1000]
            store.update_directory(100, people, profiles=profiles)
            store.update_directory(100, people, profiles=profiles)
            window = GarpiWindow(store, root, smoke=True)
            window.timer.stop()
            window.show()
            try:
                window.go("Состав семьи")
                app.processEvents()
                self.assertEqual([value.text() for value in window.family_numbers], ["10", "9", "1", "1"])
                self.assertEqual(window.family_table.rowCount(), 8)
                window.family_next.click()
                self.assertEqual(window.family_table.rowCount(), 2)
                self.assertFalse(window.family_next.isEnabled())
                search = window.filters["Состав семьи"]["search"]
                for term in ("ИГРОК 09", "91", "1009"):
                    search.setText(term)
                    self.assertEqual(window.family_table.rowCount(), 1)
                    self.assertEqual(window.family_table.item(0, 1).text(), "Игрок 09")
                search.clear()
                window.family_sort.setCurrentIndex(window.family_sort.findData("static"))
                self.assertEqual(window.family_table.item(0, 2).text(), "91")
                window.family_role.setCurrentIndex(window.family_role.findData("102"))
                self.assertEqual(window.family_table.rowCount(), 1)
                window.open_family_member(0)
                self.assertEqual(window.profile_key, (100, 1009))
                self.assertTrue(any("Нет данных Discord" in widget.text()
                                    for widget in window.findChildren(QLabel)))
                window.set_state("Переподключение")
                self.assertEqual(window.profile_key, (100, 1009))
                window.set_state("Подключён")
                window.inventory_retry.stop()
                window.receive_inventory([{"id": 100, "name": "TEST", "available": True,
                                           "channels": [], "voice": [], "roles": [],
                                           "member_joined": {1009: 1700000000}}])
                self.assertEqual(window.profile_joined, 1700000000)
                window.close_profile()
                window.family_role.setCurrentIndex(0)
                window.family_status.setCurrentIndex(window.family_status.findData("Без роли"))
                self.assertEqual(window.family_table.rowCount(), 1)
                self.assertEqual(window.family_table.item(0, 1).text(), "Игрок 00")
                area = window.stack.currentWidget().findChild(QScrollArea)
                self.assertEqual(area.horizontalScrollBar().maximum(), 0)
                self.assertEqual(len(Store(path).directory(100)), 10)
            finally:
                window.close()
                app.processEvents()
