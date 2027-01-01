"""Local SQLite integration with no network, secrets or existing profile."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

from majestic.app import migrate_data_directory
from majestic.store import Store


class OwnerAudit(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(prefix="Тест владельца ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.old = self.root / "MajesticFamilyControl"
        self.new = self.root / "CramerHelper"
        self.old.mkdir()
        self.live = self.new / "majestic.sqlite3"

    def test_migration_does_not_overwrite_parallel_start(self):
        original = self.old / self.live.name
        sqlite3.connect(original).close()
        connect = sqlite3.connect

        def concurrent_start(path, *args, **kwargs):
            connection = connect(path, *args, **kwargs)
            if isinstance(path, Path) and path.parent.parent == self.new:
                with closing(connect(self.live)) as other:
                    other.execute("PRAGMA user_version=42")
            return connection

        with patch("sqlite3.connect", concurrent_start):
            migrate_data_directory(self.new)
        with closing(connect(self.live)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 42)

    def test_migration_preserves_existing_backup(self):
        sqlite3.connect(self.old / self.live.name).close()
        for base, data in ((self.old,b"old"),(self.new,b"new")):
            (base/"backups").mkdir(parents=True)
            (base/"backups"/"daily.sqlite").write_bytes(data)
        migrate_data_directory(self.new)
        self.assertEqual((self.new/"backups"/"daily.sqlite").read_bytes(), b"new")
        self.assertIn(b"old",[p.read_bytes() for p in (self.new/"backups").rglob("daily.sqlite")])

    def test_concurrent_payment_and_restart(self):
        store = Store(self.root/"платёж.sqlite")
        store.update_settings(100, zone="UTC", family_roles=[90])
        store.update_directory(100,[(7,"A","Family","",False,True)],
                               profiles=[(7,"A","12345","",{90:["Family",""]},"A","")])
        args = dict(amount=300000,percent=100,comment="Выплата",members=[7])
        digest = store.payout_preview(100, **args)["digest"]
        gate = Barrier(4, timeout=15)

        def export(_):
            gate.wait()
            return store.payout_action(100,7,"quick_export",operation="c"*32,
                                       digest=digest,parameters=args)["id"]

        def pay(number):
            gate.wait()
            try:
                return store.payout_action(100,7,"pay",number=number)["state"]
            except ValueError:
                return "blocked"

        with ThreadPoolExecutor(4) as pool:
            numbers = list(pool.map(export, range(4)))
            self.assertEqual(len(set(numbers)),1)
            self.assertCountEqual(pool.map(pay,numbers),["paid"]+["blocked"]*3)
        store.backup(self.root/"копия.sqlite")
        for path in (store.path,self.root/"копия.sqlite"):
            reopened = Store(path)
            self.assertEqual(len(reopened.payout_history(100)),1)
            self.assertEqual(reopened.payout_record(100,numbers[0])["state"],"paid")
            self.assertFalse(reopened.payout_history(101))
            with reopened.db() as db:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
                self.assertIsNone(db.execute("PRAGMA foreign_key_check").fetchone())
