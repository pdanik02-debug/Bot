"""Populate an actual RC.2 database and verify it through both versions."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

CURRENT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(CURRENT))
from majestic.store import Store

FIXTURE="""
from datetime import datetime,timezone
import json,sys,time
from pathlib import Path
from majestic.family_features import QUESTIONS
from majestic.store import Store
db=Store(Path(sys.argv[1]))
db.update_settings(100,zone="UTC",capt_rate=18000)
db.update_directory(100,[],profiles=[(1,"TEST","40233","",{},"TEST","")])
now=int(time.time())
event=db.create(guild=100,channel=101,organizer=1,role=0,title="RC2",description="История",starts=now+60,
                place="",kind="Капт",mandatory=False,emergency=False,members=[(1,"TEST")],event_type="capt")
db.signup(event,1,"TEST",[])
db.checkin(event,1,now=now+60)
db.finish_capt(100,event,1,"win")
for action in ("submit","approve"):
    db.capt_change(100,event,1,action,expected=db.capt_detail(100,event)["revision"],member=1,value=3)
day=datetime.now(timezone.utc).date().isoformat()
preview=db.capt_preview(100,day,[event])
draft=db.capt_sheet_action(100,1,"draft",day=day,events=[event],digest=preview["digest"])
for action in ("approve","export","pay"):
    db.capt_sheet_action(100,1,action,sheet=draft["id"],reason="TEST")
db.recruitment_draft(100,7,QUESTIONS,{"nick":"TEST"})
print(json.dumps({"event":event,"sheet":draft["id"],"text":preview["text"],"day":day}))
"""


def check(base, root):
    path=root/"from-rc2.sqlite3"
    old=json.loads(subprocess.check_output([sys.executable,"-c",FIXTURE,str(path)],cwd=base,
        env=os.environ|{"PYTHONPATH":str(base)},text=True))
    for _ in range(2):
        new=Store(path)
        assert new.settings(100)["capt_rate"]==18000
        assert new.settings(100)["capt_damage_rate"]==5000
        assert new.recruitment_draft(100,7)[1]=={"nick":"TEST"}
        result=new.capt_detail(100,old["event"])
        assert result["damage_rate"] is None and result["players"][0]["damage"] is None
        assert result["players"][0]["amount"]==54000
        assert new.capt_sheet(100,old["sheet"])["file_text"]==old["text"]
        assert new.capt_sheet(100,old["sheet"])["state"]=="paid"
        with new.db() as db:
            assert db.execute("PRAGMA user_version").fetchone()[0]==19
            assert db.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
            assert not db.execute("PRAGMA foreign_key_check").fetchone()
    backup,=root.glob("*.pre-4.1-rc3-*.sqlite3")
    with new.db() as db:
        assert db.execute("SELECT COUNT(*) FROM rc3_capt_damage").fetchone()[0]==0
    with closing(sqlite3.connect(backup.resolve().as_uri()+"?mode=ro",uri=True)) as old_db:
        assert not old_db.execute("SELECT 1 FROM sqlite_master WHERE name='rc3_capt_policy'").fetchone()
    return {"base":"v4.1.0-rc.2","schema":19,"backup_before_extension":True,
            "repeat_startup":True,"paid_snapshot_preserved":True,"legacy_damage_unknown":True}


if __name__=="__main__":
    with TemporaryDirectory() as folder:
        print(json.dumps(check(Path(sys.argv[1]).resolve(),Path(folder)),indent=2))
