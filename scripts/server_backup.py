"""Build or restore a verified SQLite and attachment snapshot without Qt."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from hashlib import file_digest
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import tarfile
from tempfile import NamedTemporaryFile, TemporaryDirectory
import time

FOLDERS = ("design-images", "attachments")


def validate(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Копия не прошла проверку целостности.")
        return db.execute("PRAGMA user_version").fetchone()[0]


def snapshot(source, directory):
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ.sqlite3")
    target = directory / name
    with NamedTemporaryFile(dir=directory, delete=False) as file:
        temporary = Path(file.name)
    try:
        with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro",uri=True)) as live, closing(
                sqlite3.connect(temporary)) as backup:
            live.backup(backup)
        validate(temporary)
        os.replace(temporary,target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def _inventory(root):
    paths = {}
    for name in FOLDERS:
        folder = root / name
        if folder.is_symlink():
            raise ValueError("Каталог вложений содержит символическую ссылку.")
        for path in folder.rglob("*"):
            if path.is_symlink():
                raise ValueError("Вложения содержат символическую ссылку.")
            if path.is_file():
                meta = path.stat()
                paths[path.relative_to(root)] = (meta.st_ino,meta.st_size,meta.st_mtime_ns)
            elif not path.is_dir():
                raise ValueError("В каталоге вложений найден специальный файл.")
    return paths


def _hash(path):
    with path.open("rb") as stream:
        return file_digest(stream,"sha256").hexdigest()


def bundle(source,directory):
    directory.mkdir(parents=True,exist_ok=True,mode=0o700)
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ.tar.gz")
    with TemporaryDirectory(dir=directory,prefix=".stage-") as folder:
        staging = Path(folder)
        root = staging / "payload"
        root.mkdir(mode=0o700)
        paths = _inventory(source.parent)
        snapshot(source,root).replace(root/"database.sqlite3")
        for path in paths:
            destination = root/path
            destination.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source.parent/path,destination)
        if paths != _inventory(source.parent):
            raise ValueError("Вложения изменились во время копирования. Повторите создание снимка.")
        files = {p.relative_to(root).as_posix():_hash(p) for p in [root/"database.sqlite3",*(root/p for p in paths)]}
        manifest = {"schema":validate(root/"database.sqlite3"),"files":files}
        (root/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
        temporary = staging/"archive.tar.gz"
        with tarfile.open(temporary,"w:gz") as archive:
            for member in (*files,"manifest.json"):
                archive.add(root/member,arcname=member,recursive=False)
        temporary.chmod(0o600)
        with temporary.open("r+b") as stream:
            os.fsync(stream.fileno())
        target = directory/name
        os.replace(temporary,target)
    return target


def restore_bundle(archive_path,destination):
    """Verify a bundle and atomically publish it to a new destination."""
    if destination.exists() or destination.is_symlink():
        raise ValueError("Выберите новый пустой путь восстановления.")
    destination.parent.mkdir(exist_ok=True,parents=True)
    with TemporaryDirectory(dir=destination.parent,prefix=".restore-") as folder:
        root = Path(folder)/"payload"
        root.mkdir(mode=0o700)
        with tarfile.open(archive_path,"r:gz") as archive:
            seen = set()
            for member in archive:
                path = PurePosixPath(member.name)
                if not member.isfile() or path.is_absolute() or ".." in path.parts or member.name in seen or (
                        member.name not in ("database.sqlite3","manifest.json") and
                        (len(path.parts)<2 or path.parts[0] not in FOLDERS)):
                    raise ValueError("В архиве найден недопустимый путь.")
                seen.add(member.name)
                target = root/path
                target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
                source = archive.extractfile(member)
                with source, target.open("xb") as stream:
                    shutil.copyfileobj(source,stream)
                target.chmod(0o600)
        manifest = json.loads((root/"manifest.json").read_text(encoding="utf-8"))
        if set(manifest["files"]) != seen-{"manifest.json"} or any(
                _hash(root/path) != digest for path,digest in manifest["files"].items()):
            raise ValueError("SHA-256 файлов не совпадает с манифестом.")
        if validate(root/"database.sqlite3") != manifest["schema"]:
            raise ValueError("Версия базы не совпадает с манифестом.")
        os.rename(root,destination)
    return destination


def record(directory,**fields):
    status = directory/"status.json"
    try:
        saved = json.loads(status.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        saved = {}
    with NamedTemporaryFile(mode="w",encoding="utf-8",dir=directory,delete=False) as output:
        json.dump(saved | fields,output,ensure_ascii=False)
        temporary = Path(output.name)
    os.replace(temporary,status)


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("source",type=Path)
    parser.add_argument("directory",type=Path)
    parser.add_argument("--restore",action="store_true")
    args = parser.parse_args()
    if args.restore:
        print(restore_bundle(args.source,args.directory))
    else:
        args.directory.mkdir(parents=True,exist_ok=True,mode=0o700)
        try:
            path = bundle(args.source,args.directory)
            record(args.directory,stamp=int(time.time()),size=path.stat().st_size,error="")
            print(path)
        except (ValueError,OSError,sqlite3.Error) as error:
            record(args.directory,error=f"Резервная копия не создана ({type(error).__name__}).")
            raise SystemExit("Не удалось создать резервную копию. Проверьте диск, права и целостность SQLite.") from None
