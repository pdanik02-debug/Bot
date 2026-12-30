"""Read-only checks for replacing the helper. Never request the application's plan RPC."""
import json
import re
import subprocess

from scripts.manager_helper import version_key
from scripts.manager_inspect import EXPECTED, DEPENDENCY, REVISIONS
from .maintenance import compatible, plan


def validate_inventory(info):
    if not isinstance(info,dict):
        raise ValueError("INVALID_RESPONSE · Ожидался объект инвентаризации.")
    for name in ("helper","dependency","previous"):
        item = info.get(name)
        if not isinstance(item,dict):
            raise ValueError(f"INVALID_RESPONSE · Нет сведений о файле {name}.")
        if item and (type(item.get("safe")) is not bool or not isinstance(item.get("sha"),str)
                     or not re.fullmatch("[a-f0-9]{64}", item["sha"])):
            raise ValueError(f"INVALID_RESPONSE · Неверный SHA-256 или права в поле {name}.")
    for name in ("system","ubuntu","python"):
        if not isinstance(info.get(name),str):
            raise ValueError(f"INVALID_RESPONSE · Нет строки {name}.")
    for name in ("writable","recovery"):
        if type(info.get(name)) is not bool:
            raise ValueError(f"INVALID_RESPONSE · Не указан признак {name}.")
    if "api" in info and type(info["api"]) is not bool:
        raise ValueError("INVALID_RESPONSE · Некорректное состояние API.")
    if "version" in info and not isinstance(info["version"],str):
        raise ValueError("INVALID_RESPONSE · Некорректная версия приложения.")


def operator_overview(target, port, progress, operator_factory):
    client = operator_factory(target,port)
    progress(2,"SSH · запрос overview через sudo -n, без переключения пользователя")
    summary = client.request("overview")
    progress(3,"Проверка ответа cramer-manager · протокол 1")
    if (not isinstance(summary,dict) or not isinstance(summary.get("active"),str)
            or summary.get("systemd") not in ("active","inactive","failed","activating","deactivating","unknown")):
        raise ValueError("INVALID_RESPONSE · В overview нет версии приложения или состояния службы.")
    active = summary["active"]
    if active!="Неизвестна":
        version_key(active)
    progress(4,f"Доступ к overview подтверждён · приложение {active} · cramer.service {summary['systemd']}")
    raise ValueError("OPERATOR_LIMIT · Ответ overview не содержит проверенных SHA-256 и прав файлов. "
                     "Для плана замены укажите административный профиль в поле SSH вручную. "
                     "Перехода на root не было.")


def actions(info):
    available, reasons = {}, {}
    for rollback in (False,True):
        try:
            available[rollback] = plan(info,rollback)
        except ValueError as exc:
            reasons[rollback] = str(exc)
        except (OSError,SyntaxError) as exc:
            reasons[rollback] = f"LOCAL_FILE · {type(exc).__name__}. Проверьте файлы комплекта Manager."
    return available, reasons


def preflight(target, port, tag, factory, operator_factory, progress, observed=None):
    """Run on the Manager worker. Progress messages never include raw remote output."""
    if not target:
        raise ValueError("SSH_PROFILE · Введите пользователя и адрес сервера.")
    if not port.isascii() or not port.isdigit() or not 1 <= int(port) <= 65535:
        raise ValueError("SSH_PORT · Укажите порт от 1 до 65535.")
    version_key(tag)
    if not target.startswith("root@"):
        return operator_overview(target,int(port),progress,operator_factory)
    peer = factory(target,port)
    progress(2,"SSH · чтение данных VPS и проверка API, без запуска установки")
    info = peer.call("preflight",tag)
    progress(3,"Получен ответ SSH · проверка структуры и прав")
    validate_inventory(info)
    if observed:
        observed(info)
    helper = info["helper"]
    if not helper:
        raise ValueError("HELPER_MISSING · /usr/local/sbin/cramer-manager отсутствует или недоступен.")
    sha = helper["sha"]
    progress(4,"SHA-256 установленного помощника · "+sha)
    if sha not in REVISIONS:
        raise ValueError("SHA_MISMATCH · Контрольная сумма помощника отсутствует в списке проверенных сборок.")
    if info["dependency"].get("sha")!=DEPENDENCY:
        raise ValueError("DEPENDENCY_SHA · server_backup.py отсутствует или имеет другую контрольную сумму.")
    if not helper["safe"] or not info["dependency"]["safe"] or not info["writable"]:
        raise ValueError("PERMISSION_DENIED · Не подтверждены владелец root, права 0755/0644 или доступ к каталогу.")
    progress(5,"Сборка "+REVISIONS[sha]+" · проверка совместимости и возможности отката")
    if info["recovery"]:
        raise ValueError("RECOVERY · Обнаружено незавершённое восстановление.")
    if sha != EXPECTED:
        if info.get("probe_error") or not info.get("api"):
            raise ValueError("API_UNAVAILABLE · Не удалось подтвердить API 1 по локальному HTTPS.")
        if not compatible(info):
            raise ValueError("INCOMPATIBLE · Требуются Ubuntu 24.04, Python 3.12 и приложение Cramer 4.x.")
        title = "План готов. Установка не запускалась."
    else:
        title = "Установлена проверенная сборка. Замена не требуется."
    progress(6,"Проверка встроенного файла и условий резервного копирования")
    available, reasons = actions(info)
    if sha != EXPECTED and False not in available:
        raise ValueError(reasons[False])
    return info, title, available, reasons


def run_preflight(target, port, tag, factory, operator_factory, progress, observed=None):
    try:
        return preflight(target,port,tag,factory,operator_factory,progress,observed)
    except (TimeoutError,subprocess.TimeoutExpired):
        reason = "SSH_TIMEOUT · Время ожидания SSH истекло."
    except PermissionError:
        reason = "PERMISSION_DENIED · Нет прав на чтение файлов или запуск SSH."
    except (json.JSONDecodeError, UnicodeError):
        reason = "INVALID_RESPONSE · Данные не удалось прочитать."
    except ValueError:
        raise
    except (OSError,SyntaxError) as exc:
        reason = f"LOCAL_FILE · {type(exc).__name__}. Проверьте файлы комплекта Manager."
    except Exception as exc:
        reason = f"WORKER_ERROR · {type(exc).__name__}. Сбой фоновой проверки."
    raise ValueError(reason) from None
