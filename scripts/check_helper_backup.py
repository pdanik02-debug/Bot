"""Offline RC6 backup and rollback rehearsal on temporary fixtures only (Linux)."""
from hashlib import sha256
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts import manager_replace as files

RC6 = "e9eef8e2f4f30616f23fdf585773e1782957c6736f798193d6f38bc534ae512a"


def check(original, candidate):
    assert sha256(original).hexdigest() == RC6
    assert sha256(candidate).hexdigest() == files.EXPECTED
    with TemporaryDirectory() as folder:
        root = Path(folder)
        source, backup, target = root/"original", root/"previous", root/"fixture"
        source.write_bytes(original)
        source.chmod(0o755)
        target.write_bytes(candidate)
        target.chmod(0o755)
        dependency = root/"server_backup.py"
        dependency.write_bytes(Path(__file__).with_name(dependency.name).read_bytes())
        dependency.chmod(0o644)
        (root/"manager").mkdir(mode=0o700)
        assert files.save_previous(source, backup, RC6)
        inode = backup.stat().st_ino
        assert files.save_previous(source, backup, RC6) and backup.stat().st_ino == inode
        assert files.trial_restore(backup, RC6)
        assert backup.read_bytes() == original
        with patch.multiple(files, TARGET=target, BACKUP=backup, APP=root,
                            trusted_files=lambda: True, inventory=lambda *a,**kw: {"recovery":False},
                            audit=lambda *a: None):
            def rollback():
                return files.transaction("rollback","v4.1.0-rc.13.1",files.EXPECTED,RC6,"")
            with patch("os.replace",side_effect=OSError):
                assert rollback() == {"error":"rollback"}
            assert target.read_bytes() == candidate
            with target.open("rb") as before:
                assert rollback() == {"installed":RC6}
                assert before.read() == candidate
                assert os.fstat(before.fileno()).st_ino != target.stat().st_ino
            assert files.checked(target,0o755,RC6) and target.read_bytes() == original
            backup.write_bytes(b"bad")
            assert not files.save_previous(source,backup,RC6)
            assert not files.trial_restore(backup,RC6)
            assert backup.read_bytes() == b"bad"
        print("::notice::Temporary RC6 copy, trial restore, failed rename, atomic rollback, conflict checks passed. SHA-256", RC6)


if __name__ == "__main__":
    if not __debug__ or os.geteuid() != 0:
        sys.exit("Requires assertions and root in an isolated Linux CI runner")
    check(Path(sys.argv[1]).read_bytes(), Path(__file__).with_name("manager_helper.py").read_bytes())
