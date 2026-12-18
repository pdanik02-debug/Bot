"""Run the original RC6 code against a restored fixture and the RC7 TLS API."""
import asyncio
import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from aiohttp import web
from majestic.server import Server
from majestic.store import Store
from scripts.check_rc5_upgrade import RC4 as SEED
from scripts.server_backup import bundle, restore_bundle, validate

OLD_CLIENT = '''
import json, ssl,sys
from majestic.server_api import ServerConnection, VERSION
url,key,certificate=sys.argv[1:]
client=ServerConnection(url,key)
client._context=ssl.create_default_context(cafile=certificate)
assert VERSION=="4.1.0-rc.6"
assert client.health()["version"]=="4.1.0-rc.7"
assert client.call("read","event",1,100)["state"]=="completed"
assert client.call("read","event_scope",1)
assert client.call("read","capt_blocking_sheets",100,[1])==[]
settings=client.call("read","settings",100)["recruitment"]
assert settings["review"]==111
client.call("write","update_settings",100,recruitment=settings|{"description":"RC6 desktop fixture"})
assert client.call("read","recruitment_rows",100)[0]["status"]=="pending"
assert client.call("read","settlement",100,1)["state"]=="paid"
with open(sys.argv[-1],encoding="utf-8") as stream:
    assert "BEGIN CERTIFICATE" in stream.read()
print(json.dumps({"rc6_windows_https_protocol":"PASS"}))
'''


async def check(source,folder):
    database=folder/"live.sqlite3"
    env=os.environ|{"PYTHONPATH":str(source)}
    def old(code,*args):
        return subprocess.check_output([sys.executable,"-c",code,*map(str,args)],cwd=source,env=env,text=True)

    old(SEED,database)
    original=json.loads(old(SEED,database,"inspect"))
    fixture=folder/"attachments"/"character.png"
    fixture.parent.mkdir()
    fixture.write_bytes(b"isolated fixture")
    archive=bundle(database,folder/"backups")
    staging=restore_bundle(archive,folder/"staging")
    rollback=restore_bundle(archive,folder/"rollback")
    assert (staging/"attachments"/fixture.name).read_bytes()==fixture.read_bytes()
    assert json.loads(old(SEED,rollback/"database.sqlite3","inspect"))==original
    database=staging/"database.sqlite3"
    for _ in range(2):
        store=Store(database)
        assert validate(database)==19
        assert store.event(1)["state"]=="completed" and store.event(2)["state"]=="active"
        assert store.reset_revision()==0 and not store.discord_routes(100)
        assert store.recruitment_row(100,1)["photo"].hex()==original["photo"]
        assert store.settings(100)["family_roles"]==original["settings"]
        assert store.settlement(100,1)["snapshot"]["text"]==original["text"]
    store.save_discord_routes(100,1,[{},{"public":0,"review":0}],
                             {"membership_log":112,"recruitment_log":113},{"public":110,"review":111})
    cert,key=folder/"tls.pem",folder/"tls.key"
    subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1",
                    "-subj","/CN=localhost","-addext","subjectAltName=DNS:localhost",
                    "-keyout",str(key),"-out",str(cert)],check=True,capture_output=True)
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert,key)
    token=secrets.token_hex(32)
    runner=web.AppRunner(Server(store,token).app(),access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner,"127.0.0.1",0,ssl_context=context).start()
        result=json.loads(await asyncio.to_thread(old,OLD_CLIENT,f"https://localhost:{runner.addresses[0][1]}",token,cert))
    finally:
        await runner.cleanup()
    assert store.discord_routes(100)=={"membership_log":112,"recruitment_log":113}
    assert store.settings(100)["recruitment"]["description"]=="RC6 desktop fixture"
    return result|{"restored_rc6_copy_migrated":"PASS","second_start_without_reset":"PASS","schema":19,
                   "sqlite_and_attachments":"PASS","rollback_with_original_rc6_code":"PASS","discord_routes_survive_rc6_write":"PASS"}


if __name__=="__main__":
    with TemporaryDirectory() as folder:
        print(json.dumps(asyncio.run(check(Path(sys.argv[1]).resolve(),Path(folder))),indent=2))
