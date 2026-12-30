"""Fixed SSH transport for Server Manager. The server also validates every request."""
import hashlib
import json
import re
import subprocess
from tempfile import TemporaryFile

from scripts.manager_helper import version_key
from . import journal

def silent_process_options():
    """Skip console creation for background OpenSSH and related tools on Windows."""
    return {"creationflags":subprocess.CREATE_NO_WINDOW} if hasattr(subprocess,"CREATE_NO_WINDOW") else {}


OPERATIONS = frozenset({"overview", "release", "stage", "backups", "backup", "verify", "download", "download_verified",
                        "logs", "plan", "activate", "rollback"})


def ssh_arguments(target, port):
    match = re.fullmatch(r"([a-z_][a-z0-9_-]{0,31})@([A-Za-z0-9][A-Za-z0-9.-]{0,251})", target)
    if not match or match[1] == "root" or type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Укажите отдельного оператора в формате пользователь@сервер и порт SSH.")
    return ["ssh", "-T", "-p", str(port), "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "ClearAllForwardings=yes", "-o", "ForwardAgent=no", "-o", "ConnectTimeout=8",
            "--", target, "sudo -n /usr/local/sbin/cramer-manager"]


class ManagerConnection:
    def __init__(self, target, port=22):
        self.arguments = ssh_arguments(target, port)
        self.log_details = []

    def verified_download(self, output, *, backup, recipient):
        with TemporaryFile() as transport:
            self.request("download_verified",output=transport,backup=backup,recipient=recipient)
            transport.seek(0)
            try:
                metadata=json.loads(transport.readline(2048))
                if "error" in metadata:
                    raise ValueError(str(metadata["error"])[:300])
                size, expected=metadata["bytes"],metadata["sha256"]
            except (json.JSONDecodeError,KeyError,UnicodeError,TypeError):
                raise ValueError("Выгрузка не подтверждена. Установите помощник Server Manager RC.5 на TEST VPS.") from None
            if type(size) is not int or size<=0 or not isinstance(expected,str) or not re.fullmatch(r"[0-9a-f]{64}",expected):
                raise ValueError("Сервер не подтвердил контрольную сумму копии.")
            start=transport.tell()
            if transport.readline(64)!=b"age-encryption.org/v1\n":
                raise ValueError("Сервер не вернул зашифрованный архив age.")
            transport.seek(start)
            digest=hashlib.sha256()
            received=0
            while chunk:=transport.read(256*1024):
                output.write(chunk)
                digest.update(chunk)
                received+=len(chunk)
            if received!=size or digest.hexdigest()!=expected:
                raise ValueError("Копия загружена не полностью или повреждена. Повторите скачивание.")

    def request(self, operation, *, output=None, **arguments):
        if operation not in OPERATIONS or (output is not None) != (operation in ("download","download_verified")):
            raise ValueError("Операция Server Manager недоступна.")
        if operation in ("release", "stage", "plan", "activate", "rollback"):
            field = "confirm" if operation in ("activate", "rollback") else "tag"
            version_key(arguments.get(field))
        payload = json.dumps({"protocol":1, "operation":operation, "arguments":arguments}).encode()
        if operation=="logs":
            return self.journal_request(payload)
        try:
            result = subprocess.run(self.arguments, input=payload, stdout=output or subprocess.PIPE,
                                    stderr=subprocess.PIPE if operation=="overview" else subprocess.DEVNULL, timeout=480 if operation in
                                    ("activate","rollback","stage","backup","download","download_verified","verify") else 35, check=False,
                                    **silent_process_options())
        except FileNotFoundError:
            raise ValueError("SSH_MISSING · На компьютере не найден OpenSSH.") from None
        except subprocess.TimeoutExpired:
            raise ValueError("SSH_TIMEOUT · Сервер не ответил вовремя. Проверьте состояние операции перед повтором.") from None
        except OSError:
            raise ValueError("Не удалось запустить OpenSSH. Проверьте установку клиента.") from None
        if result.returncode != 0:
            if operation=="overview":
                error = result.stderr or b""
                if b"sudo" in error.lower() and any(word in error.lower() for word in (b"not found",b"no such file")):
                    raise ValueError("SUDO_MISSING · Не найден sudo или /usr/local/sbin/cramer-manager.")
                raise ValueError(journal.failure(error,result.returncode))
            raise ValueError(f"SSH_EXIT_{result.returncode}: SSH или сервер отклонил операцию. Проверьте known_hosts, ключ и права sudo.")
        if output is not None:
            return
        try:
            data = json.loads(result.stdout)
        except (ValueError, TypeError):
            raise ValueError("INVALID_RESPONSE · Server Manager получил некорректный ответ.") from None
        if not isinstance(data,dict) or data.get("protocol") != 1:
            raise ValueError("Версии Server Manager и серверного модуля несовместимы.")
        if "error" in data:
            if operation=="overview":
                if "PermissionError" in str(data["error"]):
                    raise ValueError("PERMISSION_DENIED · Помощник не получил доступ к данным overview.")
                raise ValueError("HELPER_ERROR · Серверный помощник отклонил overview.")
            raise ValueError(data["error"])
        if "result" not in data:
            raise ValueError("INVALID_RESPONSE · В ответе нет поля result.")
        return data["result"]

    def journal_request(self, payload):
        self.log_details = []
        try:
            # -v reveals the offered public fingerprint. Consume stderr locally only.
            result = subprocess.run([self.arguments[0],"-v",*self.arguments[1:]], input=payload,
                                    capture_output=True, timeout=35, check=False, **silent_process_options())
        except FileNotFoundError:
            raise journal.JournalError("SSH_MISSING · Клиент OpenSSH не найден на компьютере.") from None
        except PermissionError:
            raise journal.JournalError("SSH_PERMISSION · Нет прав на запуск OpenSSH на компьютере.") from None
        except subprocess.TimeoutExpired as exc:
            self.log_details = journal.ssh_details(exc.stderr or b"")
            raise journal.JournalError("SSH_TIMEOUT · Ответ не получен за 35 секунд. Проверьте сеть и уменьшите период.") from None
        except OSError as exc:
            raise journal.JournalError(f"SSH_LOCAL · Не удалось запустить OpenSSH. Код ОС {exc.errno}.") from None
        self.log_details = journal.ssh_details(result.stderr or b"")
        self.log_details.append(f"Код выхода SSH · {result.returncode}")
        if result.returncode:
            raise journal.JournalError(journal.failure(result.stderr or b"",result.returncode))
        return journal.decode(result.stdout)
