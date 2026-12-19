"""Exercise the minimal Linux install over TLS, with no external credentials."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import io
import json
from pathlib import Path
import secrets
import ssl
import sqlite3
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from aiohttp import web
from PIL import Image
from majestic.bot import FamilyBot
from majestic.family_features import QUESTIONS
from majestic.server import Server
from majestic.server_api import ServerConnection, VERSION
from majestic.store import Store
from scripts.server_backup import bundle, restore_bundle


async def check(root):
    path = root/"isolated.sqlite3"
    store = Store(path)
    store.remember_guild(100,"TEST")
    folder = root/"design-images"
    folder.mkdir()
    data = io.BytesIO()
    Image.new("RGB",(16,16),"red").save(data,"PNG")
    answers={q["id"]:"123" if q["type"]=="number" else "TEST" for q in QUESTIONS}
    store.recruitment_draft(100,2,QUESTIONS,answers)
    application=store.recruitment_submit(100,2)
    (folder/"sample.png").write_bytes(data.getvalue())
    restored = restore_bundle(bundle(path,root/"backups"),root/"recovered")
    assert (restored/"design-images"/"sample.png").read_bytes()==data.getvalue()
    recovered=Store(restored/"database.sqlite3")
    assert recovered.guild_info()[100]["name"]=="TEST"
    assert recovered.recruitment_row(100,application)["photo"] is None
    async with FamilyBot(Store(path)) as bot:
        assert "статистика" in {cmd.name for cmd in bot.tree.get_commands()}
    assert not any(name.startswith("PySide6") for name in sys.modules)

    cert,key = root/"localhost.pem",root/"localhost.key"
    subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1",
                    "-subj","/CN=localhost","-addext","subjectAltName=DNS:localhost",
                    "-keyout",str(key),"-out",str(cert)],check=True,capture_output=True)
    secret = secrets.token_hex(32)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert,key)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    test_trust = ssl.create_default_context(cafile=str(cert))
    from unittest.mock import patch
    runner = web.AppRunner(Server(store,secret).app(),access_log=None)
    await runner.setup()
    await web.TCPSite(runner,"127.0.0.1",port=0,ssl_context=context).start()
    port = runner.addresses[0][1]
    url = f"https://localhost:{port}"
    def query(index):
        client = ServerConnection(url,secret,loopback=True)
        started = perf_counter()
        if index%5==0:
            response = client.health()
            assert response["version"]==VERSION and response["guilds"][0]["id"]==100
        else:
            assert client.call("read","capt_day",100,date.today().isoformat())==[[],[]]
        return (perf_counter()-started)*1000
    try:
        with ThreadPoolExecutor(20) as pool, patch("majestic.server_api.ssl.create_default_context",return_value=test_trust):
            loop = asyncio.get_running_loop()
            latencies = sorted(await asyncio.gather(*(loop.run_in_executor(pool,query,i) for i in range(200))))
            try:
                await loop.run_in_executor(pool,ServerConnection(url,"wrong",loopback=True).health)
            except ValueError as error:
                assert "отклонил ключ" in str(error)
            else:
                raise AssertionError("Wrong key accepted")
            try:
                await loop.run_in_executor(pool,ServerConnection(f"https://127.0.0.1:{port}",secret,loopback=True).health)
            except ValueError:
                pass
            else:
                raise AssertionError("Invalid certificate hostname accepted")
    finally:
        await runner.cleanup()
    with sqlite3.connect(path) as database:
        schema=database.execute("PRAGMA user_version").fetchone()[0]
    return {"version":VERSION,"schema":schema,"https_requests":200,"parallel_clients":20,"p50_ms":round(statistics.median(latencies),2),
            "p95_ms":round(latencies[189],2),"max_ms":round(latencies[-1],2),
            "restored_consistent_bundle":True,"application_without_photo":True,
            "wrong_key_rejected":True,"wrong_tls_hostname_rejected":True,"discord_gateway_connected":False}


if __name__=="__main__":
    with TemporaryDirectory() as temporary:
        print(json.dumps(asyncio.run(check(Path(temporary))),indent=2))
