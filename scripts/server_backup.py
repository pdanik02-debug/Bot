"""Make and verify a SQLite snapshot without importing the application."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile


def snapshot(source, directory):
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ.sqlite3")
    target = directory / name
    with NamedTemporaryFile(dir=directory, delete=False) as file:
        temporary = Path(file.name)
    try:
        with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro", uri=True)) as live, closing(
                sqlite3.connect(temporary)) as backup:
            live.backup(backup)
            if backup.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or backup.execute(
                    "PRAGMA foreign_key_check").fetchone():
                raise ValueError("Копия не прошла проверку целостности.")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    print(snapshot(args.source, args.directory))
