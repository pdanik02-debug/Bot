"""Build just Manager on a fresh Windows runner. Never contact an SSH server."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys

from PyInstaller.archive.readers import CArchiveReader


def main():
    evidence = Path("evidence").resolve()
    evidence.mkdir(exist_ok=True)
    scripts = ["scripts/manager_" + name + ".py" for name in ("helper", "inspect", "replace")]
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
                    "--name", "CramerServerManager", "--icon", "majestic/assets/cramer.ico",
                    "--add-data", "majestic/assets:majestic/assets", "--collect-data", "tzdata",
                    "--hidden-import", "keyring.backends.Windows",
                    *(arg for path in scripts for arg in ("--add-data", path + ":scripts")),
                    "run_manager.py"], check=True)
    binary = Path("dist/CramerServerManager.exe").resolve()
    archive = CArchiveReader(str(binary))
    names = [item.replace(chr(92), "/") for item in archive.toc]
    modules = archive.open_embedded_archive("PYZ.pyz").toc
    for file in [*scripts, "qwindows.dll", "Qt6Widgets.dll", "python312.dll", "majestic/assets/cramer.ico"]:
        if not any(name.endswith(file) for name in names):
            raise RuntimeError(file)
    for module in ("majestic.server_manager", "majestic.manager_release", "scripts.manager_helper"):
        if module not in modules:
            raise RuntimeError(module)
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith(("PYTHON","VIRTUAL_ENV","QT_PLUGIN"))}
    system = Path(os.environ["SystemRoot"]) / "System32"
    env.update(QT_QPA_PLATFORM="windows", PATH=os.pathsep.join(map(str,[system,system/"OpenSSH",system.parent])))
    with (evidence / "verification.txt").open("w",encoding="utf8") as log:
        print(os.environ["GITHUB_SHA"], sys.version, file=log)
        for option in ("", "-release-missing", "-release-rc131", "-release", "-maintenance", "-journal", "-plan"):
            flag = "--smoke-test" + option
            subprocess.run([binary, flag], cwd=evidence, env=env, timeout=160, check=True)
            print(f"::notice::{flag} PASS", flush=True)
            print(flag,"PASS",file=log,flush=True)
    with binary.open("rb") as stream:
        checksum = hashlib.file_digest(stream,"sha256").hexdigest()
    line = f"{checksum}  {binary.name}"
    binary.with_name("SHA256SUMS.txt").write_bytes((line+"\n").encode("ascii"))
    print(f"::notice::{line}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"::error::{exc}",flush=True)
        raise
