import asyncio
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from aiohttp.test_utils import TestClient, TestServer

from majestic.server import Server, token_lock
from majestic.server_api import PROTOCOL, ServerConnection, pack, unpack
from majestic.store import Store
from majestic.test_profile import TestProfile
from scripts.server_backup import snapshot


class ServerModeTests(unittest.TestCase):
    def test_owner_version_scope_and_remote_action(self):
        async def run(path):
            store = Store(path)
            store.update_settings(100, family_roles=[101])
            server = Server(store, "a" * 64, TestProfile(100, 200))
            server.bot = object()
            server.refresh_members = AsyncMock(return_value=(4, 2))
            headers = {"Authorization": "Bearer " + "a" * 64}
            async with TestClient(TestServer(server.app())) as connection:
                self.assertEqual((await connection.get("/v1/health")).status, 401)
                response = await connection.get("/v1/health", headers=headers)
                self.assertEqual(unpack(await response.json())["protocol"], PROTOCOL)

                async def rpc(kind, method, args=(), kwargs=None, version=PROTOCOL):
                    response = await connection.post("/v1/rpc", headers=headers,
                        json=pack([version, kind, method, args, kwargs or {}]))
                    return response.status, unpack(await response.json())

                self.assertEqual((await rpc("read", "guild_ids"))[1], [100])
                self.assertEqual((await rpc("read", "db"))[0], 409)
                self.assertEqual((await rpc("write", "restore", ["/etc/passwd"]))[0], 409)
                self.assertEqual((await rpc("write", "update_settings", [101], {"zone": "UTC"}))[0], 409)
                self.assertEqual((await rpc("read", "guild_ids", version=2))[0], 409)
                self.assertEqual((await rpc("discord", "refresh_members", [100]))[1], [4, 2])
                server.refresh_members.assert_awaited_once_with(100)

        with tempfile.TemporaryDirectory() as folder:
            asyncio.run(run(Path(folder)/"test.sqlite3"))

    def test_snapshot_reopens_and_preserves_scope_after_service_recreation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root/"test.sqlite3"
            store = Store(path)
            store.update_settings(100, family_roles=[101], zone="Asia/Jerusalem")
            backup = snapshot(path, root/"backups")
            copied = root/"recovered.sqlite3"
            shutil.copyfile(backup, copied)
            self.assertEqual(Server(Store(copied), "a"*64).store.settings(100)["zone"], "Asia/Jerusalem")
            TestProfile(100, 200).check_database(copied)
            with self.assertRaises(ValueError):
                TestProfile(101, 200).check_database(copied)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux file lock")
    def test_same_token_cannot_take_same_host_lock_twice(self):
        with tempfile.TemporaryDirectory() as folder, token_lock(Path(folder), "mock"):
            with self.assertRaises(SystemExit), token_lock(Path(folder), "mock"):
                self.fail("Duplicate boot accepted")
        with self.assertRaises(ValueError):
            ServerConnection("http://example.org", "dummy")
        with self.assertRaises(ValueError):
            ServerConnection("https://example.org@elsewhere.org", "dummy")
