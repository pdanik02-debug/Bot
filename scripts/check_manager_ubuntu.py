"""Exercise staging and encrypted recovery on a disposable Ubuntu CI runner."""
from contextlib import closing, redirect_stdout
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.manager_helper import Manager, PACKAGE, SUMS, REPO, digest
from scripts.server_backup import restore_bundle


def check(root, tag, source, sums):
    state,config=root/"state",root/"config"
    for folder in (state,config):
        folder.mkdir(mode=0o700)
    manager=Manager(root,state,config,root/"manager")
    prefix=f"https://github.com/{REPO}/releases/download/{tag}/"
    trusted={
        f"https://api.github.com/repos/{REPO}/releases/tags/{tag}":json.dumps(
            {"tag_name":tag,"draft":False,"body":"CI package fixture","assets":[
                {"name":name,"browser_download_url":prefix+name,"size":path.stat().st_size}
                for name,path in ((PACKAGE,source),(SUMS,sums))]}).encode(),
        prefix+PACKAGE:source.read_bytes(),prefix+SUMS:sums.read_bytes(),
    }
    manager.public=lambda url,limit:trusted[url] if len(trusted[url])<=limit else b""
    try:
        staged=manager.stage(tag)
    except subprocess.CalledProcessError as error:
        if error.stderr:
            print(error.stderr.decode(errors="replace"),file=sys.stderr)
        raise
    assert staged["schema"]==19 and staged["staging"]=="PASS" and staged["sha256"]==digest(source)
    with closing(sqlite3.connect(manager.database)) as db:
        db.executescript("PRAGMA user_version=19; CREATE TABLE test_data(value TEXT); INSERT INTO test_data VALUES('isolated')")
    attachment=state/"attachments"
    attachment.mkdir()
    (attachment/"fixture.txt").write_text("TEST")
    backup=manager.backup()
    key=root/"fixture-age-key"
    result=subprocess.run(["/usr/bin/age-keygen","-o",str(key)],capture_output=True,check=True,text=True)
    recipient=result.stderr.strip().split()[-1]
    if not recipient.startswith("age1"):
        recipient=subprocess.check_output(["/usr/bin/age-keygen","-y",str(key)],text=True).strip()
    stream=BytesIO()
    with redirect_stdout(SimpleNamespace(buffer=stream)):
        manager.download_verified(backup["file"],recipient)
    stream.seek(0)
    record=json.loads(stream.readline())
    encrypted=stream.read()
    import hashlib
    assert record["bytes"]==len(encrypted) and record["sha256"]==hashlib.sha256(encrypted).hexdigest()
    decrypted=root/"fixture-recovery.tar.gz"
    subprocess.run(["/usr/bin/age","-d","-i",str(key),"-o",str(decrypted)],input=encrypted,check=True)
    assert digest(decrypted)==backup["sha256"]
    recovered=restore_bundle(decrypted,root/"restore")
    assert (recovered/"attachments/fixture.txt").read_text()=="TEST"
    with closing(sqlite3.connect(recovered/"database.sqlite3")) as db:
        assert db.execute("SELECT value FROM test_data").fetchone()==("isolated",)
    key.unlink()
    return {"systemd_isolated_stage":staged["staging"],"staged_schema":staged["schema"],
            "age_encryption_and_decryption":"PASS","verified_download_integrity":"PASS","sqlite_and_attachments_restore":"PASS",
            "real_discord":"NOT TESTED","production_switch":"NOT TESTED"}


if __name__=="__main__":
    print(json.dumps(check(Path(sys.argv[1]),sys.argv[2],Path(sys.argv[3]),Path(sys.argv[4])),indent=2))
