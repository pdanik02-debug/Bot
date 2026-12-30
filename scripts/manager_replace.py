"""Appended to manager_inspect only for explicitly confirmed administrative operations."""
import base64
import tempfile

if __name__ != "__main__":
    from scripts.manager_inspect import (APP, BACKUP, DEPENDENCY, EXPECTED, REVISIONS, TARGET,
                                         fingerprint, inventory, trusted_files)
    import hashlib
    import os
    import subprocess


def atomic_file(destination, data, mode, digest):
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("checksum")
    compile(data, str(destination), "exec")
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
        tmp = type(destination)(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fchmod(stream.fileno(), mode)
            os.fsync(stream.fileno())
            if not checked(tmp, mode, digest):
                raise ValueError("permissions")
            os.replace(tmp, destination)
            fd = os.open(destination.parent, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            tmp.unlink(missing_ok=True)


def checked(path, mode, digest):
    item = fingerprint(path, mode)
    return item.get("safe") and item["sha"] == digest


def save_previous(target, backup, expected):
    if os.path.lexists(backup):
        return checked(backup, 0o600, expected)
    atomic_file(backup, target.read_bytes(), 0o600, expected)
    return checked(backup, 0o600, expected)


def trial_restore(backup, expected):
    if not checked(backup, 0o600, expected):
        return False
    with tempfile.TemporaryDirectory(dir=backup.parent) as folder:
        trial = type(backup)(folder)/"restore"
        atomic_file(trial, backup.read_bytes(), 0o755, expected)
        return checked(trial, 0o755, expected)


def audit(action, outcome):
    subprocess.run(["/usr/bin/logger","-t","cramer-manager","--",action+" "+outcome],
                   check=True, timeout=5)


def safe_directory(path):
    return not path.is_symlink() and path.stat().st_uid == 0 and not path.stat().st_mode & 0o022


def transaction(action, tag, expected, replacement, payload):
    import fcntl
    if (action not in ("install","rollback") or not trusted_files() or expected not in REVISIONS
            or replacement not in REVISIONS or expected == replacement
            or (action=="install" and replacement!=EXPECTED)
            or (action=="rollback" and expected!=EXPECTED)):
        return {"error":"policy"}
    phase = "lock"
    try:
        # Lock the same inode used by the helper. No second application operation may overlap.
        folder = APP/"manager"
        if not all(safe_directory(p) for p in (APP,folder)):
            return {"error":"policy"}
        fd = os.open(folder/"operation.lock", os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "r+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            phase = "preflight"
            live = inventory(tag, full=False)
            if (not checked(TARGET,0o755,expected) or live["recovery"]
                    or not checked(TARGET.with_name("server_backup.py"),0o644,DEPENDENCY)):
                return {"error":"changed"}
            phase = "audit"
            audit(action,"start")
            if action=="install":
                if (not live.get("api") or not live.get("version","").startswith("4.")
                        or live["system"]!="ubuntu" or live["ubuntu"]!="24.04"
                        or not live["python"].startswith("3.12.")):
                    return {"error":"compatibility"}
                data = base64.b64decode(payload, validate=True)
                phase = "backup"
                if not save_previous(TARGET, BACKUP, expected):
                    return {"error":"backup_conflict"}
                phase = "restore"
                if not trial_restore(BACKUP, expected):
                    return {"error":"restore"}
            else:
                phase = "rollback"
                if not checked(BACKUP,0o600,replacement):
                    return {"error":"restore"}
                data = BACKUP.read_bytes()
            phase = action
            if not checked(TARGET,0o755,expected):
                return {"error":"changed"}
            if not checked(BACKUP, 0o600, expected if action == "install" else replacement):
                return {"error":"backup_conflict"}
            atomic_file(TARGET,data,0o755,replacement)
            phase = "postcheck"
            if not checked(TARGET,0o755,replacement):
                return {"error":"postcheck"}
            compile(TARGET.read_bytes(),str(TARGET),"exec")
            audit(action,"success")
            return {"installed":replacement}
    except (OSError, ValueError, SyntaxError, subprocess.SubprocessError):
        return {"error":phase}
