import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from majestic.bot import FamilyBot
from majestic.desktop_actions import DesktopActions
from majestic.store import Store
from majestic.test_profile import TestProfile, database_guilds, read_test_profile


class StageOneTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "isolated.sqlite3")

    def test_test_profile_refuses_unexpected_bot_or_guild_before_gateway(self):
        async def run():
            profile = read_test_profile(["--test-guild", "10", "--test-bot", "20"])
            gateway = AsyncMock()
            async def guilds(*, limit):
                for guild_id in (10, 11):
                    yield SimpleNamespace(id=guild_id)
            bot = SimpleNamespace(login=AsyncMock(), connect=gateway, user=SimpleNamespace(id=21),
                                  fetch_guilds=guilds)
            with self.assertRaisesRegex(ValueError, "другому боту"):
                await profile.connect(bot, "fixture", reconnect=True)
            bot.user.id = 20
            with self.assertRaisesRegex(ValueError, "только на указанном"):
                await profile.connect(bot, "fixture", reconnect=True)
            gateway.assert_not_awaited()
            async def allowed(*, limit):
                yield SimpleNamespace(id=10)
            bot.fetch_guilds = allowed
            await profile.connect(bot, "fixture", reconnect=False)
            gateway.assert_awaited_once_with(reconnect=False)
            async with FamilyBot(self.store, test_guild=10) as family:
                self.assertFalse(await family.call("guild_enabled", 11))
                with self.assertRaises(ValueError):
                    await family.require_guild(11)
        asyncio.run(run())

    def test_database_membership_check_does_not_write(self):
        profile = TestProfile(10, 20)
        self.store.update_settings(11, zone="UTC")
        before = self.store.path.read_bytes()
        self.assertEqual(database_guilds(self.store.path), {11})
        with self.assertRaises(ValueError):
            profile.check_database(self.store.path)
        self.assertEqual(self.store.path.read_bytes(), before)

    def test_roster_filters_non_family_other_server_and_departed(self):
        for guild in (10, 11):
            self.store.update_settings(guild, family_roles=[90])
        def profile(member, role):
            return member, str(member), str(member), "", {role: ["роль", "#123456"]}, str(member), ""
        self.store.update_directory(10, [(1, "Семья", "", "", False, True),
                                         (3, "Без роли", "", "", False, True)],
                                    profiles=[profile(1, 90), profile(2, 90), profile(3, 91)])
        self.store.update_directory(11, [(4, "Другой сервер", "", "", False, True)],
                                    profiles=[profile(4, 90)])
        self.store.update_settings(10, finance={"exclude_users": [2, 3]})
        self.assertEqual([row["member"] for row in self.store.payout_candidates(10)], [1])
        self.store.update_directory(10, [], replace=False, departed=[1])
        self.assertEqual(self.store.payout_candidates(10), [])
        self.assertEqual(self.store.settings(10)["finance"]["exclude_users"], [2, 3])

    def test_save_without_publish_and_failed_publish_without_write(self):
        async def run():
            async with FamilyBot(self.store) as bot:
                actions = DesktopActions()
                actions.bot = bot
                guild = SimpleNamespace(id=10)
                settings = {"channel": 100, "exclude_users": [9]}
                with patch.object(actions, "resolve_guild", return_value=guild), patch.object(
                        actions, "operator", new=AsyncMock(return_value=(SimpleNamespace(id=1), 3))), patch.object(
                        actions, "check_service", new=AsyncMock()), patch(
                        "majestic.service_discord.install_panel", new=AsyncMock(side_effect=OSError("offline"))) as install:
                    await actions.configure_service(10, "finance", settings, expected={})
                    install.assert_not_awaited()
                    with self.assertRaisesRegex(ValueError, "Настройки изменились"):
                        await actions.configure_service(10, "finance", {"channel": 101}, expected={})
                    with self.assertRaisesRegex(ValueError, "Сохраните настройки"):
                        await actions.publish_service(10, "finance", expected={"channel": 101})
                    with self.assertRaisesRegex(ValueError, "/финансы"):
                        await actions.publish_service(10, "finance", expected=settings)
                    install.assert_not_awaited()
                    self.assertEqual(self.store.settings(10)["finance"], settings)
                    self.assertEqual(len(self.store.audit(10)), 1)
        asyncio.run(run())

    def test_missing_role_error_identifies_field_and_uses_fresh_roles(self):
        async def run():
            role = SimpleNamespace(id=7, name="Recruiter", is_default=lambda: False)
            guild = SimpleNamespace(fetch_roles=AsyncMock(return_value=[]), get_role=Mock(return_value=role))
            handler = DesktopActions()
            with self.assertRaisesRegex(ValueError, "Рекрутеры · Recruiter .* отсутствует"):
                await handler.validate_service_roles(guild, "recruitment", {"recruiter_roles": [7]})
            guild.fetch_roles.return_value = [role]
            guild.get_role.return_value = None
            await handler.validate_service_roles(guild, "recruitment", {"recruiter_roles": [7]})
        asyncio.run(run())
