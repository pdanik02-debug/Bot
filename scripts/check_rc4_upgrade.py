"""Exercise RC3 migration and the pre-upgrade recovery copy using real RC3 source."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from majestic.store import Store
from scripts.check_rc3_upgrade import FIXTURE

INSPECT="""
from pathlib import Path
import json,sys
from majestic.store import Store
store=Store(Path(sys.argv[1]))
item=store.capt_sheet(100,int(sys.argv[2]))
print(json.dumps(dict(state=item['state'],text=item['file_text'])))
"""


def check(base,root):
    path=root/"legacy.sqlite3"
    settings=os.environ|{"PYTHONPATH":str(base)}
    old=json.loads(subprocess.check_output([sys.executable,"-c",FIXTURE,str(path)],cwd=base,env=settings,text=True))
    for _ in range(2):
        store=Store(path)
        db_item=store.capt_sheet(100,old["sheet"])
        assert db_item["state"]=="paid" and db_item["file_text"]==old["text"]
        with store.db() as db:
            assert db.execute("PRAGMA user_version").fetchone()[0]==19
            assert db.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
            assert not db.execute("PRAGMA foreign_key_check").fetchone()
    backup,=root.glob("*.pre-4.1-rc4-*.sqlite3")
    with closing(sqlite3.connect(backup.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='rc4_settlements'").fetchone()
    restored=root/"restored.sqlite3"
    with closing(sqlite3.connect(backup)) as source,closing(sqlite3.connect(restored)) as copy:
        source.backup(copy)
    rollback=json.loads(subprocess.check_output([sys.executable,"-c",INSPECT,str(restored),str(old["sheet"])],
                                               cwd=base,env=settings,text=True))
    assert rollback==dict(state="paid",text=old["text"])
    return {"base":"v4.1.0-rc.3","schema":19,"pre_upgrade_backup":True,"paid_unchanged":True,"rc3_restore":True}


if __name__=="__main__":
    with TemporaryDirectory() as folder:
        print(json.dumps(check(Path(sys.argv[1]).resolve(),Path(folder)),indent=2))
