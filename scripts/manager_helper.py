#!/usr/bin/python3 -I
"""Root-owned, fixed-operation SSH helper for Ubuntu. JSON stdin, no shell."""
import hashlib
import hmac
import http.client
import socket
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shutil
import sqlite3
import ssl
import subprocess
import sys
import tarfile
import zipfile
from io import BytesIO
import tempfile
import time
import urllib.error
import urllib.request
from contextlib import closing

# In isolated mode Python removes the script directory. This sibling is installed
# root-owned alongside the helper, with a fixed absolute directory.
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
if __name__ == "__main__":
    from server_backup import FOLDERS, bundle, record, restore_bundle, validate
else:
    from scripts.server_backup import FOLDERS, bundle, record, restore_bundle, validate

REPO = "pdanik02-debug/Bot"
PACKAGE = "CramerHelper-Ubuntu.tar.gz"
SUMS = "SHA256SUMS-Ubuntu.txt"
ZIP_PACKAGE = "CramerHelper-Ubuntu.zip"
ZIP_SUMS = "SHA256SUMS.txt"
WINDOWS_ZIP = "CramerHelper-Windows.zip"
# Cramer 4.x subset of SemVer. Keep this in the standalone SSH helper:
# the Windows client imports this same module and Ubuntu runs it under -I.
NUMBER = r"(?:0|[1-9][0-9]*)"
TAG = re.compile(
    r"(?=.{1,255}\Z)"  # one ASCII release directory name
    rf"v4\.({NUMBER})\.({NUMBER})(?:-(?:beta\.({NUMBER})|rc\.({NUMBER})(?:\.({NUMBER}))?))?"
)
BACKUP = re.compile(r"\d{8}T\d{6}\.\d{6}Z\.tar\.gz")
RECEIPT = re.compile(r"[0-9a-f]{48}")
AGE = re.compile(r"age1(?:[023456789acdefghjklmnpqrstuvwxyz]{58}|pq1[023456789acdefghjklmnpqrstuvwxyz]{200,4096})")
FIELDS = {
    "overview":{}, "release":{"tag":TAG}, "stage":{"tag":TAG}, "backups":{}, "backup":{},
    "verify":{"backup":BACKUP}, "download":{"backup":BACKUP,"recipient":AGE},
    "download_verified":{"backup":BACKUP,"recipient":AGE},
    "logs":{"minutes":range(1,10081),"level":range(0,8)},
    "plan":{"tag":TAG,"backup":BACKUP,"mode":("activate","rollback")},
    "activate":{"receipt":RECEIPT,"confirm":TAG}, "rollback":{"receipt":RECEIPT,"confirm":TAG},
}
MAX_ASSET = 64 * 1024**2


class KnownError(ValueError):
    pass


def arguments(request):
    if not isinstance(request,dict) or set(request) != {"protocol","operation","arguments"} or request["protocol"] != 1:
        raise KnownError("Некорректный запрос.")
    op, values = request["operation"], request["arguments"]
    if not isinstance(op,str) or op not in FIELDS or not isinstance(values,dict) or values.keys()!=FIELDS[op].keys():
        raise KnownError("Операция или её параметры недоступны.")
    for name, rule in FIELDS[op].items():
        value=values[name]
        if isinstance(rule, re.Pattern):
            valid = isinstance(value,str) and rule.fullmatch(value)
        elif isinstance(rule,range):
            valid = type(value) is int and value in rule
        else:
            valid = isinstance(value,str) and value in rule
        if not valid:
            raise KnownError(f"Некорректное значение поля «{name}».")
    return op, values


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def database_generation(database):
    with closing(sqlite3.connect(database.resolve().as_uri()+"?mode=ro",uri=True)) as connection:
        tables={name for (name,) in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for generation, table in ((8,"rc8_legacy_draft_attachments"),(7,"rc7_routes"),(6,"rc6_archived_events"),
                              (5,"rc5_stat_resets"),(4,"rc4_settlements")):
        if table in tables:
            return generation
    return 3


def version_key(tag):
    """Compare numeric identifiers, including the optional RC patch (13 < 13.0)."""
    match = TAG.fullmatch(tag) if isinstance(tag, str) else None
    if not match:
        raise KnownError("RELEASE_TAG: ожидается тег v4.x.y, -beta.N, -rc.N или -rc.N.M.")
    minor, patch, beta, rc, revision = match.groups()
    base = (4, int(minor), int(patch))
    if beta is not None:
        return (*base, 0, int(beta))
    if rc is not None:
        key = (*base, 1, int(rc))
        return key if revision is None else (*key, int(revision))
    return (*base, 2)


def release_generation(tag):
    key = version_key(tag)
    if key >= version_key("v4.1.0-rc.9"):
        return 8
    if key < version_key("v4.1.0-rc.4"):
        return 3
    return min(7, key[4])


RC13_STAGING_FILES = ("scripts/check_staging_rc13.py", "scripts/staging_rc12_fixture.sql",
                      "scripts/server_backup.py")
RC13_STAGING_CHECKS = {"rc12_migration", "backup_restore", "rc12_restore", "local_https"}


def staging_files(tag):
    if version_key(tag) >= version_key("v4.1.0-rc.13"):
        return RC13_STAGING_FILES
    return ("scripts/check_headless_rc5.py",)

class GithubRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urllib.parse.urlsplit(newurl)
        if (url.scheme != "https" or url.port not in (443,None) or url.username or url.password or
            url.hostname not in ("github.com","api.github.com","release-assets.githubusercontent.com",
                                 "objects.githubusercontent.com")):
            raise KnownError("GitHub вернул недоверенный адрес пакета.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Manager:
    def __init__(self, app=Path("/opt/cramer"), state=Path("/var/lib/cramer"),
                 config=Path("/etc/cramer"), workspace=Path("/opt/cramer/manager")):
        self.app, self.state, self.config, self.workspace = app,state,config,workspace
        self.database=state/"main.sqlite3"
        self.backup_dir=workspace/"backups"
        self.releases=app/"releases"
        self.current=app/"current"
        self.workspace.mkdir(exist_ok=True,mode=0o700)
        self.plans=workspace/"plans"
        self.plans.mkdir(exist_ok=True,mode=0o700)


    @staticmethod
    def run(*args, timeout=30):
        return subprocess.run(args,check=True,capture_output=True,timeout=timeout,
                              env={"PATH":"/usr/sbin:/usr/bin:/sbin:/bin","LANG":"C.UTF-8"})

    @staticmethod
    def public(url, limit):
        client=urllib.request.build_opener(GithubRedirect())
        req=urllib.request.Request(url,headers={"User-Agent":"Cramer-Server-Manager/1"})
        start=time.monotonic()
        with client.open(req,timeout=12) as stream:
            content=bytearray()
            while len(content)<=limit:
                if time.monotonic()-start>90:
                    raise KnownError("Превышено время скачивания GitHub.")
                chunk=stream.read(min(65536,limit+1-len(content)))
                if not chunk:
                    return bytes(content)
                content.extend(chunk)
        raise KnownError("Размер файла релиза выше допустимого.")

    @staticmethod
    def checksum(sums, name):
        pattern = rb"(?m)^([a-fA-F0-9]{64}) [ *]" + re.escape(name.encode()) + rb"\r?$"
        matches = re.findall(pattern, sums)
        if len(matches) != 1:
            raise KnownError(f"SHA_MANIFEST: нет однозначной суммы для {name}.")
        return matches[0].decode().lower()

    def release(self, tag):
        version_key(tag)
        try:
            info = json.loads(self.public(f"https://api.github.com/repos/{REPO}/releases/tags/{tag}", 2*1024**2))
        except urllib.error.HTTPError as error:
            raise KnownError(f"GITHUB_HTTP_{error.code}: GitHub не вернул релиз {tag}.") from None
        except (urllib.error.URLError, TimeoutError):
            raise KnownError("GITHUB_NETWORK: GitHub не ответил на запрос релиза.") from None
        if info.get("tag_name") != tag or info.get("draft"):
            raise KnownError("RELEASE_INVALID: GitHub не подтвердил опубликованный релиз.")
        assets = {item["name"]: item for item in info["assets"]}
        prefix = f"https://github.com/{REPO}/releases/download/{tag}/"
        package = PACKAGE if PACKAGE in assets else ZIP_PACKAGE
        manifest = SUMS if package == PACKAGE else ZIP_SUMS
        def asset(name, limit):
            if assets.get(name, {}).get("browser_download_url") != prefix + name:
                raise KnownError(f"ASSET_MISSING: отсутствует ожидаемый файл {name}.")
            try:
                return self.public(prefix+name, limit)
            except urllib.error.HTTPError as error:
                raise KnownError(f"GITHUB_HTTP_{error.code}: не удалось получить {name}.") from None
            except (urllib.error.URLError, TimeoutError):
                raise KnownError(f"GITHUB_NETWORK: не удалось получить {name}.") from None

        for name in (manifest, package, WINDOWS_ZIP) if package == ZIP_PACKAGE else (manifest, package):
            if name not in assets:
                raise KnownError(f"ASSET_MISSING: отсутствует ожидаемый файл {name}.")
        sums = asset(manifest, 32768)
        checksum = self.checksum(sums, package)
        checks = {package: checksum}
        if package == ZIP_PACKAGE:
            checks[WINDOWS_ZIP] = self.checksum(sums, WINDOWS_ZIP)
        for name, expected in checks.items():
            registered = assets.get(name, {})
            if registered.get("browser_download_url") != prefix + name:
                raise KnownError(f"ASSET_MISSING: отсутствует ожидаемый файл {name}.")
            if registered.get("digest") and registered["digest"] != "sha256:" + expected:
                raise KnownError(f"SHA_METADATA: сумма {name} отличается от метаданных GitHub.")

        signed = manifest + ".sig" in assets
        if signed:
            key = self.config/"manager-release-key.pem"
            if not key.is_file():
                raise KnownError("SIGNATURE_KEY: для подписанного манифеста требуется доверенный открытый ключ.")
            with tempfile.TemporaryDirectory(dir=self.workspace) as directory:
                work = Path(directory)
                (work/"sums").write_bytes(sums)
                (work/"signature").write_bytes(asset(manifest+".sig",8192))
                self.run("/usr/bin/openssl","dgst","-sha256","-verify",str(key),
                         "-signature",str(work/"signature"),str(work/"sums"))
        return {"tag":tag, "sha256":checksum, "signed":signed, "notes":str(info.get("body",""))[:6000],
                "bytes":assets[package]["size"], "package":package, "manifest":manifest, "checks":checks,
                "assets":[{"name": item["name"], "bytes": item["size"]} for item in assets.values()]}

    def verified_package(self, release):
        name = release["package"]
        url = f"https://github.com/{REPO}/releases/download/{release['tag']}/{name}"
        try:
            outer = self.public(url, MAX_ASSET)
        except urllib.error.HTTPError as error:
            raise KnownError(f"GITHUB_HTTP_{error.code}: не удалось скачать {name}.") from None
        except (urllib.error.URLError, TimeoutError):
            raise KnownError(f"GITHUB_NETWORK: не удалось скачать {name}.") from None
        if len(outer) != release["bytes"] or not hmac.compare_digest(
                hashlib.sha256(outer).hexdigest(), release["sha256"]):
            raise KnownError(f"SHA_MISMATCH: размер или SHA-256 {name} не совпал.")
        if name == PACKAGE:
            return outer, release["sha256"]
        try:
            with zipfile.ZipFile(BytesIO(outer)) as archive:
                names = archive.namelist()
                missing = [name for name in (PACKAGE, SUMS) if name not in names]
                if missing:
                    raise KnownError("ZIP_MISSING: отсутствуют " + ", ".join(missing))
                if sorted(names) != sorted((PACKAGE, SUMS)):
                    raise KnownError("ZIP_CONTENTS: дубликаты или лишние файлы в Ubuntu ZIP.")
                if archive.getinfo(PACKAGE).file_size > MAX_ASSET or archive.getinfo(SUMS).file_size > 32768:
                    raise KnownError("ZIP_SIZE: размер вложенного пакета превышен.")
                package = archive.read(PACKAGE)
                expected = self.checksum(archive.read(SUMS), PACKAGE)
        except (zipfile.BadZipFile, NotImplementedError, RuntimeError) as error:
            raise KnownError(f"ZIP_INVALID: не удалось прочитать Ubuntu ZIP ({type(error).__name__}).") from None
        if not hmac.compare_digest(hashlib.sha256(package).hexdigest(), expected):
            raise KnownError("SHA_INNER: сумма вложенного tar.gz не совпала.")
        return package, expected

    @staticmethod
    def extract(archive_path,target):
        size = 0
        seen = set()
        with tarfile.open(archive_path,"r:gz") as archive:
            for item in archive:
                path=PurePosixPath(item.name)
                size+=item.size
                if (not path.parts or path.is_absolute() or ".." in path.parts or path in seen
                    or len(seen)>5000 or size>128*1024**2 or path.parts[0] not in ("majestic","deploy","docs","scripts")
                    or not (item.isfile() or item.isdir())):
                    raise KnownError("Путь или размер файла релиза недопустим.")
                seen.add(path)
                destination=target.joinpath(*path.parts)
                if item.isdir():
                    destination.mkdir(mode=0o755,parents=True,exist_ok=True)
                    destination.chmod(0o755)
                else:
                    destination.parent.mkdir(mode=0o755,parents=True,exist_ok=True)
                    for parent in destination.parents:
                        if parent == target:
                            break
                        parent.chmod(0o755)
                    with archive.extractfile(item) as incoming, destination.open("xb") as outgoing:
                        shutil.copyfileobj(incoming,outgoing)
                    destination.chmod(0o644)

    def stage(self, tag):
        release=self.release(tag)
        version=self.releases/tag
        self.releases.mkdir(exist_ok=True,mode=0o755)
        self.releases.chmod(0o755)
        if version.exists() or version.is_symlink():
            raise KnownError("Каталог версии уже существует. Выберите новый тег.")
        os_release=Path("/etc/os-release").read_text(encoding="utf-8")
        if not re.search(r"(?m)^ID=ubuntu$",os_release) or not re.search(r'(?m)^VERSION_ID="?24\.04"?$',os_release):
            raise KnownError("Пакет предназначен для Ubuntu 24.04.")
        with tempfile.TemporaryDirectory(prefix=".stage-",dir=self.releases) as work:
            work=Path(work)
            work.chmod(0o755)
            root=work/"root"
            root.mkdir(mode=0o755)
            root.chmod(0o755)
            archive=work/PACKAGE
            package, package_sha = self.verified_package(release)
            archive.write_bytes(package)
            self.extract(archive,root)
            venv=self.app/"runtime-venv"
            if not (venv/"bin/python").is_file() or venv.is_symlink() or venv.stat().st_uid!=0:
                raise KnownError("Установите изолированное окружение из инструкции Server Manager.")
            (root/".venv").symlink_to(venv,target_is_directory=True)
            data=self.stage_health(root,tag)
            (root/".cramer-manager.json").write_text(json.dumps(release | data),encoding="utf-8")
            root.rename(version)
        return data | {"tag":tag,"sha256":package_sha,"release_sha256":release["sha256"]}

    def stage_health(self, root, tag):
        required = staging_files(tag)
        missing = [name for name in required if not (root / name).is_file() or (root / name).is_symlink()]
        if missing:
            raise KnownError("STAGING_SCRIPT_MISSING: отсутствуют " + ", ".join(missing))
        script = root / required[0]
        result=self.run("/usr/bin/systemd-run","--quiet","--pipe","--wait","--collect","--uid=cramer-stage",
                        "--property=PrivateNetwork=yes","--property=PrivateTmp=yes","--property=ProtectSystem=strict",
                        "--property=ProtectHome=yes","--property=NoNewPrivileges=yes","--property=RuntimeMaxSec=95",
                        f"--property=InaccessiblePaths={self.state} {self.config}",
                        f"--working-directory={root}",str(root/".venv/bin/python"),str(script),timeout=105)
        checked=json.loads(result.stdout)
        expected=tag.removeprefix("v")
        if (not isinstance(checked, dict) or checked.get("version") != expected
                or type(checked.get("schema")) is not int):
            raise KnownError("Staging не подтвердил версию и схему пакета.")
        if required == RC13_STAGING_FILES:
            if (checked.get("contract") != "rc13-staging-v1" or checked["schema"] != 19
                    or checked.get("checks") != sorted(RC13_STAGING_CHECKS)
                    or checked.get("discord_gateway_connected") is not False):
                raise KnownError("STAGING_CONTRACT: RC13 не подтвердил обязательные изолированные проверки.")
            return {"schema": checked["schema"], "staging": "PASS", "checks": checked["checks"]}
        return {"schema":checked["schema"],"staging":"PASS"}

    def health(self, probe=True):
        # The credential stays in this process. TLS is checked against the admin-installed certificate.
        try:
            key=(self.config/"owner-key").read_text().strip()
            host_file=self.config/"manager-tls-host"
            hostname=host_file.read_text().strip() if host_file.exists() else "127.0.0.1"
            if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,251}",hostname):
                return {}
            context=ssl.create_default_context(cafile=str(self.config/"tls-cert.pem"))
            start=time.perf_counter()
            path="probe" if probe else "health"
            client=http.client.HTTPSConnection(hostname,8443,context=context,timeout=4)
            client._create_connection=lambda _addr,timeout,source_address: socket.create_connection(
                ("127.0.0.1",8443),timeout,source_address)
            try:
                client.request("GET",f"/v1/{path}",headers={"Authorization":"Bearer "+key})
                reply=client.getresponse()
                if reply.status==404 and probe:
                    return self.health(False)
                if reply.status!=200:
                    return {}
                data=json.loads(reply.read(2*1024*1024))
                ms=(time.perf_counter()-start)*1000
                timing=reply.getheader("Server-Timing","")
            finally:
                client.close()
            values=dict(data["d"])
            allowed={name:values.get(name) for name in ("version","protocol","discord","gateway_ms")}
            if timing.startswith("cramer;dur="):
                allowed["server_ms"]=float(timing.removeprefix("cramer;dur="))
            return allowed | {"api_ms":round(ms,2)}
        except (OSError,ValueError,KeyError,http.client.HTTPException):
            pass
        return {}

    def active(self):
        name=self.current.resolve().name
        tag=name if name.startswith("v") else "v"+name
        return tag if TAG.fullmatch(tag) else "Неизвестна"

    def service_state(self):
        proc=subprocess.run(["/usr/bin/systemctl","is-active","cramer.service"],capture_output=True,
                            timeout=8,check=False)
        state=proc.stdout.decode("ascii","ignore").strip()
        return state if state in ("active","inactive","activating","deactivating","failed") else "unknown"

    def overview(self):
        usage=shutil.disk_usage(self.state)
        return {"active":self.active(),"systemd":self.service_state(),"health":self.health(),
                "disk_free":usage.free,"disk_total":usage.total,"cpu_load_1m":round(os.getloadavg()[0],2),
                "ram_total":os.sysconf("SC_PAGE_SIZE")*os.sysconf("SC_PHYS_PAGES"),
                "ram_available":os.sysconf("SC_PAGE_SIZE")*os.sysconf("SC_AVPHYS_PAGES"),
                "last_backup":self.backups()[:1],
                "versions":sorted((p.name for p in self.releases.glob("v4.*") if TAG.fullmatch(p.name)), key=version_key),
                "switch_enabled":(self.config/"manager-enable-switch").is_file(),"verified_download":True}

    def backups(self):
        items=[]
        for path in sorted(self.backup_dir.glob("*.tar.gz"),reverse=True)[:150]:
            if not BACKUP.fullmatch(path.name) or path.is_symlink() or not path.is_file():
                continue
            stat=path.stat()
            item={"file":path.name,"bytes":stat.st_size}
            try:
                checked=json.loads(path.with_suffix(".verified.json").read_text())
                if checked["mtime"]==stat.st_mtime_ns and checked["bytes"]==stat.st_size:
                    item["restore"]="PASS"
            except (OSError,ValueError,KeyError):
                pass
            items.append(item)
        return items

    def backup(self):
        item=bundle(self.database,self.backup_dir)
        record(self.backup_dir,stamp=int(time.time()),size=item.stat().st_size,error="")
        return self.verify(item.name)

    def backup_path(self, name):
        path=self.backup_dir/name
        if not path.is_file() or path.is_symlink():
            raise KnownError("Резервная копия недоступна.")
        return path

    def verify(self, backup):
        path=self.backup_path(backup)
        with tempfile.TemporaryDirectory(dir=self.workspace) as work:
            restored=restore_bundle(path,Path(work)/"restored")
            database=restored/"database.sqlite3"
            schema=validate(database)
            generation=database_generation(database)
        stat=path.stat()
        with tempfile.NamedTemporaryFile(dir=self.backup_dir,mode="w",delete=False) as stream:
            json.dump({"mtime":stat.st_mtime_ns,"bytes":stat.st_size},stream)
            temporary=Path(stream.name)
        os.replace(temporary,path.with_suffix(".verified.json"))
        return {"file":backup,"schema":schema,"sha256":digest(path),"bytes":stat.st_size,"restore":"PASS","generation":generation}

    def download_verified(self, backup, recipient):
        return self.download(backup,recipient,verified=True)

    def download(self, backup, recipient, *, verified=False):
        self.verify(backup)
        path=self.backup_path(backup)
        # Encrypt to a temporary file before emitting stdout. A failed age process
        # never returns a partial archive with a successful exit code.
        with tempfile.TemporaryDirectory(dir=self.workspace) as work:
            encrypted=Path(work)/"backup.age"
            subprocess.run(["/usr/bin/age","-r",recipient,"-o",str(encrypted),str(path)],
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=360,check=True)
            if verified:
                sys.stdout.buffer.write(json.dumps({"bytes":encrypted.stat().st_size,"sha256":digest(encrypted)}).encode()+b"\n")
            with encrypted.open("rb") as stream:
                shutil.copyfileobj(stream,sys.stdout.buffer)
        return None

    def logs(self, minutes, level):
        output=self.run("/usr/bin/journalctl","-u","cramer.service","--since",f"{minutes} minutes ago",
                        "-p",str(level),"-n","160","-o","json","--no-pager",timeout=15)
        records=[]
        for line in output.stdout.splitlines():
            try:
                row = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            level, ts = row.get("PRIORITY"), row.get("__REALTIME_TIMESTAMP")
            if not isinstance(ts, str) or not ts.isdigit() or level not in tuple("01234567"):
                continue
            message = row.get("MESSAGE")
            category = "Неизвестный формат журнала · исходный текст защищён"
            if isinstance(message, str):
                body = re.sub(r"^\d{4}-\d{2}-\d{2} [0-9:,]+ (?:INFO|WARNING|ERROR|CRITICAL) [\w.]+ ", "", message)
                if row.get("_PID") == "1":
                    state = re.fullmatch(r"(Started|Stopped|Starting|Stopping|Failed to start) (?:cramer\.service|Cramer Helper(?: Server)?)[.]?", message)
                    result = re.fullmatch(r"cramer\.service: (Failed with result '[a-z-]+'|Main process exited, code=[a-z-]+, status=\d+(?:/[A-Z]+)?)[.]?", message)
                    if state or result:
                        category = message
                elif re.fullmatch(r"(?:Ошибка операции API|Сервер остановлен) \(\w{1,80}\)|Синхронизация состава задержана", body):
                    category = body
            records.append({"timestamp":int(ts)//1000000,"level":int(level),"message":category})
        return records

    def version_metadata(self, tag):
        version=self.releases/tag
        if version.is_symlink():
            raise KnownError("Каталог версии должен быть управляемым каталогом.")
        try:
            metadata=json.loads((version/".cramer-manager.json").read_text(encoding="utf-8"))
        except OSError:
            raise KnownError("Сначала проверьте выбранную версию в staging.") from None
        if metadata.get("tag")!=tag or metadata.get("staging")!="PASS" or type(metadata.get("schema")) is not int:
            raise KnownError("Запись проверки версии недействительна.")
        return metadata

    def plan(self, tag, backup, mode):
        if not (self.config/"manager-enable-switch").is_file():
            raise KnownError("Переключение отключено администратором VPS.")
        previous=self.active()
        if previous=="Неизвестна" or previous==tag or self.service_state()!="active":
            raise KnownError("Действующая версия не распознана или служба не запущена.")
        if (mode == "activate") != (version_key(tag) > version_key(previous)):
            raise KnownError("Для обновления выберите более новую версию, для отката — более раннюю.")
        if not self.current.is_symlink() or not self.current.resolve().is_relative_to(self.releases):
            raise KnownError("Активная версия находится за пределами каталога релизов.")
        target=self.version_metadata(tag)
        certified=self.verify(backup)
        current_schema=validate(self.database)
        if certified["schema"] != (target["schema"] if mode=="rollback" else current_schema):
            raise KnownError("Выбранная копия несовместима с целевой операцией.")
        target_generation=release_generation(tag)
        if mode=="rollback" and certified["generation"]>target_generation:
            raise KnownError("Выберите проверенную копию, созданную до обновления на более новую версию.")
        if mode=="activate" and database_generation(self.database)>target_generation:
            raise KnownError("Для старой версии требуется откат с совместимым архивом.")
        if mode=="activate" and target["schema"]!=current_schema:
            raise KnownError("Смена схемы требует отдельно проверенной процедуры миграции.")
        if (self.workspace/"recovery.json").exists():
            raise KnownError("Завершите предыдущую операцию восстановления по инструкции.")
        for old in self.plans.iterdir():
            if time.time()-old.stat().st_mtime>900:
                old.unlink()
        receipt=secrets.token_hex(24)
        plan={"tag":tag,"mode":mode,"current":previous,"current_path":str(self.current.resolve()),
              "backup":certified,"current_schema":current_schema,"target_schema":target["schema"],"valid_until":time.time()+300}
        (self.plans/receipt).write_text(json.dumps(plan))
        return plan | {"receipt":receipt,"current_path":None}

    def switch_link(self, target):
        with tempfile.TemporaryDirectory(prefix=".cramer-switch-",dir=self.app) as directory:
            pending=Path(directory)/"current"
            pending.symlink_to(target,target_is_directory=True)
            os.replace(pending,self.current)

    def service(self, action):
        self.run("/usr/bin/systemctl",action,"cramer.service",timeout=40)

    def service_access(self, directory):
        self.run("/usr/sbin/runuser","-u","cramer","--","/usr/bin/test","-x",str(directory/".venv/bin/python"))
        self.run("/usr/sbin/runuser","-u","cramer","--","/usr/bin/test","-r",str(directory/"majestic/server.py"))
        self.run("/usr/sbin/runuser","-u","cramer","--","/usr/bin/test","-w",str(self.database))

    def wait_health(self, tag, schema):
        for _ in range(20):
            health=self.health()
            if (self.service_state()=="active" and health.get("version")==tag.removeprefix("v")
                and health.get("protocol")==1 and health.get("discord")=="Подключён"
                and (health.get("gateway_ms") is not None or tag=="v4.0.0-rc.6")
                and validate(self.database)==schema):
                return
            time.sleep(2)
        raise KnownError("Служба, API или Discord Gateway не прошли проверку.")

    def restore_data(self, verified, work, label):
        prepared=restore_bundle(self.backup_path(verified["file"]),work/(label+"-restore"))
        if digest(self.backup_path(verified["file"]))!=verified["sha256"]:
            raise KnownError("Снимок изменился после проверки.")
        quarantine=work/(label+"-old")
        quarantine.mkdir(mode=0o700)
        import pwd
        service_user=pwd.getpwnam("cramer")
        for node in prepared.rglob("*"):
            os.chown(node,service_user.pw_uid,service_user.pw_gid)
        for name in (self.database.name,self.database.name+"-wal",self.database.name+"-shm",*FOLDERS):
            live=self.state/name
            if live.exists() or live.is_symlink():
                live.rename(quarantine/name)
        (prepared/"database.sqlite3").rename(self.database)
        for name in FOLDERS:
            if (prepared/name).exists():
                (prepared/name).rename(self.state/name)

    def perform(self, mode, receipt, confirm):
        if not (self.config/"manager-enable-switch").is_file():
            raise KnownError("Переключение отключено администратором VPS.")
        path=self.plans/receipt
        try:
            plan=json.loads(path.read_text())
        except OSError:
            raise KnownError("Подтверждённый план недоступен. Получите новый план.") from None
        if (plan["tag"]!=confirm or plan["mode"]!=mode or plan["valid_until"]<time.time()
                or plan["current_path"]!=str(self.current.resolve()) or self.service_state()!="active"
                or plan["current_schema"]!=validate(self.database)):
            raise KnownError("План устарел или версия не совпала. Получите новый план.")
        target=self.releases/confirm
        if self.version_metadata(confirm)["schema"]!=plan["target_schema"] or self.verify(plan["backup"]["file"])!=plan["backup"]:
            raise KnownError("Версия или резервная копия изменились. Получите новый план.")
        self.service_access(target)
        journal=self.workspace/"recovery.json"
        if journal.exists():
            raise KnownError("Обнаружено незавершённое восстановление. Проверьте VPS по инструкции.")
        path.unlink()
        work=Path(tempfile.mkdtemp(prefix=".manager-recovery-",dir=self.state))
        journal.write_text(json.dumps(plan | {"workspace":str(work),"status":"before-stop"}))
        safety=None
        try:
            self.service("stop")
            safety=self.backup()
            if safety["schema"]!=plan["current_schema"]:
                raise KnownError("Финальная копия имеет неожиданную схему.")
            journal.write_text(json.dumps(plan | {"workspace":str(work),"final_backup":safety,"status":"prepared"}))
            if mode=="rollback":
                self.restore_data(plan["backup"],work,"target")
            self.switch_link(target)
            self.service("start")
            self.wait_health(confirm,plan["target_schema"])
        except (KnownError,OSError,ValueError,subprocess.SubprocessError):
            try:
                if safety:
                    self.service("stop")
                    self.restore_data(safety,work,"automatic")
                self.switch_link(Path(plan["current_path"]))
                self.service("start")
                self.wait_health(plan["current"],plan["current_schema"])
            except (KnownError,OSError,ValueError,subprocess.SubprocessError):
                raise KnownError("Переключение прервано. Автовосстановление не подтверждено. Проверьте журнал восстановления.") from None
            journal.unlink()
            raise KnownError(f"Проверка новой версии не прошла. Восстановлена версия {plan['current']}.") from None
        journal.unlink()
        return {"active":confirm,"final_backup":safety,"retained_copy":work.name,"health":"PASS"}

    def activate(self, receipt, confirm):
        return self.perform("activate",receipt,confirm)

    def rollback(self, receipt, confirm):
        return self.perform("rollback",receipt,confirm)


def main():
    import fcntl
    os.umask(0o077)
    if os.geteuid()!=0 or len(sys.argv)!=1:
        return 1
    operation=None
    try:
        request=sys.stdin.buffer.read(8193)
        if len(request)>8192:
            raise KnownError("Запрос слишком велик.")
        operation,values=arguments(json.loads(request))
        for directory in (Path("/opt/cramer"),Path("/etc/cramer"),Path("/opt/cramer/releases"),
                          Path("/opt/cramer/manager")):
            if not directory.exists():
                continue
            stat=directory.stat()
            if directory.is_symlink() or stat.st_uid!=0 or stat.st_mode & 0o022:
                raise KnownError("Управляемые каталоги должны принадлежать root и быть закрыты на запись.")
        manager=Manager()
        with (manager.workspace/"operation.lock").open("a") as lock:
            if operation not in ("overview","logs","release","backups"):
                try:
                    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:
                    raise KnownError("Выполняется другая операция обслуживания.") from None
            result=getattr(manager,operation)(**values)
        if operation not in ("download","download_verified"):
            print(json.dumps({"protocol":1,"result":result},ensure_ascii=False))
        return 0
    except (KnownError,ValueError,OSError,subprocess.SubprocessError,KeyError,tarfile.TarError):
        error=sys.exc_info()[1]
        if operation in ("download","download_verified"):
            if operation=="download_verified":
                if isinstance(error,KnownError):
                    message=str(error)
                else:
                    message="Архив не создан. Проверьте открытый ключ age и версию age на VPS."
                sys.stdout.buffer.write(json.dumps({"error":message},ensure_ascii=False).encode()+b"\n")
                return 0
            return 1
        if isinstance(error, KnownError):
            message = str(error)
        elif isinstance(error, subprocess.CalledProcessError):
            message = f"COMMAND_EXIT_{error.returncode}: вспомогательная команда завершилась с ошибкой."
        elif isinstance(error, subprocess.TimeoutExpired):
            message = "COMMAND_TIMEOUT: вспомогательная команда не завершилась вовремя."
        else:
            message = f"{type(error).__name__}: проверьте конфигурацию, права и формат ответа."

        print(json.dumps({"protocol":1,"error":message},ensure_ascii=False))
        return 0


if __name__=="__main__":
    raise SystemExit(main())
