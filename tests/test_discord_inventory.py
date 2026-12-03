import asyncio
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, patch

import discord
from PySide6.QtCore import QThread

from majestic.app import BotThread, migrate_data_directory
from majestic.store import Store


def guild_payload(identifier, name):
    return {
        "id": str(identifier), "name": name, "owner_id": "80", "member_count": 3,
        "roles": [{"id": str(key), "name": role, "permissions": "84992", "position": i}
                  for i, (key, role) in enumerate(((identifier, "@everyone"), (identifier+1, "Семья"),
                                                 (identifier+2, "Коллер"), (identifier+3, "Руководство")))],
        "channels": [{"id": str(identifier+10), "type": 0, "name": "объявления", "position": 0},
                     {"id": str(identifier+11), "type": 2, "name": "Голос", "position": 1, "bitrate": 64000, "user_limit": 0}],
        "members": [{"user": {"id": str(key), "username": username, "bot": is_bot, "discriminator": "0",
                              "avatar": None, "global_name": None},
                     "roles": list(map(str, roles)), "flags": 0}
                    for key, username, is_bot, roles in ((91, "Бот", True, []),
                      (92, f"Коллер {name}", False, [identifier+1, identifier+2]),
                      (93, f"Игрок {name}", False, [identifier+1]))],
    }


class Gateway:
    def __init__(self, store, payloads):
        client = discord.Client(intents=discord.Intents(guilds=True, members=True))
        client._connection.user = Obj(id=91)
        self.guilds = [discord.Guild(data=payload, state=client._connection) for payload in payloads]
        self.store = store
        self.intents = client.intents
        self.ready = True

    def is_ready(self):
        return self.ready

    async def call(self, method, *args, **kwargs):
        return await asyncio.to_thread(getattr(self.store, method), *args, **kwargs)


class InventoryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = Store(self.root / "test.sqlite3")
        self.worker = BotThread(self.store, None)
        self.worker.bot = Gateway(self.store, [guild_payload(100, "Первый Discord"), guild_payload(200, "Второй Discord")])
        self.settings = {"channels": {"public":110, "voice":111}, "family_roles":[101,103],
                         "access":{"caller":[102,103], "lead":[102,103], "admin":[101,103]},
                         "organizer_role":102}
        self.store.update_settings(100, **self.settings)

    def test_ready_gateway_returns_real_discord_objects_and_syncs_players(self):
        items = asyncio.run(self.worker.inventory())
        self.assertEqual([(row["id"],row["name"]) for row in items], [(100,"Первый Discord"),(200,"Второй Discord")])
        self.assertEqual(items[0]["channels"][0][:2], (110,"объявления"))
        self.assertEqual(items[0]["voice"], [(111,"Голос")])
        self.assertEqual(items[0]["roles"], [(101,"Семья"),(102,"Коллер"),(103,"Руководство")])
        self.assertEqual({row["member"] for row in self.store.directory(100)}, {92,93})
        self.assertEqual([row["member"] for row in self.store.directory(100, callers=True)], [92])
        self.assertEqual(self.store.guild_info()[100]["name"], "Первый Discord")

    def test_unready_and_partial_gateway_failures_preserve_settings_and_members(self):
        asyncio.run(self.worker.inventory())
        self.worker.bot.ready = False
        with self.assertRaisesRegex(ValueError, "подключается"):
            asyncio.run(self.worker.inventory())
        self.worker.bot.ready = True
        with patch.object(self.worker, "sync_directory", AsyncMock(side_effect=TimeoutError("не для журнала"))):
            with self.assertLogs("majestic.app", level="ERROR") as captured:
                items = asyncio.run(self.worker.inventory())
        self.assertIn("Traceback", captured.output[0])
        self.assertNotIn("не для журнала", captured.output[0])
        self.assertTrue(all(row["channels"] and row["warning"] for row in items))
        self.assertEqual({row["member"] for row in self.store.directory(100)}, {92,93})
        for key, value in self.settings.items():
            self.assertEqual(Store(self.store.path).settings(100)[key], value)

    def test_garpi_path_and_multiple_saved_roles(self):
        source = self.root / "MajesticFamilyControl"
        source.mkdir()
        old = Store(source / "majestic.sqlite3")
        old.update_settings(100, **self.settings)
        with old.db() as db:
            db.execute("PRAGMA user_version=4")
        destination = self.root / "CramerHelper"
        migrate_data_directory(destination)
        migrated = Store(destination / "majestic.sqlite3")
        for key, value in self.settings.items():
            self.assertEqual(migrated.settings(100)[key], value)
        self.assertEqual(len(list(destination.glob("*.pre-2.2-*.sqlite3"))), 1)

    def test_qt_to_async_to_gateway_switch_and_refresh(self):
        os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
        import threading
        from PySide6.QtWidgets import QApplication, QPushButton
        from majestic.ui import GarpiWindow

        app = QApplication.instance() or QApplication([])
        window = GarpiWindow(self.store, self.root, smoke=True)
        window.timer.stop()
        self.worker.loop = asyncio.new_event_loop()
        thread = threading.Thread(target=self.worker.loop.run_forever)
        thread.start()
        window.worker = self.worker
        self.addCleanup(self.worker.loop.close)
        self.addCleanup(thread.join)
        self.addCleanup(self.worker.loop.call_soon_threadsafe, self.worker.loop.stop)

        def wait_for(predicate):
            deadline = time.monotonic()+6
            while not predicate() and time.monotonic()<deadline:
                app.processEvents()
                time.sleep(.015)
            self.assertTrue(predicate())

        window.go("Каналы и права")
        self.assertEqual(window.channels["public"].currentData(), 110)
        # Occupy the Qt job slot; the automatic refresh must be retried.
        window.submit(lambda: time.sleep(.4))
        window.set_state("Подключён")
        wait_for(lambda: bool(window.inventory) and window.job is None)
        self.assertEqual(window.server.itemText(window.server.findData(100)), "Первый Discord")
        self.assertEqual(window.channels["public"].currentData(), 110)
        self.assertEqual(window.checked_roles(window.role_pickers["family"]), [101,103])
        self.assertEqual(set(window.checked_roles(window.role_pickers["caller"])), {102,103})
        self.assertEqual(set(window.checked_roles(window.role_pickers["lead"])), {102,103})
        self.assertEqual(set(window.checked_roles(window.role_pickers["admin"])), {101,103})

        window.server.setCurrentIndex(window.server.findData(200))
        wait_for(lambda: window.job is None)
        self.assertGreaterEqual(window.channels["public"].findData(210), 0)
        self.assertEqual(window.channels["public"].findData(110), -1)
        self.worker.bot.guilds[1].name = "Второй переименован"
        self.assertTrue(window.channel_retry.isHidden())
        window.load_inventory()
        wait_for(lambda: window.server.currentText() == "Второй переименован" and window.job is None)
        self.worker.bot.ready = False
        window.load_inventory()
        wait_for(lambda: "подключается" in window.channel_note.text() and window.job is None)
        self.assertEqual(window.server.currentText(), "Второй переименован")
        self.assertFalse(window.channel_retry.isHidden())
        self.worker.bot.ready = True
        window.channel_retry.click()
        wait_for(lambda: window.channel_retry.isHidden() and window.job is None)
        self.assertEqual(self.store.settings(100)["channels"], self.settings["channels"])
        self.assertEqual(QThread.currentThread(), app.thread())
        window.inventory_retry.stop()
        window.worker = None
        window.hide()
