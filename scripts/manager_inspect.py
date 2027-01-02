"""Read-only Linux inventory sent over OpenSSH. Standard library only."""
import hashlib
import json
import os
import platform
import re
import runpy
import stat
import subprocess
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

TARGET = Path("/usr/local/sbin/cramer-manager")
BACKUP = TARGET.with_name(".cramer-manager.previous")
CONFIG = Path("/etc/cramer")
APP = Path("/opt/cramer")
STATE = Path("/var/lib/cramer")
EXPECTED = "c95d329e96e851c52b25e194795ede0f3628b9d44a173b0965c6bd247cc03d07"
DEPENDENCY = "1ae495ac264dc0fc841e6082b2d457a3a8960bd2a7daffb49bc3b5ced2a5c100"
REVISIONS = {
    EXPECTED: "4.1.0-rc.13.1 · ca4fe20",
    "4e117b8da33a6db58965175cc6a627f38aa4d993d1856bd5a8050177493e6301": "4.1.0-rc.13.1 · 0902ae1",
    "eb1e8c85bfd4d3842965a554ab9ad3d0a80a37004631fe96e4d035235e318f3e": "4.1.0-rc.13 · 0542dc4",
    "3390830d93b026d3447bb781981d1fa22e2afc9c0c10e6a3b787639b940be6ad": "4.1.0-rc.9 · 2bd866f",
    "a970f494830f9941878a352b8a340029ba7fe7bc410dcc3039d700bac471ca9e": "4.1.0-rc.8 · b234c51",
    "e9eef8e2f4f30616f23fdf585773e1782957c6736f798193d6f38bc534ae512a": "4.1.0-rc.6 · 6957f94",
}
TAGS = ("v4.1.0-beta.1", "v4.1.0-rc.13", "v4.1.0-rc.13.1",
        "v4.1.0-rc.13.2", "v4.1.0-rc.14", "v4.1.0", "v4.2.0-rc.13.1", "v4.2.0-rc.13.2")
CATEGORIES = ("Manager", "Обновление", "Staging", "SSH", "Копирование", "Восстановление")


def stamp(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def fingerprint(path, mode):
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 512000:
            return {}
        return dict(sha=hashlib.sha256(path.read_bytes()).hexdigest(), time=stamp(info.st_mtime),
                    safe=info.st_uid == info.st_gid == 0 and stat.S_IMODE(info.st_mode) == mode)
    except OSError:
        return {}


def read_json(path):
    try:
        if path.is_file() and not path.is_symlink() and path.stat().st_size <= 128000:
            obj = json.loads(path.read_bytes())
            if isinstance(obj, dict):
                return obj
    except (OSError, ValueError):
        pass
    return {}


def trusted_files():
    return all(not p.is_symlink() and p.stat().st_uid == 0 and not p.stat().st_mode & 0o022
               for p in TARGET.parents)


def installed_checks():
    # Only load reviewed sources in an isolated -I -B process. Never run main().
    package = types.ModuleType("scripts")
    package.__path__ = [str(TARGET.parent)]
    sys.modules["scripts"] = package
    module = runpy.run_path(str(TARGET))
    supported = []
    for tag in TAGS:
        try:
            module["arguments"]({"protocol":1, "operation":"stage", "arguments":{"tag":tag}})
            supported.append(tag)
        except ValueError:
            continue
    order = None
    if "version_key" in module:
        keys = [module["version_key"](t) for t in TAGS]
        order = all(a < b for a, b in zip(keys, keys[1:]))
    # Manager.__init__ creates directories, which is inappropriate for diagnostics.
    manager = object.__new__(module["Manager"])
    manager.config = CONFIG
    health = manager.health()
    version = str(health.get("version", ""))
    if not re.fullmatch(r"[0-9.]{5,30}(?:-(?:rc|beta)\.[0-9.]{1,20})?", version):
        version = ""
    return dict(tags=supported, order=order, version=version, api=health.get("protocol") == 1)


def classify(row):
    # Only fixed labels leave the server, even for unrecognised or multiline events.
    unit = row.get("_SYSTEMD_UNIT", "")
    ident = row.get("SYSLOG_IDENTIFIER", "")
    msg = str(row.get("MESSAGE", "")).lower()
    kind = "Manager"
    if ident in ("sshd", "sshd-session") or unit == "ssh.service":
        kind = "SSH"
    elif "restore" in msg or "восстанов" in msg:
        kind = "Восстановление"
    elif "backup" in msg or "копи" in msg or "backup" in unit:
        kind = "Копирование"
    elif "stag" in msg or "поля «tag»" in msg:
        kind = "Staging"
    elif any(word in msg for word in ("update", "activate", "rollback", "обновл", "откат")):
        kind = "Обновление"
    elif ident != "cramer-manager" and "cramer-manager" not in msg:
        return None
    labels = (("«tag»","Отклонён тег"), ("permission denied","Отказ в доступе"),
              ("accepted publickey","Вход по ключу"), ("failed password","Отказ во входе"),
              ("disconnect","Отключение"), ("timeout","Истекло время ожидания"),
              ("sha_mismatch","Ошибка SHA-256"), ("error","Ошибка"), ("failed","Сбой"),
              ("ошиб","Ошибка"), ("success","Успешно"), ("started","Запуск"),
              ("finished","Завершение"), ("install","Установка"), ("rollback","Откат"))
    text = next((title for word,title in labels if word in msg), "Событие · подробности скрыты")
    return [stamp(int(row["__REALTIME_TIMESTAMP"])/1000000), kind, int(row["PRIORITY"]), text]


def journal():
    result = subprocess.run(["/usr/bin/journalctl","--no-pager","--since=-7days","-n","600","-o","json",
                             "_SYSTEMD_UNIT=cramer.service","+","_SYSTEMD_UNIT=cramer-backup.service",
                             "+","SYSLOG_IDENTIFIER=sshd","+","SYSLOG_IDENTIFIER=sshd-session",
                             "+","SYSLOG_IDENTIFIER=cramer-manager","+","SYSLOG_IDENTIFIER=sudo"],
                            capture_output=True, timeout=12, check=True)
    rows = []
    for line in result.stdout.splitlines():
        try:
            event = classify(json.loads(line))
            if event:
                rows.append(event)
        except (TypeError, KeyError, ValueError, OverflowError, OSError):
            continue
    return rows[::-1]



def verify_memory(path):
    """Read a bounded backup into RAM, without creating a file or touching the live DB."""
    from contextlib import closing
    from pathlib import PurePosixPath
    import sqlite3
    import tarfile

    if not hasattr(sqlite3.Connection,"deserialize") or path.stat().st_size > 128*1024**2:
        return "SKIPPED"
    try:
        hashes = {}
        manifest = database = None
        size = 0
        with tarfile.open(path, "r|gz") as stream:
            for member in stream:
                size += member.size
                if size > 128*1024**2 or len(hashes)>10000:
                    return "SKIPPED"
                name = member.name
                parts = PurePosixPath(name).parts
                if (not member.isfile() or ".." in parts or name in hashes
                        or str(PurePosixPath(name))!=name
                        or (name not in ("manifest.json","database.sqlite3") and
                            (len(parts)<2 or parts[0] not in ("attachments","design-images")))):
                    return "FAIL"
                with stream.extractfile(member) as source:
                    if name=="manifest.json":
                        if manifest is not None or member.size>4*1024**2:
                            return "FAIL"
                        manifest = json.load(source)
                    elif name=="database.sqlite3":
                        if member.size>32*1024**2:
                            return "SKIPPED"
                        database = source.read()
                        hashes[name] = hashlib.sha256(database).hexdigest()
                    else:
                        checksum = hashlib.sha256()
                        while chunk := source.read(65536):
                            checksum.update(chunk)
                        hashes[name] = checksum.hexdigest()
        if not database or not isinstance(manifest,dict) or manifest.get("files")!=hashes:
            return "FAIL"
        if database[18:20]==b"\x02\x02":
            # sqlite3_deserialize does not support WAL. Only the in-memory copy changes.
            database = database[:18]+b"\x01\x01"+database[20:]
        with closing(sqlite3.connect(":memory:")) as db:
            db.deserialize(database)
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            if (db.execute("PRAGMA integrity_check").fetchone()!=("ok",)
                    or db.execute("PRAGMA foreign_key_check").fetchone()
                    or db.execute("PRAGMA user_version").fetchone()!=(manifest.get("schema"),)):
                return "FAIL"
        return "PASS"
    except (ValueError, TypeError, OSError, EOFError, tarfile.TarError, sqlite3.Error):
        return "FAIL"


def inventory(tag, full=True):
    helper = fingerprint(TARGET, 0o755)
    dependency = fingerprint(TARGET.with_name("server_backup.py"), 0o644)
    previous = fingerprint(BACKUP, 0o600)
    osinfo = platform.freedesktop_os_release()
    out = dict(helper=helper, dependency=dependency, previous=previous, backup_present=os.path.lexists(BACKUP),
               system=osinfo.get("ID"),
               ubuntu=osinfo.get("VERSION_ID"), python=platform.python_version(),
               writable=trusted_files() and os.access(TARGET.parent, os.W_OK),
               recovery=(APP/"manager/recovery.json").exists(),
               switching=(CONFIG/"manager-enable-switch").is_file())
    for unit in ("ssh", "cramer"):
        result = subprocess.run(["/usr/bin/systemctl","is-active",unit+".service"],
                                capture_output=True, timeout=6)
        out[unit] = result.returncode == 0
    if (trusted_files() and helper.get("safe") and helper["sha"] in REVISIONS
            and dependency.get("safe") and dependency["sha"] == DEPENDENCY):
        try:
            out.update(installed_checks())
        except (ImportError, OSError, KeyError, ValueError, AttributeError):
            out["probe_error"] = True
    if not full:
        return out
    directory = APP/"manager/backups"
    copies = sorted((p for p in directory.glob("*.tar.gz")
                     if re.fullmatch(r"[0-9]{8}T[0-9]{6}\.[0-9]{6}Z\.tar\.gz", p.name)
                     and not p.is_symlink() and p.is_file()), reverse=True)
    if copies:
        meta = copies[0].stat()
        mark = read_json(copies[0].with_suffix(".verified.json"))
        out["copy"] = stamp(meta.st_mtime)
        out["restore"] = verify_memory(copies[0])
        out["verified"] = mark.get("mtime")==meta.st_mtime_ns and mark.get("bytes")==meta.st_size
    out["backup_error"] = bool(read_json(STATE/"backups/status.json").get("error"))
    if re.fullmatch(r"v4\.[0-9]+\.[0-9]+(?:-(?:rc|beta)\.[0-9]+(?:\.[0-9]+)?)?", tag):
        record = read_json(APP/"releases"/tag/".cramer-manager.json")
        if record and record.get("tag")==tag:
            out["stage"] = record.get("staging")=="PASS"
            out["stage_hash"] = record.get("sha256")
    try:
        out["events"] = journal()
    except (OSError, subprocess.SubprocessError):
        out["events"] = None
    return out
