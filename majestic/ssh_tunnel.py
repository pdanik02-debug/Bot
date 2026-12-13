"""OpenSSH arguments for the user's private loopback HTTPS tunnel."""
import re
from urllib.parse import urlsplit


def arguments(destination, address, *, ssh_port=22):
    target = re.fullmatch(r"([a-z_][a-z0-9_-]{0,31})@([A-Za-z0-9][A-Za-z0-9.-]{0,251})", destination)
    if not target or target[1] == "root":
        raise ValueError("Введите SSH-адрес как пользователь@сервер. Используйте отдельную учётную запись.")
    url = urlsplit(address)
    if not url.port or not 1024 <= url.port <= 65535:
        raise ValueError("Укажите локальный порт в HTTPS-адресе, например 8443.")
    if not 1 <= ssh_port <= 65535:
        raise ValueError("Недопустимый SSH-порт.")
    return ["-N","-T","-p",str(ssh_port),"-o","StrictHostKeyChecking=yes","-o","BatchMode=yes",
            "-o","ExitOnForwardFailure=yes","-o","ServerAliveInterval=15","-o","ServerAliveCountMax=3",
            "-o","ConnectTimeout=8","-L",f"127.0.0.1:{url.port}:127.0.0.1:8443",destination]
