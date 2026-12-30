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
    results = []
    for suite in ("general", "workspace"):
        log = logs / f"{suite}.txt"
        with log.open("wb") as stream:
            run(python, "scripts/run_rc12_windows_tests.py", suite,
                stdout=stream, stderr=subprocess.STDOUT)
        results.append("\n".join(log.read_text(encoding="utf8").splitlines()[-4:]))
        print("::notice::" + " ".join(results[-1].splitlines()))
    for name, entry in apps.items():
        run(python, "-m", "PyInstaller", "--clean", "--onefile", "--windowed",
            "--name", name, "--icon", "majestic/assets/cramer.ico",
            "--add-data", "majestic/assets:majestic/assets", "--collect-data", "tzdata",
            "--hidden-import", "keyring.backends.Windows", "--collect-submodules",
            "aiogram", entry)
        archive = CArchiveReader(str(dist / f"{name}.exe"))
        names = [item.replace(chr(92), "/") for item in archive.toc]
        modules = archive.open_embedded_archive("PYZ.pyz").toc
        (logs / f"{name}.txt").write_text("\n".join(sorted(names + list(modules))), encoding="utf8")
        for resource in ("qwindows.dll", "Qt6Widgets.dll", "python312.dll", "majestic/assets/cramer.ico"):
            if not any(item.endswith(resource) for item in names):
                raise RuntimeError(resource)
        if name == "CramerHelper":
            for module in ("discord", "aiogram", "keyring.backends.Windows", "majestic.ui"):
                if module not in modules:
                    raise RuntimeError(module)
    os.environ["QT_QPA_PLATFORM"] = "windows"
    geometry = []
    with TemporaryDirectory(prefix="Ручной тест ") as folder:
        for scale in ("1", "1.25", "1.5"):
            os.environ["QT_SCALE_FACTOR"] = scale
            for name in apps:
                run(dist / f"{name}.exe", "--smoke-test", cwd=folder, timeout=120)
            run(python, "scripts/capture_41_rc12.py", logs / scale, timeout=180)
            report = (logs / scale / "capture-results.txt").read_text(encoding="utf8")
            issues = [line for line in report.splitlines() if "False" in line or "NOT RUN" in line
                      or ("overflow=" in line and not line.endswith("overflow=0"))]
            geometry.append(f"### Qt ×{scale} · замечаний {len(issues)}")
            print("::notice::" + geometry[-1] + " " + ", ".join(x.split(":")[0] for x in issues))
            geometry.extend(f"- {line}" for line in issues)
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    (dist / "BUILD_REPORT_RU.md").write_text(f"""# Cramer Helper {VERSION}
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
Две группы unittest, включая локальную SQLite, миграции, сохранение настроек,
Staff, проверку прав, повышения, доказательства, отпуска, передачи ресурсов,
капты, финансы, журнал, статистику и повторное подключение с имитацией Discord.
Проверены состав PyInstaller, qwindows.dll, Qt6Widgets, Python, иконка,
импорты discord, aiogram и Windows Credential Manager в Helper.
В Linux offscreen 800×800 отмечено fit=False у карточки сбора. На малых экранах
проверьте доступность кнопок. Ниже приведены измерения Windows на тестовых данных.
Все три упакованные программы прошли --smoke-test при QT_SCALE_FACTOR 1, 1.25 и 1.5.
Helper проверяет навигацию и формы событий. Staff и Manager проверяют запуск и выход.
Снимки Qt из исходников и журналы в Windows-QA-evidence.
Физический DPI, чистые Windows 10/11, внешний сервер, OAuth2 и реальные операции Discord не проверены.
\n```\n""" + "\n".join(results) + "\n```\n" + "\n".join(geometry), encoding="utf8")
    files = sorted(dist.iterdir())
    portable = dist / "CramerHelper_Portable.zip"
    with ZipFile(portable, "w", ZIP_DEFLATED) as bundle:
        for path in files:
            bundle.write(path, path.name)
    with ZipFile(portable) as bundle:
        if bundle.testzip():
            raise RuntimeError("ZIP CRC")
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
