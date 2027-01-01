"""Administrative profile of the existing Manager. No shell or command input from the GUI."""
import base64
import hashlib
import io
import json
import logging
from pathlib import Path
import re
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

from scripts.manager_helper import Manager, version_key, staging_files
from scripts.manager_inspect import EXPECTED, DEPENDENCY, REVISIONS, TAGS
from .manager_protocol import silent_process_options

ROOT = Path(__file__).resolve().parents[1] / "scripts"
KEY = Path.home()/".ssh/cramer_helper"
AUDIT = logging.getLogger("cramer.maintenance")


def discover_target():
    # Read the target only. Never invoke a batch file or reuse its shell options.
    for folder in (Path(sys.executable).parent, Path.home()/"Desktop", Path.home()):
        try:
            with (folder/"Cramer VPS.cmd").open("rb") as stream:
                text = stream.read(16384).decode("ascii", "ignore")
        except OSError:
            continue
        match = re.search(r"\broot@[a-zA-Z0-9][a-zA-Z0-9.-]{0,251}", text)
        if match:
            return match[0]
    return ""


def candidate():
    data = (ROOT/"manager_helper.py").read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(data).hexdigest() != EXPECTED:
        raise ValueError("SHA-256 встроенного исправления не совпадает. Загрузите проверенную сборку.")
    compile(data, "cramer-manager", "exec")
    return data


class Admin:
    def __init__(self, target, port, key=KEY):
        if not re.fullmatch(r"root@[a-zA-Z0-9][a-zA-Z0-9.-]{0,251}", target):
            raise ValueError("Укажите root@сервер в административном профиле.")
        if not str(port).isascii() or not str(port).isdigit() or not 1 <= int(port) <= 65535:
            raise ValueError("Проверьте порт SSH.")
        self.target = target
        self.key = key
        self.command = ["ssh","-T","-p",str(port),"-i",str(key),"-o","BatchMode=yes",
                        "-o","IdentitiesOnly=yes","-o","StrictHostKeyChecking=yes",
                        "-o","ForwardAgent=no","-o","ClearAllForwardings=yes","-o","ConnectTimeout=9",
                        "--",target,"/usr/bin/python3 -I -B -"]

    def call(self, operation, tag, expected="", replacement=""):
        version_key(tag)
        if not self.key.is_file():
            raise ValueError("Нет ключа ~/.ssh/cramer_helper. Проверьте профиль Windows.")
        body = (ROOT/"manager_inspect.py").read_text(encoding="utf8")
        if operation == "inspect":
            body += f"\nprint(json.dumps(inventory({tag!r})))\n"
        elif operation == "preflight":
            body += f"\nprint(json.dumps(inventory({tag!r}, full=False)))\n"
        elif operation == "logs":
            body += "\nprint(json.dumps(journal()))\n"
        elif operation in ("install","rollback"):
            if expected not in REVISIONS or replacement not in REVISIONS:
                raise ValueError("Неизвестная сборка. Изменения запрещены.")
            body += "\n" + (ROOT/"manager_replace.py").read_text(encoding="utf8")
            payload = base64.b64encode(candidate()).decode() if operation=="install" else ""
            body += f"\nprint(json.dumps(transaction({operation!r},{tag!r},{expected!r},{replacement!r},{payload!r})))\n"
        else:
            raise ValueError("Неизвестная операция.")
        AUDIT.info("%s %s start", self.target, operation)
        try:
            proc = subprocess.run(self.command, input=body.encode(), capture_output=True, timeout=70,
                                  **silent_process_options())
        except subprocess.TimeoutExpired:
            raise ValueError("SSH_TIMEOUT · Нет ответа за 70 с. Проверьте сеть и повторите диагностику.") from None
        except OSError:
            raise ValueError("Не удалось открыть OpenSSH. Проверьте установку ssh.exe и доступ к ключу.") from None
        if proc.returncode:
            error = proc.stderr.lower()
            if b"timed out" in error:
                raise ValueError("SSH_TIMEOUT · Превышено время подключения.")
            if b"permission denied" in error and proc.returncode!=255:
                raise ValueError("PERMISSION_DENIED · Python на сервере не получил доступ к файлам.")
            if b"permission denied" in error:
                raise ValueError("SSH отклонил ключ. Проверьте права и доступ root.")
            if b"host key" in error or b"identification has changed" in error:
                raise ValueError("Не подтверждён ключ хоста. Сверьте отпечаток и known_hosts.")
            if proc.returncode == 255:
                raise ValueError("VPS недоступен. Проверьте SSH-адрес, порт и сеть.")
            raise ValueError("Ошибка проверки на VPS. Проверьте Python 3.12, systemd и права.")
        try:
            result = json.loads(proc.stdout)
        except ValueError:
            raise ValueError("Некорректный ответ. Проверьте профиль административного SSH.") from None
        AUDIT.info("%s %s completed", self.target, operation)
        return result


def compatible(info):
    try:
        return (info.get("system")=="ubuntu" and info.get("ubuntu")=="24.04"
                and info.get("python","").startswith("3.12.") and info.get("api")
                and version_key("v"+info["version"])[0]==4)
    except (KeyError, ValueError):
        return False


def backup_state(info):
    old = info.get("helper", {}).get("sha")
    previous = info.get("previous", {})
    if old not in REVISIONS or "previous" not in info:
        return "unknown", "Недостаточно данных для проверки копии."
    if not previous and not info.get("backup_present"):
        if old == EXPECTED:
            return "missing", "Копия отсутствует. Откат заблокирован."
        return "planned", "Копии пока нет. Создание и пробное восстановление — только после подтверждения замены."
    digest = previous.get("sha")
    if previous.get("safe") and digest in REVISIONS:
        if old == EXPECTED and digest != old:
            return "verified", "Права и SHA-256 копии подтверждены."
        if old != EXPECTED and digest == old:
            return "matching", "Копия совпадает с текущим файлом. Перед заменой будет проверено восстановление."
    return "conflict", "Путь копии занят. Проверьте тип файла, владельца root, права 0600 и SHA-256. Перезапись запрещена."


def plan(info, rollback=False):
    if not info:
        raise ValueError("Сначала запустите полную диагностику.")
    helper = info["helper"]
    old = helper.get("sha")
    previous = info["previous"]
    if (old not in REVISIONS or not helper.get("safe") or not info["writable"]
            or info["dependency"].get("sha") != DEPENDENCY or not info["dependency"].get("safe")):
        raise ValueError("Не подтверждены происхождение, права или целостность скриптов. Замена заблокирована.")
    if info["recovery"]:
        raise ValueError("Обнаружена незавершённая операция восстановления.")
    state, detail = backup_state(info)
    if rollback:
        if old != EXPECTED:
            raise ValueError("Доступен только после замены помощника на целевую сборку.")
        if state != "verified":
            raise ValueError(detail)
        new = previous["sha"]
    else:
        if old == EXPECTED:
            raise ValueError("Установлена проверенная версия. Замена не требуется.")
        candidate()
        if state not in ("planned", "matching"):
            raise ValueError(detail)
        if not compatible(info):
            raise ValueError("Не подтверждены Ubuntu 24.04, Python 3.12, приложение 4.x и API 1.")
        new = EXPECTED
    return old, new


def release_check(tag, add):
    with TemporaryDirectory() as directory:
        manager = Manager(config=Path(directory), workspace=Path(directory))
        release = manager.release(tag)
        add("GitHub API","PASS","Метаданные и манифест · "+tag)
        data, inner = manager.verified_package(release)
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            files = {item.name for item in archive if item.isfile()}
        missing = set(staging_files(tag)) - files
        if missing:
            raise ValueError("STAGING_SCRIPT_MISSING")
        return release["sha256"], inner


def diagnose(peer, tag):
    rows = []
    def add(name, status, detail):
        rows.append((name,status,detail))

    try:
        version_key(tag)
    except ValueError:
        add("Тег","FAIL","Укажите v4.x.y, beta.N, rc.N или rc.N.M в разделе «Обновления».")
        return rows, {}
    try:
        info = peer.call("inspect",tag)
    except (ValueError, OSError) as exc:
        add("SSH","FAIL",str(exc) if isinstance(exc,ValueError) else "Проверьте доступ к ресурсам Manager.")
        for label in ("VPS","Помощник","SHA-256","RC","Совместимость","Копирование","Восстановление","Staging","Обновление"):
            add(label,"SKIPPED","Нет данных VPS. Повторите после восстановления SSH.")
        info = {}
    if info:
        add("SSH","PASS","Ответ через OpenSSH · без перенаправления портов")
        add("VPS","PASS",f"{info['system']} {info['ubuntu']} · Python {info['python']}")
        for service in ("ssh","cramer"):
            active = info[service]
            add(service+".service", "PASS" if active else "FAIL",
                "Активна" if active else "Не активна. Проверьте журнал systemd.")
        item = info["helper"]
        sha = item.get("sha")
        add("Помощник","PASS" if sha in REVISIONS else "FAIL",
            REVISIONS.get(sha,"Неизвестная версия. Сверьте источник файла.")+" · "+item.get("time","файл недоступен"))
        for label, record, checksum in (("SHA-256",item,EXPECTED),("server_backup.py",info["dependency"],DEPENDENCY)):
            status = "PASS" if record.get("sha")==checksum else "WARNING" if label=="SHA-256" and sha in REVISIONS else "FAIL"
            if not record.get("safe"):
                status = "FAIL"
            add(label,status,record.get("sha","Нет файла")+(" · Проверьте сборку и права root" if status!="PASS" else ""))
        state, detail = backup_state(info)
        add("Копия cramer-manager", {"verified":"PASS", "matching":"PASS", "planned":"SKIPPED",
                                    "unknown":"WARNING"}.get(state,"FAIL"), detail)
        for value in TAGS:
            if "tags" not in info:
                add(value,"SKIPPED","Не удалось безопасно проверить установленный парсер.")
            elif value in info["tags"]:
                add(value,"PASS","Серверный валидатор принимает тег")
            else:
                add(value,"FAIL","Помощник отвергает тег. Подготовьте план замены.")
        order = info.get("order")
        add("Порядок версий","SKIPPED" if order is None else "PASS" if order else "FAIL",
            "beta < rc < stable" if order else "Нет подтверждённого числового порядка. Проверьте версию помощника.")
        add("API Cramer", "SKIPPED" if "api" not in info else "PASS" if info["api"] else "FAIL",
            "Протокол 1 · "+info["version"] if info.get("api") else "Проверьте помощник и доступ к локальному HTTPS 8443.")
        ok = compatible(info) and sha==EXPECTED and info.get("order") and info.get("tags")==list(TAGS)
        add("Совместимость","PASS" if ok else "FAIL","Совместим" if ok else "Проверьте версию помощника, API, Ubuntu и Python.")
        add("Копии · история","FAIL" if info["backup_error"] else "PASS" if info.get("copy") else "WARNING",
            "Ошибка копирования. Проверьте журнал и диск." if info["backup_error"] else info.get("copy","Нет архивов Manager."))
        add("Ранее проверена","PASS" if info.get("verified") else "WARNING",
            "Есть отметка восстановления последней копии" if info.get("verified") else "Нет актуальной отметки восстановления.")
        add("Обновление","FAIL" if info["recovery"] else "PASS",
            "Незавершённое восстановление. Не переключайте версии." if info["recovery"] else
            "Переключение "+("разрешено" if info["switching"] else "выключено"))
    digest = None
    try:
        digest, inner = release_check(tag, add)
        add("Архив Ubuntu","PASS",f"{tag} · SHA-256 проверен · {inner}")
    except (ValueError, KeyError, OSError, tarfile.TarError, TypeError) as exc:
        code = str(exc).partition(":")[0]
        if not re.fullmatch("[A-Z_0-9]{3,40}",code):
            code = "RELEASE_INVALID"
        if not any(row[0]=="GitHub API" for row in rows):
            add("GitHub API","FAIL",code+" · Проверьте доступ к релизу и манифесту.")
            add("Архив Ubuntu","SKIPPED","Метаданные не подтверждены.")
        else:
            add("Архив Ubuntu","FAIL",code+" · Проверьте формат пакета и SHA-256.")
    if "stage" in info:
        ok = info["stage"] and digest and digest == info["stage_hash"]
        add("Запись Staging","PASS" if ok else "WARNING","Сверена с релизом" if ok else "Нет совпадающей проверки пакета.")
    if info:
        restore = info.get("restore","SKIPPED")
        add("Восстановление в RAM",restore,{"PASS":"Сверены файлы архива, схема SQLite, целостность и связи.",
            "FAIL":"Последняя копия повреждена или не читается. Проверьте другой архив.",
            "SKIPPED":"Нет копии или превышен безопасный предел проверки в памяти."}[restore])
    for name in ("Новая копия","Staging"):
        add(name,"SKIPPED","Только чтение. Новые операции с файлами не выполнялись.")
    return rows, info


# Only allow-listed events from this client's rotating log are displayed or exported.
EVENTS = {
    "stage": ("Staging","Проверка пакета"),
    "tag_rejected": ("Staging","Помощник отклонил тег"),
    "backup": ("Копирование","Создание и проверка копии"),
    "verify": ("Восстановление","Проверка восстановления"),
    "release": ("Обновление","Проверка релиза"),
    "plan": ("Обновление","План переключения"),
    "activate": ("Обновление","Переключение версии"),
    "rollback": ("Восстановление","Откат приложения"),
    "inspect": ("Manager","Диагностика"),
    "install_helper": ("Manager","Установка помощника"),
    "rollback_helper": ("Manager","Откат помощника"),
}


def profile_id(target, port):
    host = target.rsplit("@",1)[-1].lower()
    return hashlib.sha256(f"{host}:{port}".encode()).hexdigest()[:24]


def record_event(target, port, event, success):
    if event in EVENTS:
        from datetime import datetime, timezone
        AUDIT.info("AUDIT %s %s %s %s", profile_id(target,port),
                   datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),event,"OK" if success else "ERROR")


def history(folder, target, port):
    records = []
    pattern = re.compile(r"[^\n]* INFO cramer\.maintenance AUDIT "+profile_id(target,port)+
                         r" ([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})Z ([a-z_]+) (OK|ERROR)")
    for suffix in ("",".1",".2"):
        try:
            with (folder/("manager.log"+suffix)).open("rb") as stream:
                lines = stream.read(512*1024).decode("utf8","replace").splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            match = pattern.fullmatch(line)
            if match and match[2] in EVENTS:
                kind, title = EVENTS[match[2]]
                ok = match[3]=="OK"
                records.append([match[1].replace("T"," ")+" UTC",kind,6 if ok else 3,
                                "Manager · "+title+(" · успешно" if ok else " · ошибка")])
                if len(records)>=200:
                    return records
    return records
