"""Run from repository root on an isolated Windows runner with a fresh dist/."""
import hashlib
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

from PyInstaller.archive.readers import CArchiveReader

sys.path.insert(0, str(Path.cwd()))
from majestic.server_api import VERSION

python = sys.executable
dist = Path("dist").resolve()
logs = Path("evidence")
apps = {"CramerHelper": "run.py", "CramerStaff": "run_staff.py",
        "CramerServerManager": "run_manager.py"}


def run(*args, **kwargs):
    try:
        subprocess.run(args, check=True, **kwargs)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        print(f"::error::{exc}", flush=True)
        raise


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build():
    dist.mkdir()
    logs.mkdir()
    os.environ.update(QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1")
    for script in ("manager_helper", "manager_inspect", "manager_replace"):
        if not Path(f"scripts/{script}.py").is_file():
            raise FileNotFoundError(script)
    for name, entry in apps.items():
        extra = []
        if name == "CramerServerManager":
            for script in ("manager_helper","manager_inspect","manager_replace"):
                extra.extend(["--add-data", f"scripts/{script}.py:scripts"])
        run(python, "-m", "PyInstaller", "--clean", "--onefile", "--windowed",
            "--name", name, "--icon", "majestic/assets/cramer.ico",
            "--add-data", "majestic/assets:majestic/assets", "--collect-data", "tzdata",
            "--hidden-import", "keyring.backends.Windows", "--collect-submodules",
            "aiogram", *extra, entry)
        archive = CArchiveReader(str(dist / f"{name}.exe"))
        names = [item.replace(chr(92), "/") for item in archive.toc]
        modules = archive.open_embedded_archive("PYZ.pyz").toc
        (logs / f"{name}.txt").write_text("\n".join(sorted(names + list(modules))), encoding="utf8")
        for resource in ("qwindows.dll", "Qt6Widgets.dll", "python312.dll", "majestic/assets/cramer.ico"):
            if not any(item.endswith(resource) for item in names):
                raise RuntimeError(resource)
        if name == "CramerHelper":
            for module in ("discord", "aiogram", "keyring.backends.Windows", "majestic.ui",
                           "majestic.persistence","majestic.section_panels","majestic.request_discord",
                           "majestic.request_ui","majestic.member_notes","majestic.private_requests"):
                if module not in modules:
                    raise RuntimeError(module)
    os.environ["QT_QPA_PLATFORM"] = "windows"
    system = Path(os.environ["SystemRoot"]) / "System32"
    isolated = {k:v for k,v in os.environ.items() if not k.upper().startswith(("PYTHON","QT_PLUGIN","VIRTUAL_ENV"))}
    isolated["PATH"] = os.pathsep.join(map(str,[system,system/"OpenSSH",system.parent]))
    run(system/"OpenSSH"/"ssh.exe","-V", env=isolated)
    geometry = []
    with TemporaryDirectory(prefix="Ручной тест ") as folder:
        for scale in ("1", "1.25", "1.5"):
            os.environ["QT_SCALE_FACTOR"] = scale
            isolated["QT_SCALE_FACTOR"] = scale
            for name in apps:
                run(dist / f"{name}.exe", "--smoke-test", cwd=folder, timeout=120, env=isolated)
            print(f"::notice::Three packaged apps exited successfully at Qt scale {scale}")
            run(python, "scripts/capture_41_rc12.py", logs / scale, timeout=180)
            report = (logs / scale / "capture-results.txt").read_text(encoding="utf8")
            issues = [line for line in report.splitlines() if "False" in line or "NOT RUN" in line
                      or ("overflow=" in line and not line.endswith("overflow=0"))]
            geometry.append(f"### Qt ×{scale} · замечаний {len(issues)}")
            print("::notice::" + geometry[-1] + " " + ", ".join(x.split(":")[0] for x in issues))
            geometry.extend(f"- {line}" for line in issues)
        for option in ("maintenance","journal","plan"):
            run(dist/"CramerServerManager.exe",f"--smoke-test-{option}",cwd=folder,timeout=120,env=isolated)
        for image in Path(folder).glob("*.png"):
            (logs/image.name).write_bytes(image.read_bytes())
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    (dist / "AUDIT_RU.md").write_text(Path("docs/v42/DEVELOPMENT_RU.md").read_text(encoding="utf8") + "\n\n" + Path("AUDIT_V42_RU.md").read_text(encoding="utf8") +
        f"\nСборка {sha} · https://github.com/pdanik02-debug/Bot/actions/runs/{os.environ['GITHUB_RUN_ID']}\n", encoding="utf8")
    (dist / "BUILD_REPORT_RU.md").write_text(f"""# Cramer Helper v4.2 · промежуточная сборка для проверки
Строка совместимости {VERSION}.
База приложения baa7d1376bfa8cf62e4c58b88982a9679cad1ce7. Коммит сборки {sha}, {datetime.now(timezone.utc).isoformat()}, Python {platform.python_version()} x64.
Windows 10/11 x64. PyInstaller 6.16.0, GUI, встроенные Python, PySide6, Qt,
иконка, SQLite, discord.py, aiogram, tzdata, Pillow, keyring. Без установщика.
Распакуйте ZIP в отдельную папку. Запустите CramerHelper.exe из нового профиля
Windows без сохранённых подключений. Данные и настройки хранятся вне папки EXE.
Для тестового Discord используйте CramerHelper.exe --test-guild ID_СЕРВЕРА --test-bot ID_БОТА
и введите токен отдельного бота в настройках. Бот должен состоять только на тестовом сервере.
CramerStaff.exe требует тестового сервера для входа. Не подключайте CramerServerManager.exe к production.
""", encoding="utf8")
    (dist / "TEST_REPORT_RU.md").write_text("""# Автономные проверки Windows
Отдельное задание regression проверяет SQLite, миграции, сохранение настроек,
Staff, проверку прав, повышения, доказательства, отпуска, передачи ресурсов,
капты, финансы, журнал, статистику и повторное подключение с имитацией Discord.
Проверены состав PyInstaller, qwindows.dll, Qt6Widgets, Python, иконка,
импорты discord, aiogram и Windows Credential Manager в Helper.
Встроенные служебные скрипты Manager проверены при запуске. Проверены ssh.exe -V,
локальная обработка ошибки журнала, тайм-аут, повтор и план на тестовых данных.
Все три EXE запускались при QT_SCALE_FACTOR 1, 1.25 и 1.5 без Python в PATH.
Helper проверяет SQLite, запись и чтение временного INI отдельными процессами, 65 адресов и формы. Staff и Manager проверяют запуск и выход.
После распаковки ZIP выполняется повторный запуск каждого EXE из каталога с кириллицей.
Проверки ролей и очередей используют временные данные и имитацию Discord.
Снимки Helper и замечания ниже относятся к Qt из исходников на тестовых данных.
Физический DPI, чистые Windows 10/11, внешний сервер, OAuth2 и реальный Discord не проверены.

""" + "\n".join(geometry), encoding="utf8")
    files = sorted(dist.iterdir())
    portable = dist / "CramerHelper_Portable.zip"
    with ZipFile(portable, "w", ZIP_DEFLATED) as bundle:
        for path in files:
            bundle.write(path, path.name)
    with ZipFile(portable) as bundle:
        if bundle.testzip():
            raise RuntimeError("ZIP CRC")
        with TemporaryDirectory(prefix="Комплект владельца ") as folder:
            bundle.extractall(folder)
            isolated["QT_SCALE_FACTOR"] = "1"
            for name in apps:
                exe = Path(folder)/f"{name}.exe"
                if digest(exe) != digest(dist/exe.name):
                    raise ValueError(name)
                run(exe, "--smoke-test", cwd=folder, timeout=120, env=isolated)
    (dist / "SHA256SUMS.txt").write_text(
        "".join(f"{digest(path)}  {path.name}\n" for path in files + [portable]), encoding="ascii")

    for line in (dist / "SHA256SUMS.txt").read_text().splitlines():
        print(f"::notice::{line}")


if __name__ == "__main__":
    try:
        build()
    except Exception as exc:
        import traceback
        frame = traceback.extract_tb(exc.__traceback__)[-1]
        print(f"::error::{frame.name} line {frame.lineno}: {exc!r}", flush=True)
        raise
