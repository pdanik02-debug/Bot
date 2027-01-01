"""Private member notes, shared by the local and HTTPS owner services."""
import time


def _snapshot(db, guild, member):
    entry = db.execute("SELECT notes FROM player_notes WHERE guild=? AND member=?", (guild, member)).fetchone()
    rows = []
    if db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='member_note_versions'").fetchone():
        rows = [dict(r) for r in db.execute("""SELECT version,stamp,actor,body FROM member_note_versions
            WHERE guild=? AND member=? ORDER BY version DESC LIMIT 25""", (guild,member))]
    return {"text": entry[0] if entry else "", "version": rows[0]["version"] if rows else 0, "history": rows}


def member_note(store, guild, member, actor, *, text=None, expected=None):
    if not all(type(value) is int and value > 0 for value in (guild, member, actor)):
        raise ValueError("Проверьте участника и сервер.")
    if text is not None and (not isinstance(text, str) or len(text) > 4000):
        raise ValueError("Максимальная длина заметки — 4000 символов.")
    with store.db() as db:
        db.execute("BEGIN IMMEDIATE" if text is not None else "BEGIN")
        if not db.execute("SELECT 1 FROM directory_members WHERE guild=? AND member=? AND family=1",
                          (guild,member)).fetchone():
            raise ValueError("Участник отсутствует в составе.")
        current = _snapshot(db, guild, member)
        if text is None:
            return current
        if (not isinstance(expected, dict) or type(expected.get("version")) is not int
                or expected != {"version": current["version"], "text": current["text"]}):
            raise ValueError("Заметку уже изменили. Скопируйте свой текст и перечитайте историю.")
        if current["text"] == text:
            return current
        # Additive, on the first explicit write only. Old clients continue reading player_notes.
        db.execute("""CREATE TABLE IF NOT EXISTS member_note_versions(
            guild INTEGER NOT NULL, member INTEGER NOT NULL, version INTEGER NOT NULL,
            stamp INTEGER, actor INTEGER, body TEXT NOT NULL, PRIMARY KEY(guild,member,version))""")
        version = current["version"]
        if (current["history"] and current["history"][0]["body"] != current["text"]
                or not current["history"] and current["text"]):
            version += 1
            db.execute("INSERT INTO member_note_versions VALUES(?,?,?,NULL,NULL,?)",
                       (guild, member, version, current["text"]))
        version += 1
        db.execute("INSERT INTO member_note_versions VALUES(?,?,?,?,?,?)",
                   (guild, member, version, int(time.time()), actor, text))
        db.execute("""INSERT INTO player_notes VALUES(?,?,?)
            ON CONFLICT(guild,member) DO UPDATE SET notes=excluded.notes""", (guild,member,text))
        store._log(db,guild,None,actor,f"Участник {member} · Изменена служебная заметка")
    confirmed = member_note(store, guild, member, actor)
    if confirmed["text"] != text or confirmed["version"] != version:
        raise ValueError("Не удалось подтвердить новую версию заметки. Перечитайте историю.")
    return confirmed
