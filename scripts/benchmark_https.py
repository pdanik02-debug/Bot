"""Controlled loopback HTTPS benchmark. Run with PYTHONPATH pointing to the revision under test."""
import asyncio
from pathlib import Path
import ssl
import subprocess
import tempfile
import time
from unittest.mock import patch
import json
from aiohttp import web
from majestic.server import Server
from majestic.server_api import ServerConnection
from majestic.store import Store

async def main(folder):
    path=Path(folder)
    crt,key=path/"cert",path/"key"
    subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN=localhost",
                    "-addext","subjectAltName=DNS:localhost","-keyout",str(key),"-out",str(crt)],check=True,capture_output=True)
    server=Server(Store(path/"test.sqlite"),"isolated-benchmark")
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(crt,key)
    trust=ssl.create_default_context(cafile=str(crt))
    runner=web.AppRunner(server.app())
    await runner.setup()
    try:
        await web.TCPSite(runner,"127.0.0.1",0,ssl_context=ctx).start()
        def run():
            peer=ServerConnection(f"https://localhost:{runner.addresses[0][1]}",server.secret,loopback=True)
            results=[]
            for i in range(65):
                start=time.perf_counter()
                peer.health()
                if i>=5:
                    results.append((time.perf_counter()-start)*1000)
            from statistics import median
            print(json.dumps(dict(samples=len(results),median=round(median(results),3),p95=round(sorted(results)[56],3))))
        with patch("majestic.server_api.ssl.create_default_context",return_value=trust) as context:
            await asyncio.to_thread(run)
            print("TLS context requests",context.call_count)
    finally:
        await runner.cleanup()

with tempfile.TemporaryDirectory() as folder:
    asyncio.run(main(folder))
