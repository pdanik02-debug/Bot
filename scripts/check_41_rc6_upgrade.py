"""Exercise RC.5 → RC.6 and restore the archive with the original RC.5 code."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from majestic.store import Store
from scripts.check_rc5_upgrade import RC4
from scripts.server_backup import bundle, restore_bundle, validate


def check(source, folder):
    path=folder/"state.sqlite3"

    def old(path,*args):
        return subprocess.check_output([sys.executable,"-c",RC4,str(path),*args],
                                       cwd=source,env=os.environ|{"PYTHONPATH":str(source)},text=True)

    old(path)
    baseline=json.loads(old(path,"inspect"))
    attachment=folder/"attachments"/"fixture.png"
    attachment.parent.mkdir()
    attachment.write_bytes(b"isolated fixture")
    backup=bundle(path,folder/"backups")
    restored=restore_bundle(backup,folder/"restored")
    assert (restored/"attachments"/attachment.name).read_bytes()==attachment.read_bytes()
    assert json.loads(old(restored/"database.sqlite3","inspect"))==baseline
    for _ in range(2):
        db=Store(path)
        assert validate(path)==19
        assert db.settings(100)["family_roles"]==baseline["settings"]
        assert db.event(1)["state"]==baseline["state"]
        assert db.event(2)["state"]=="active"
        assert db.recruitment_row(100,1)["photo"].hex()==baseline["photo"]
        assert db.settlement(100,1)["snapshot"]["text"]==baseline["text"]
        assert db.reset_revision()==0
    plan=db.statistics_reset_plan(100,"all")
    receipt=uuid4().hex
    db.prepare_full_reset(100,1,receipt,plan["digest"])
    result=db.apply_statistics_reset(100,1,"all",plan["digest"],receipt,confirmation="СБРОС")
    assert db.event(1) is None and db.event(2)["state"]=="active"
    assert db.settlement(100,1)["snapshot"]["text"]==baseline["text"]
    before_reset=restore_bundle(Path(result["backup"]),folder/"before-reset")
    assert Store(before_reset/"database.sqlite3").event(1)["state"]==baseline["state"]
    return {"schema":19,"migration":"PASS","second_start":"PASS","no_automatic_reset":"PASS",
            "rc5_full_archive_restore":"PASS","rc6_pre_reset_restore":"PASS","attachments":"PASS",
            "unchanged_paid_txt":"PASS","active_recruitment_and_event":"PASS"}


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        print(json.dumps(check(Path(sys.argv[1]).resolve(),Path(folder)),indent=2))
