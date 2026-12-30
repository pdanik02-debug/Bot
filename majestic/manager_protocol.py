"""Fixed SSH transport for Server Manager. The server also validates every request."""
import hashlib
import json
import re
import subprocess
from tempfile import TemporaryFile

from scripts.manager_helper import version_key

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
        try:
            result = subprocess.run(self.arguments, input=payload, stdout=output or subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=480 if operation in
                                    ("activate","rollback","stage","backup","download","download_verified","verify") else 35, check=False,
                                    **silent_process_options())
        except FileNotFoundError:
            raise ValueError("OpenSSH не найден. Проверьте команду Get-Command ssh.exe в PowerShell.") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Сервер не ответил вовремя. Проверьте состояние операции перед повтором.") from None
        except OSError:
            raise ValueError("Не удалось запустить OpenSSH. Проверьте установку клиента.") from None
        if result.returncode != 0:
            raise ValueError(f"SSH_EXIT_{result.returncode}: SSH или сервер отклонил операцию. Проверьте known_hosts, ключ и права sudo.")
        if output is not None:
            return
        try:
            data = json.loads(result.stdout)
        except (ValueError, TypeError):
            raise ValueError("Server Manager получил некорректный ответ.") from None
        if not isinstance(data,dict) or data.get("protocol") != 1:
            raise ValueError("Версии Server Manager и серверного модуля несовместимы.")
        if "error" in data:
            raise ValueError(data["error"])
        return data["result"]
