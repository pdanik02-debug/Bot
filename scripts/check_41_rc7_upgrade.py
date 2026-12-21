"""Check restoration and TLS compatibility using source from an earlier release."""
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
from majestic.server_api import VERSION
from majestic.store import Store
from scripts.check_rc5_upgrade import RC4 as SEED
from scripts.server_backup import bundle, restore_bundle, validate

OLD_CLIENT = '''
import json, ssl,sys
from majestic.server_api import ServerConnection, VERSION
url,key,certificate,source_version,target_version=sys.argv[1:]
client=ServerConnection(url,key)
client._context=ssl.create_default_context(cafile=certificate)
assert VERSION==source_version
assert client.health()["version"]==target_version
assert client.call("read","event",1,100)["state"]=="completed"
assert client.call("read","event_scope",1)
assert client.call("read","capt_blocking_sheets",100,[1])==[]
settings=client.call("read","settings",100)["recruitment"]
assert settings["review"]==111
client.call("write","update_settings",100,recruitment=settings|{"description":"Previous desktop fixture"})
assert client.call("read","recruitment_rows",100)[0]["status"]=="pending"
assert client.call("read","settlement",100,1)["state"]=="paid"
with open(certificate,encoding="utf-8") as stream:
    assert "BEGIN CERTIFICATE" in stream.read()
print(json.dumps({"previous_windows_https_protocol":"PASS"}))
'''


async def check(source,folder,source_version):
    database=folder/"live.sqlite3"
    env=os.environ|{"PYTHONPATH":str(source)}
    def old(code,*args):
        return subprocess.check_output([sys.executable,"-c",code,*map(str,args)],cwd=source,env=env,text=True)

    seed=SEED
    if source_version in ("4.1.0-rc.9","4.1.0-rc.10","4.1.0-rc.11"):
        seed=seed.replace('db.recruitment_submit(100,2,b"guest-photo","photo.png")',
                         'number=db.recruitment_submit(100,2)\n    with db.db() as conn: '
                         'conn.execute("UPDATE recruitment SET photo=?,filename=? WHERE id=?",'
                         '(b"guest-photo","photo.png",number))')
    old(seed,database)
    original=json.loads(old(seed,database,"inspect"))
    routes={}
    if source_version in ("4.1.0-rc.7","4.1.0-rc.8","4.1.0-rc.9","4.1.0-rc.10","4.1.0-rc.11"):
        routes={"membership_log":112,"recruitment_log":113}
        old("""import sys
from pathlib import Path
from majestic.store import Store
Store(Path(sys.argv[1])).save_discord_routes(100,1,[{},{"public":0,"review":0}],
    {"membership_log":112,"recruitment_log":113},{"public":110,"review":111})
""",database)
    if source_version=="4.1.0-rc.11":
        old("""import sys
from majestic.store import Store
store=Store(sys.argv[1])
store.save_people_config(100,1,"promotion",{"ranks":{str(n):120+n for n in range(1,10)}},0)
store.save_people_config(100,1,"publication",{"destinations":[123,124]},0)
store.people_baseline(100,2,1,121,100_000,1)
""",database)
    fixture=folder/"attachments"/"character.png"
    fixture.parent.mkdir()
    fixture.write_bytes(b"isolated fixture")
    archive=bundle(database,folder/"backups")
    staging=restore_bundle(archive,folder/"staging")
    rollback=restore_bundle(archive,folder/"rollback")
    assert (staging/"attachments"/fixture.name).read_bytes()==fixture.read_bytes()
    assert json.loads(old(seed,rollback/"database.sqlite3","inspect"))==original
    database=staging/"database.sqlite3"
    for _ in range(2):
        store=Store(database)
        assert validate(database)==19
        assert store.event(1)["state"]=="completed" and store.event(2)["state"]=="active"
        assert store.reset_revision()==0 and store.discord_routes(100)==routes
        assert store.recruitment_row(100,1)["photo"].hex()==original["photo"]
        assert store.settings(100)["family_roles"]==original["settings"]
        assert store.settlement(100,1)["snapshot"]["text"]==original["text"]
    if source_version=="4.1.0-rc.10":
        assert store.people_config(100,"promotion")["revision"]==0
        assert not store.people_config(100,"discipline")["enabled"]
        store.save_people_config(100,1,"publication",{"panel":119},0)
        assert Store(database).people_config(100,"publication")["panel"]==119
        assert Store(database).people_config(100,"publication")["revision"]==1
    if source_version=="4.1.0-rc.11":
        catalog=store.rank_catalog(100)
        assert [row["role"] for row in catalog["rows"]]==list(range(121,130))
        assert catalog["initial"]==1
        assert store.people_progress(100,2,{121})["since"]==100_000
        assert store.people_config(100,"publication")["policy"]=="selected"
        assert store.people_config(100,"publication")["destinations"]==[123,124]
        draft={"initial":1,"rows":catalog["rows"]+[dict(name="Новое звание",role=130,application=True,rules=[])]}
        operation="a"*32
        store.prepare_rank_operation(100,1,operation,0,1,draft,[])
        store.finish_rank_operation(100,operation)
        assert Store(database).rank_catalog(100)["rows"][-1]["id"]==10
        old("""import sys
from majestic.store import Store
store=Store(sys.argv[1])
assert store.people_config(100,"promotion")["ranks"]["1"]==121
assert store.people_config(100,"publication")["destinations"]==[123,124]
""",rollback/"database.sqlite3")
    if not routes:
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
        result=json.loads(await asyncio.to_thread(old,OLD_CLIENT,f"https://localhost:{runner.addresses[0][1]}",
                                                  token,cert,source_version,VERSION))
    finally:
        await runner.cleanup()
    assert store.discord_routes(100)=={"membership_log":112,"recruitment_log":113}
    assert store.settings(100)["recruitment"]["description"]=="Previous desktop fixture"
    return result|{"source":source_version,"target":VERSION,"restored_copy":"PASS",
                   "second_start_without_reset":"PASS","schema":19,"sqlite_and_attachments":"PASS",
                   "rollback_with_previous_code":"PASS","discord_routes_survive_previous_client_write":"PASS"}


if __name__=="__main__":
    with TemporaryDirectory() as folder:
        source_version=sys.argv[2] if len(sys.argv)>2 else "4.1.0-rc.6"
        print(json.dumps(asyncio.run(check(Path(sys.argv[1]).resolve(),Path(folder),source_version)),indent=2))
