"""Restore a Manager archive into a private temp directory and rehearse RC5 migration."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory


def quoted(identifier):
    return '"' + identifier.replace('"', '""') + '"'


def inventory(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        schema=db.execute("PRAGMA user_version").fetchone()[0]
        if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or db.execute(
                "PRAGMA foreign_key_check").fetchone():
            raise ValueError("База не прошла проверки SQLite.")
        tables={}
        for name,sql in db.execute("""SELECT name,sql FROM sqlite_schema WHERE type='table'
                                      AND name NOT LIKE 'sqlite_%' ORDER BY name"""):
            columns=[quoted(row[1]) for row in db.execute(f"PRAGMA table_info({quoted(name)})")]
            ordering=", ".join(f"typeof({column}), {column} COLLATE BINARY" for column in columns)
            digest=hashlib.sha256()
            count=0
            for row in db.execute(f"SELECT * FROM {quoted(name)} ORDER BY {ordering}"):
                blob=repr(row).encode("utf-8")
                digest.update(len(blob).to_bytes(8,"big"))
                digest.update(blob)
                count+=1
            tables[name]=(sql,count,digest.hexdigest())
        return schema,tables


def verify(archive,release):
    sys.path.insert(0,str(release.resolve(strict=True)))
    from majestic.server_api import VERSION
    from majestic.store import Store
    from scripts.server_backup import restore_bundle
    if VERSION!="4.1.0-rc.5":
        raise ValueError("Выберите каталог проверенной версии RC5.")
    expected={"rc5_stat_exclusions","rc5_stat_periods","rc5_stat_resets"}
    with TemporaryDirectory(prefix="cramer-rc5-rehearsal-") as folder:
        restored=restore_bundle(archive.resolve(strict=True),Path(folder)/"restored")
        database=restored/"database.sqlite3"
        original_schema,original=inventory(database)
        if original_schema!=19 or "rc4_settlements" not in original or expected.intersection(original):
            raise ValueError("Архив не соответствует ожидаемой базе RC4.")
        Store(database)
        new_schema,new=inventory(database)
        changed=sorted(name for name,identity in original.items() if new.get(name)!=identity)
        created=set(new)-set(original)
        if new_schema!=original_schema or changed or created!=expected or any(new[name][1] for name in expected):
            raise ValueError("Миграция не прошла сверку. Изменившиеся таблицы: "+", ".join(changed))
        Store(database)
        if inventory(database)!=(new_schema,new):
            raise ValueError("Повторный запуск изменил данные.")
        return {"version":VERSION,"sqlite_schema":new_schema,"existing_tables_unchanged":len(original),
                "backup_restored":True,"repeat_startup_unchanged":True,"new_statistics_tables_empty":True}


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("archive",type=Path)
    parser.add_argument("staged_release",type=Path)
    args=parser.parse_args()
    print(json.dumps(verify(args.archive,args.staged_release),ensure_ascii=False,indent=2))
