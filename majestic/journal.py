"""Safe diagnostics for the operator's protocol-1 journal request."""
from datetime import datetime
import json
from pathlib import Path
import re
import shutil


class JournalError(ValueError):
    """Only messages built from trusted labels may reach the status and clipboard."""


def local_details(target, port, minutes, level):
    executable = shutil.which("ssh")
    return [
        f"Оператор · {target} · порт {port} · logs · cramer.service",
        f"Период {minutes} мин · уровень 0–{level} · OpenSSH " + ("найден" if executable else "не найден"),
        "Ключ выбирает OpenSSH (конфигурация или агент). Профиль root из Cramer VPS.cmd не используется.",
        "Локальный known_hosts " + ("найден" if (Path.home()/".ssh/known_hosts").is_file() else "не найден в ~/.ssh"),
    ]


def ssh_details(stderr):
    # Never forward raw debug lines, key comments, paths, server banners or usernames.
    fingerprints = re.findall(rb"(?m)^debug1: (Offering public key|Server accepts key): [^\r\n]*? (SHA256:[a-zA-Z0-9+/]{43})(?=\s|$)",stderr)
    accepted = any(line.startswith(b"Authenticated to ") for line in stderr.splitlines())
    info = []
    if fingerprints:
        action, fingerprint = fingerprints[-1]
        label = "Ключ принят" if accepted and action==b"Server accepts key" else "Предложен ключ"
        info.append(f"{label} · {fingerprint.decode('ascii')}")
    if accepted:
        info.append("Аутентификация SSH подтверждена.")
    return info


def failure(stderr, code):
    text = stderr.lower()
    if b"authentication failed" in text or b"permission denied (" in text or b"too many authentication failures" in text:
        if b"no such identity" in text or b"identity file" in text and b"not accessible" in text:
            return "SSH_KEY_MISSING · OpenSSH не нашёл указанный ключ оператора, вход отклонён."
    if b"host key verification failed" in text or b"host identification has changed" in text:
        return "SSH_HOST_KEY · Не подтверждён ключ сервера. Сверьте отпечаток хоста."
    if b"timed out" in text or b"timeout" in text:
        return "SSH_TIMEOUT · Истекло время подключения. Проверьте доступность адреса и порта."
    if b"could not resolve hostname" in text:
        return "SSH_DNS · Не удалось определить адрес сервера. Проверьте имя хоста."
    if b"connection refused" in text:
        return "SSH_REFUSED · Сервер отклонил соединение. Проверьте порт SSH."
    if b"no route to host" in text or b"network is unreachable" in text:
        return "SSH_NETWORK · Нет маршрута до VPS. Проверьте сеть."
    if b"bad permissions" in text or b"unprotected private key" in text:
        return "SSH_KEY_ACCESS · OpenSSH отклонил права файла ключа оператора."
    if b"signing failed" in text:
        return "SSH_SIGN · Агент не подписал запрос. Проверьте доступность ключа оператора."
    if b"sudo:" in text and (b"not found" in text or b"no such file" in text):
        return "HELPER_MISSING · Не найден sudo или /usr/local/sbin/cramer-manager."
    if b"sudo:" in text or b"not allowed to execute" in text:
        return "SUDO_DENIED · Оператор не смог запустить cramer-manager через sudo -n. Проверьте разрешение на эту операцию."
    if b"permission denied (" in text or b"authentication failed" in text or b"too many authentication failures" in text:
        return "SSH_AUTH · Сервер отклонил аутентификацию. Проверьте выбранного оператора и его ключ."
    if b"permission denied" in text or code==126:
        return "PERMISSION_DENIED · Отказ в доступе. Проверьте права оператора и запуск помощника."
    if b"no such file" in text or code==127:
        return "HELPER_MISSING · Не найден серверный помощник или требуемая команда."
    if b"connection closed" in text or b"connection reset" in text:
        return "SSH_CLOSED · Соединение прервано сервером."
    return f"SSH_EXIT_{code} · Соединение или удалённая команда завершились с кодом {code}. Более точная причина не передана."


def decode(stdout):
    try:
        data = json.loads(stdout)
    except (TypeError, ValueError, RecursionError):
        raise JournalError("INVALID_JSON · Помощник не вернул корректный JSON.") from None
    if not isinstance(data,dict) or type(data.get("protocol")) is not int or data["protocol"]!=1:
        raise JournalError("PROTOCOL · Ожидался ответ cramer-manager по протоколу 1.")
    if "error" in data:
        msg = data["error"]
        if not isinstance(msg,str):
            raise JournalError("INVALID_RESPONSE · Поле error должно содержать текст.")
        text = msg.lower()
        if any(k in text for k in ("filenotfounderror","no such file","не найден","отсутствует файл","missing log file")):
            raise JournalError("LOG_MISSING · Помощник не нашёл файл журнала или команду journalctl.")
        if any(k in text for k in ("permissionerror","permission denied","отказано в доступе","недостаточно прав")):
            raise JournalError("LOG_PERMISSION · Помощнику запрещено чтение журнала.")
        if "timeout" in text or "вовремя" in text:
            raise JournalError("LOG_TIMEOUT · Истекло время выполнения journalctl. Уменьшите период.")
        if "операция или её параметры" in text:
            raise JournalError("LOG_UNSUPPORTED · Помощник не поддерживает logs с указанными параметрами.")
        reason = re.match(r"(COMMAND_EXIT_-?\d{1,5}|[A-Za-z]{1,32}Error):",msg)
        if reason:
            raise JournalError(f"{reason[1]} · Ошибка чтения systemd. Помощник не передал подробности journalctl.")
        raise JournalError("HELPER_ERROR · Помощник отклонил logs. Текст неизвестного формата скрыт для защиты данных.")
    if not isinstance(data.get("result"),list):
        raise JournalError("INVALID_RESPONSE · В ответе отсутствует список событий result.")
    return data["result"]


def rows(items):
    if not isinstance(items,list):
        raise JournalError("INVALID_RESPONSE · Ожидался список событий.")
    output = []
    for i,row in enumerate(items,1):
        try:
            if not isinstance(row,dict):
                raise TypeError
            stamp, level, message = row["timestamp"],row["level"],row["message"]
            if type(stamp) is not int or type(level) is not int or not 0<=level<=7 or not isinstance(message,str):
                raise TypeError
            date = datetime.fromtimestamp(stamp).strftime("%d.%m.%Y %H:%M:%S")
        except (TypeError, KeyError, ValueError, OverflowError, OSError):
            raise JournalError(f"INVALID_EVENT · Событие №{i}. Проверьте timestamp, level и message в ответе помощника.") from None
        if message=="Текст скрыт":
            message = "Серверный помощник не передал текст события"
        output.append((date,level,message))
    return output
