"""Durable state for messages created through the private publication wizard."""
import json
import time
from uuid import uuid4

from .personnel import clean_text, positive

SCHEMA = """
CREATE TABLE IF NOT EXISTS rc11_publications(
    id INTEGER PRIMARY KEY, guild INTEGER NOT NULL, actor INTEGER NOT NULL, channel INTEGER NOT NULL,
    nonce TEXT NOT NULL UNIQUE, content TEXT NOT NULL, media BLOB, stamp INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'draft', message INTEGER, sent INTEGER, revision INTEGER NOT NULL DEFAULT 0);
CREATE UNIQUE INDEX IF NOT EXISTS rc11_publication_message ON rc11_publications(guild,channel,message)
    WHERE message IS NOT NULL;
CREATE INDEX IF NOT EXISTS rc11_publication_history ON rc11_publications(guild,state,id);
CREATE TABLE IF NOT EXISTS rc11_publication_changes(
    publication INTEGER NOT NULL REFERENCES rc11_publications(id), revision INTEGER NOT NULL,
    actor INTEGER NOT NULL, kind TEXT NOT NULL, content TEXT NOT NULL, stamp INTEGER NOT NULL,
    PRIMARY KEY(publication,revision));
"""


def normalize_publication(data, *, media=False):
    kind = data.get("kind")
    if kind not in ("text", "embed"):
        raise ValueError("Выберите тип сообщения.")
    text = clean_text(data.get("text"), 2000 if kind == "text" else 4000, "Текст сообщения")
    title = clean_text(data.get("title", ""), 256, "Заголовок", minimum=int(kind == "embed"))
    color = positive(data.get("color", 0xb51e38), 0xffffff, "Цвет", minimum=0)
    roles = sorted(set(data.get("mentions", ())))
    if len(roles) > 10 or any(type(role) is not int or role <= 0 for role in roles):
        raise ValueError("Можно уведомить до десяти разрешённых ролей.")
    filename = data.get("filename") if media else None
    if filename is not None and filename not in ("image.png", "image.jpg", "image.webp", "image.gif"):
        raise ValueError("Выберите допустимое изображение.")
    if len(text) + sum(len(str(role)) + 4 for role in roles) + 1 > 2000 and kind == "text" and roles:
        raise ValueError("Сократите текст, чтобы Discord мог добавить уведомления.")
    return dict(kind=kind, text=text, title=title, color=color, mentions=roles, filename=filename)


class Publications:
    def migrate_publications(self):
        with self.db() as db:
            db.executescript(SCHEMA)

    @staticmethod
    def _publication(db, guild, number):
        row = db.execute("SELECT * FROM rc11_publications WHERE guild=? AND id=?", (guild, number)).fetchone()
        if not row:
            raise ValueError("Публикация недоступна на этом сервере.")
        return dict(row) | {"content": json.loads(row["content"])}

    def publication(self, guild, number):
        with self.db() as db:
            return self._publication(db, guild, number)

    def publication_history(self, guild, actor, query="", *, offset=0, channels=None):
        with self.db() as db:
            query = query.casefold()
            db.create_function("fold_publication",1,str.casefold,deterministic=True)
            return [dict(row) | {"content": json.loads(row["content"])} for row in db.execute("""
                SELECT id,actor,channel,state,message,revision,content,stamp FROM rc11_publications
                WHERE guild=? AND (state NOT IN ('draft','cancelled') OR (state='draft' AND actor=?)) AND
                    (? IS NULL OR channel IN (SELECT value FROM json_each(?))) AND
                    instr(fold_publication(json_extract(content,'$.title') || ' ' ||
                          json_extract(content,'$.text')),?)>0
                ORDER BY id DESC LIMIT 9 OFFSET ?""", (guild, actor, None if channels is None else 1, json.dumps(channels), query, max(0, offset)))]

    def publication_draft(self, guild, actor, channel, data, attachment=None, *, number=None, revision=None,key=None):
        if attachment is not None and (not isinstance(attachment, bytes) or not 0 < len(attachment) <= 8*1024**2):
            raise ValueError("Вложение должно занимать до 8 МБ.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if key:
                existing=db.execute("""SELECT publication FROM rc12_publication_keys WHERE guild=? AND actor=? AND key=?""",
                                    (guild,actor,key)).fetchone()
                if existing:
                    saved=self._publication(db,guild,existing[0])
                    if saved["channel"]!=channel or saved["content"]!=normalize_publication(data,media=bool(attachment)):
                        raise ValueError("Этот ключ уже использован для другого черновика.")
                    return saved
            previous = self._publication(db, guild, number) if number is not None else None
            if previous and (previous["actor"] != actor or previous["state"] != "draft" or
                             previous["revision"] != revision):
                raise ValueError("Черновик изменился. Откройте его из истории.")
            if previous and attachment is None and data.get("filename") == previous["content"]["filename"]:
                attachment = previous["media"]
            if (attachment is None) != (not data.get("filename")):
                raise ValueError("Файл отсутствует или не соответствует черновику.")
            payload = json.dumps(normalize_publication(data, media=attachment is not None), ensure_ascii=False)
            if previous:
                db.execute("""UPDATE rc11_publications SET channel=?,content=?,media=?,revision=revision+1
                              WHERE id=?""", (channel, payload, attachment, number))
            else:
                number = db.execute("""INSERT INTO rc11_publications(guild,actor,channel,nonce,content,media,stamp)
                                       VALUES(?,?,?,?,?,?,?)""",
                                    (guild, actor, channel, uuid4().hex[:24], payload, attachment, int(time.time()))).lastrowid
            if key:
                db.execute("INSERT INTO rc12_publication_keys VALUES(?,?,?,?)",(guild,actor,key,number))
            return self._publication(db, guild, number)

    def publication_begin(self, guild, number, actor, revision, *, cancel=False):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._publication(db, guild, number)
            if row["actor"] != actor:
                raise ValueError("Черновик принадлежит другому участнику.")
            if not cancel and row["state"] == "published":
                return row
            if row["state"] != "draft" or row["revision"] != revision:
                raise ValueError("Черновик больше не ожидает подтверждения.")
            db.execute("UPDATE rc11_publications SET state=?,sent=? WHERE id=?",
                       ("cancelled" if cancel else "sending", int(time.time()), number))
            return self._publication(db, guild, number)

    def publication_delivered(self, guild, number, message, *, missing=False):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._publication(db, guild, number)
            expected = ("published", "changing", "deleting") if missing else ("sending",)
            if row["state"] not in expected:
                return row
            state = "missing" if missing else "published"
            db.execute("UPDATE rc11_publications SET state=?,message=?,media=NULL WHERE id=?",
                       (state, message, number))
            self._rc11_audit(db, guild, "publication", row["actor"], None,
                            "Сообщение отсутствует" if missing else "Сообщение опубликовано",
                            f"Канал {row['channel']} · сообщение {message}")
            return self._publication(db, guild, number)

    def publication_unavailable(self, guild, number):
        with self.db() as db:
            db.execute("""UPDATE rc11_publications SET state='draft',sent=NULL
                          WHERE guild=? AND id=? AND state='sending'""", (guild, number))

    def publication_mutation(self, guild, number, actor, revision, data=None):
        stamp = int(time.time())
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._publication(db, guild, number)
            if row["state"] != "published" or revision != row["revision"] or not row["message"]:
                raise ValueError("Сообщение уже изменилось. Обновите историю.")
            if data is None:
                kind, content = "deleting", row["content"]
            else:
                kind = "changing"
                content = normalize_publication(data | {"mentions": row["content"]["mentions"],
                    "filename": row["content"]["filename"]}, media=bool(row["content"]["filename"]))
            db.execute("INSERT INTO rc11_publication_changes VALUES(?,?,?,?,?,?)",
                       (number, revision + 1, actor, kind, json.dumps(content, ensure_ascii=False), stamp))
            db.execute("UPDATE rc11_publications SET state=?,revision=revision+1 WHERE id=?", (kind, number))
            return self._publication(db, guild, number)

    def publication_changes(self, guild, number):
        with self.db() as db:
            return [dict(row) | {"content": json.loads(row["content"])} for row in db.execute("""
                SELECT c.* FROM rc11_publication_changes c JOIN rc11_publications p ON p.id=c.publication
                WHERE c.publication=? AND p.guild=? ORDER BY c.revision DESC""", (number, guild))]

    def publication_mutated(self, guild, number, revision):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._publication(db, guild, number)
            if row["revision"] != revision or row["state"] not in ("changing", "deleting"):
                return row
            change = db.execute("SELECT * FROM rc11_publication_changes WHERE publication=? AND revision=?",
                                (number, revision)).fetchone()
            edited = change["kind"] == "changing"
            db.execute("UPDATE rc11_publications SET state=?,content=? WHERE id=?",
                       ("published" if edited else "deleted", change["content"], number))
            self._rc11_audit(db, guild, "publication", change["actor"], None,
                            "Сообщение изменено" if edited else "Сообщение удалено",
                            f"Канал {row['channel']} · сообщение {row['message']}")
            return self._publication(db, guild, number)

    def publication_pending(self, guild):
        with self.db() as db:
            return [row[0] for row in db.execute("""SELECT id FROM rc11_publications WHERE guild=?
                AND state IN ('sending','changing','deleting') ORDER BY id LIMIT 20""", (guild,))]
