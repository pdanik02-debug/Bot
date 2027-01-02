import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

root = Path("/opt/cramer-rc13-lab")
sys.path.insert(0, str(root / "candidate"))
from scripts.manager_helper import Manager, PACKAGE, SUMS, REPO
from scripts.server_backup import bundle, restore_bundle, validate

state, config = root / "state", root / "config"
source = root / PACKAGE
from majestic.server_api import VERSION
tag = "v" + VERSION
dbpath = state / "main.sqlite3"
data = state / "attachments" / "acceptance.txt"

def read_baseline(path):
    with closing(sqlite3.connect(path)) as db:
        assert json.loads(db.execute("SELECT data FROM settings WHERE guild=101").fetchone()[0])["channels"]["public"] == 654

if sys.argv[1] == "stage":
    manager = Manager(root, state, config, root / "manager")
    prefix = f"https://github.com/{REPO}/releases/download/{tag}/"
    assets = {PACKAGE: source.read_bytes(), SUMS: (root / SUMS).read_bytes()}
    urls = {prefix + name: value for name, value in assets.items()}
    urls[f"https://api.github.com/repos/{REPO}/releases/tags/{tag}"] = json.dumps(
        {"tag_name":tag, "assets":[{"name":name, "browser_download_url":prefix+name, "size":len(content)}
                                   for name, content in assets.items()]}).encode()
    def fixture(url, limit):
        value = urls[url]
        assert len(value) <= limit
        return value
    manager.public = fixture
    result = manager.stage(tag)
    assert result["staging"] == "PASS" and result["schema"] == 19
    assert not manager.current.exists() and not dbpath.exists()
    print(json.dumps(result))
elif sys.argv[1] == "migrate":
    with closing(sqlite3.connect(dbpath)) as db:
        db.executescript((root/"candidate/scripts/staging_rc12_fixture.sql").read_text())
    data.parent.mkdir()
    data.write_bytes(b"isolated RC12 acceptance attachment")
    read_baseline(dbpath)
    original = bundle(dbpath, root / "backups")
    (root/"snapshot").write_text(str(original))
    from majestic.store import Store
    store = Store(dbpath)
    read_baseline(dbpath)
    assert validate(dbpath) == 19
    with store.db() as db:
        assert db.execute("SELECT 1 FROM sqlite_master WHERE name='rc13_leave'").fetchone()
    store.save_leave_policy(101, 100, {"maximum": 17})
    assert Store(dbpath).leave_policy(101)["maximum"] == 17
    assert data.read_bytes() == b"isolated RC12 acceptance attachment"
elif sys.argv[1] == "restore":
    assert validate(dbpath) == 19
    from majestic.store import Store
    assert Store(dbpath).leave_policy(101)["maximum"] == 17
    restored = restore_bundle(Path((root/"snapshot").read_text()),root/"restored-rc12")
    assert validate(restored/"database.sqlite3") == 19
    read_baseline(restored/"database.sqlite3")
    assert (restored/"attachments/acceptance.txt").read_bytes() == data.read_bytes()
    with closing(sqlite3.connect(restored/"database.sqlite3")) as db:
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'rc13_%'").fetchone()
