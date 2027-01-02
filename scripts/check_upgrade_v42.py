"""Isolated Linux 4.1 -> packaged 4.2 -> 4.1 rehearsal, no system services or network peers."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

OLD = "v4.1.0-rc.13.1"
NEW = "v4.2.0-rc.13.1"


def require(value, message):
    if not value:
        raise RuntimeError(message)


def worker(code, db, phase):
    sys.path.insert(0, str(code))
    from majestic.server_api import VERSION, PROTOCOL
    from majestic.store import Store
    from scripts.check_staging_rc13 import check_https
    import asyncio
    require("v" + VERSION == code.resolve().name and PROTOCOL == 1, "API version")
    store = Store(db)
    if phase == "seed":
        store.update_settings(101, channels={"public": 654}, family_roles=[111], capt_rate=173)
        store.save_leave_policy(101, 100, {"maximum":17})
        store.update_directory(101,[(20,"Тест","Family","",False,True)],
                               profiles=[(20,"Тест","12345","",{111:["Family",""]},"Тест","")])
        args=dict(amount=300000,percent=100,comment="Выплата",members=[20])
        digest=store.payout_preview(101,**args)["digest"]
        payout=store.payout_action(101,100,"quick_export",operation="c"*32,digest=digest,parameters=args)
        store.payout_action(101,100,"pay",number=payout["id"])
        from datetime import date
        day=date.today().isoformat()
        store.leave_submit(101,20,day,day,"Отпуск")
    require(len(store.leave_rows(101,20))==1 and sum(item["paid"] for item in
            store.personal_finances(101,20))==1, "leave or paid ledger changed")
    require(store.settings(101)["capt_rate"] == 173 and store.leave_policy(101)["maximum"] == 17,
            "legacy settings")
    if phase == "write":
        from majestic.member_notes import member_note
        member_note(store,101,20,100,text="Заметка",expected={"text":"","version":0})
        store.request_create(101,"discipline",20,999,"Тест обращения")
    if phase == "restart":
        from majestic.member_notes import member_note
        require(member_note(store,101,20,100)["text"] == "Заметка", "note lost")
        with store.db() as conn:
            require(conn.execute("SELECT body FROM private_requests").fetchall()[0][0]=="Тест обращения",
                    "request lost")
    with TemporaryDirectory() as tls:
        asyncio.run(check_https(Path(tls), store))


def rows(path):
    with closing(sqlite3.connect(path)) as db:
        require(db.execute("PRAGMA integrity_check").fetchall()==[("ok",)], "SQLite integrity")
        require(db.execute("PRAGMA user_version").fetchone()==(19,), "schema")
        return {name:sorted(db.execute('SELECT * FROM "' + name.replace('"','""') + '"'),key=repr)
                for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def main(root, package):
    sys.path.insert(0, str(package))
    from scripts.manager_helper import Manager, KnownError
    from scripts.server_backup import restore_bundle
    m = Manager(root,root/"state",root/"config",root/"manager")
    for folder in (m.releases,m.state,m.config):
        folder.mkdir()
    old,new = m.releases/OLD, m.releases/NEW
    old.mkdir()
    archive=subprocess.check_output(["git","archive","0902ae15988a8ba6b1d9a45a5c25c970692dc000",
                                     "majestic","scripts"])
    subprocess.run(["tar","xf","-","-C",old],input=archive,check=True)
    import shutil
    shutil.copytree(package,new)
    for folder in (old,new):
        # Local fixture for the manager's already staged release directories.
        (folder/".cramer-manager.json").write_text(json.dumps(dict(tag=folder.name,staging="PASS",schema=19)))
    m.current.symlink_to(old)
    (m.config/"manager-enable-switch").touch()
    for name in ("attachments","design-images"):
        (m.state/name).mkdir()
        (m.state/name/"пример").write_bytes(name.encode())

    def run(phase):
        subprocess.run([sys.executable,"-I",Path(__file__).resolve(),m.current,m.database,phase],check=True)
    with closing(sqlite3.connect(m.database)) as db:
        db.executescript((old/"scripts/staging_rc12_fixture.sql").read_text())
    run("seed")
    original=rows(m.database)
    first=m.backup()
    require(first["generation"]==8,"source generation")
    m.service_state=Mock(return_value="active")
    m.service=Mock()
    m.service_access=Mock()
    def health(tag,schema):
        require(m.active()==tag and schema==19,"active link")
        run("health")
    m.wait_health=health
    def switch(mode, target):
        plan=m.plan(target,first["file"],mode)
        return getattr(m,mode)(plan["receipt"],target)
    user=Mock(pw_uid=os.getuid(),pw_gid=os.getgid())
    with patch("pwd.getpwnam",return_value=user):
        switch("activate",NEW)
        require(rows(m.database)==original,"legacy table contents changed")
        run("write")
        run("restart")
        after=rows(m.database)
        copy=m.backup()
        restored=restore_bundle(m.backup_path(copy["file"]),root/"restored")
        require(rows(restored/"database.sqlite3")==after,"post-upgrade restore")
        (m.state/"attachments/пример").write_bytes(b"changed")
        switch("rollback",OLD)
        require(rows(m.database)==original,"rollback changed data")
        for name in ("attachments","design-images"):
            require((m.state/name/"пример").read_bytes()==name.encode(),"missing asset")
        def fail_once(tag,schema):
            if tag==NEW:
                run("write")
                raise KnownError("simulated failure")
            health(tag,schema)
        m.wait_health=fail_once
        try:
            switch("activate",NEW)
        except KnownError as error:
            require("Восстановлена версия" in str(error),str(error))
        else:
            raise RuntimeError("missing automatic rollback")
        require(m.active()==OLD and rows(m.database)==original,"automatic rollback")
    print(json.dumps(dict(source=OLD,candidate=NEW,tables=len(original),rows=sum(map(len,original.values())),
                          schema=19,https=True,restore=True,rollback=True,automatic_rollback=True,
                          service_control="mock",gateway=False)))


if __name__=="__main__":
    if len(sys.argv)==4:
        worker(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
    else:
        with TemporaryDirectory() as temp:
            main(Path(temp), Path(sys.argv[1]).resolve())
