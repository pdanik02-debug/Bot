"""Offline staging contract for RC13: synthetic RC12 upgrade, restore and HTTPS."""
import asyncio
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import secrets
import sqlite3
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aiohttp import ClientSession, ClientTimeout, web

from majestic.server import Server
from majestic.server_api import VERSION
from majestic.store import Store
from scripts.server_backup import bundle, restore_bundle, validate

FIXTURE = Path(__file__).with_name("staging_rc12_fixture.sql")
GUILD = 101
CHECKS = frozenset({"rc12_migration", "backup_restore", "rc12_restore", "local_https"})


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def check_database(root):
    source = root / "synthetic-rc12.sqlite3"
    with closing(sqlite3.connect(source)) as db:
        db.executescript(FIXTURE.read_text(encoding="utf-8"))
        old_schema = db.execute("PRAGMA user_version").fetchone()[0]
        require(not db.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'rc13_%'").fetchone(),
                "Fixture is not RC12")
    require(validate(source) == old_schema == 19, "Invalid RC12 database")
    attachments = root / "attachments"
    attachments.mkdir()
    (attachments / "sample.txt").write_bytes(b"synthetic attachment")
    pre_migration = bundle(source, root / "before")

    store = Store(source)
    require(store.settings(GUILD)["channels"]["public"] == 654, "RC12 settings were not preserved")
    with store.db() as db:
        for table in ("rc13_leave", "rc13_voice_log", "rc13_custom_panels", "rc13_promotion_proof"):
            require(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone(),
                    f"Missing migrated table: {table}")
    store.save_leave_policy(GUILD, 10, {"approval": False})
    today = datetime.now(timezone.utc).date().isoformat()
    leave_id = store.leave_submit(GUILD, 20, today, today, "Synthetic leave")
    reopened = Store(source)
    require(reopened.leave_rows(GUILD, 20)[0]["id"] == leave_id, "Reopening lost RC13 data")
    schema = validate(source)

    post = restore_bundle(bundle(source, root / "after"), root / "restored-rc13")
    require((post / "attachments/sample.txt").read_bytes() == b"synthetic attachment", "Attachment was lost")
    restored = Store(post / "database.sqlite3")
    require(restored.leave_rows(GUILD, 20)[0]["id"] == leave_id, "Restored RC13 data did not match")
    require(validate(restored.path) == schema, "Restored RC13 schema did not match")
    pre = restore_bundle(pre_migration, root / "restored-rc12")
    require(validate(pre / "database.sqlite3") == old_schema, "Restored RC12 schema did not match")
    with closing(sqlite3.connect(pre / "database.sqlite3")) as db:
        require(not db.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'rc13_%'").fetchone(),
                "Pre-migration backup was modified")
        original = json.loads(db.execute("SELECT data FROM settings WHERE guild=?", (GUILD,)).fetchone()[0])
        require(original["channels"]["public"] == 654, "Restored RC12 settings did not match")
    require((pre / "attachments/sample.txt").read_bytes() == b"synthetic attachment", "RC12 attachment was lost")
    return restored, schema


async def check_https(root, store):
    cert, key = root / "localhost.pem", root / "localhost.key"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
                    "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
    secret = secrets.token_hex(32)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    runner = web.AppRunner(Server(store, secret).app(), access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0, ssl_context=context).start()
        endpoint = f"https://localhost:{runner.addresses[0][1]}/v1/health"
        trust = ssl.create_default_context(cafile=str(cert))
        async with ClientSession(timeout=ClientTimeout(total=5)) as client:
            async with client.get(endpoint, ssl=trust) as denied:
                require(denied.status == 401, "Unauthenticated HTTPS was accepted")
            async with client.get(endpoint, ssl=trust, headers={"Authorization": f"Bearer {secret}"}) as response:
                from majestic.server_api import unpack
                require(response.status == 200, "Authenticated HTTPS did not respond")
                health = unpack(await response.json())
                require(health["version"] == VERSION and any(item["id"] == GUILD for item in health["guilds"]),
                        "HTTPS returned the wrong version or restored guild")
    finally:
        await runner.cleanup()


def main():
    with TemporaryDirectory(prefix="cramer-rc13-stage-") as directory:
        root = Path(directory)
        store, schema = check_database(root)
        asyncio.run(check_https(root, store))
        print(json.dumps({"version": VERSION, "schema": schema, "contract": "rc13-staging-v1",
                          "checks": sorted(CHECKS), "discord_gateway_connected": False}))


if __name__ == "__main__":
    main()
