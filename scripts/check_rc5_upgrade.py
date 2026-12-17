"""Verify RC.5 migration and RC.4 rollback using the previous release's code."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from majestic.store import Store

RC4='''
from pathlib import Path
import json,sys,time
from majestic.family_features import QUESTIONS
from majestic.store import Store
db=Store(Path(sys.argv[1]))
if len(sys.argv)>2:
    print(json.dumps(dict(settings=db.settings(100)["family_roles"], state=db.event(1)["state"],
                          photo=db.recruitment_row(100,1)["photo"].hex(),
                          text=db.settlement(100,1)["snapshot"]["text"])))
else:
    db.update_settings(100,zone="UTC",family_roles=[91])
    db.update_directory(100,[(1,"Alice","Family","",0,1)],profiles=[(1,"Alice","423305","",{91:["Family",""]},"Alice | 423305","")])
    event=db.create(guild=100,channel=110,organizer=1,role=0,title="Fixture",description="",starts=int(time.time())+900,
                    place="",kind="Fixture",mandatory=False,emergency=False,members=[],event_type="regular",
                    registration={"capacity":20,"extras":{"rc4_finish_minutes":5}})
    db.signup(event,1,"Alice",[91])
    db.transition(event,"completed")
    db.settlement_export(100,1,event,"a"*32,[1],mode="premium",profit=10000,percent=30)
    db.settlement_action(100,1,1,"pay")
    answers={q["id"]:"7890" if q["type"]=="number" else "Candidate" for q in QUESTIONS}
    db.recruitment_draft(100,2,QUESTIONS,answers)
    db.recruitment_submit(100,2,b"guest-photo","photo.png")
    db.create(guild=100,channel=110,organizer=1,role=0,title="Active",description="",starts=int(time.time())+900,
              place="",kind="Fixture",mandatory=False,emergency=False,members=[],event_type="regular")
'''


def check(source,folder):
    path=folder/"state.sqlite3"
    def old(path,*args):
        return subprocess.check_output([sys.executable,"-c",RC4,str(path),*args],
                                       cwd=source,env=os.environ|{"PYTHONPATH":str(source)},text=True)
    old(path)
    expected=json.loads(old(path,"inspect"))
    for _ in range(2):
        db=Store(path)
        with db.db() as probe:
            assert probe.execute("PRAGMA user_version").fetchone()[0]==19
            assert probe.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
            assert probe.execute("PRAGMA foreign_key_check").fetchone() is None
        assert db.settings(100)["family_roles"]==expected["settings"]
        assert db.settlement(100,1)["snapshot"]["text"]==expected["text"]
        assert db.settlement(100,1)["state"]=="paid"
        assert db.event(2)["state"]=="active"
        assert db.recruitment_row(100,1)["photo"].hex()==expected["photo"]
    before,=folder.glob("*.pre-4.1-rc5-*.sqlite3")
    with sqlite3.connect(before) as copy:
        assert not copy.execute("SELECT 1 FROM sqlite_master WHERE name='rc5_stat_resets'").fetchone()
    assert json.loads(old(before,"inspect"))==expected
    return {"schema":19,"rc4_copy":True,"paid_snapshot_unchanged":True,"active_event_preserved":True,
            "photo_and_roles_preserved":True,"rc4_restored":True}


if __name__=="__main__":
    with TemporaryDirectory() as folder:
        print(json.dumps(check(Path(sys.argv[1]).resolve(),Path(folder)),indent=2))
