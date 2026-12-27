"""Serve the actual HTTPS application from an isolated candidate installation."""
from pathlib import Path
import ssl
from aiohttp import web
from majestic.server import Server
from majestic.store import Store

root = Path("/opt/cramer-rc13-lab")
tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
tls.load_cert_chain(root / "test.crt", root / "test.key")
secret = (root / "test-owner").read_text()
web.run_app(Server(Store(root / "state/main.sqlite3"), secret).app(), host="127.0.0.1",
            port=18443, ssl_context=tls, print=None, access_log=None)
