"""Private inboxes. No edits to financial records or disciplinary cases."""
import time

STATES = {"received":"Получено", "working":"В работе", "closed":"Закрыто"}
TOPICS = {"discipline":"Обращения по дисциплине", "finance":"Проблемы с выплатами"}


def validate(guild, topic, actor):
    if topic not in TOPICS or any(type(n) is not int or not 0 < n < 2**63 for n in (guild,actor)):
        raise ValueError("Проверьте сервер и участника обращения.")


def exists(db):
    return db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='private_requests'").fetchone()


class PrivateRequests:
    def request_create(self, guild, topic, member, interaction, body, reference=""):
        validate(guild, topic, member)
        if (type(interaction) is not int or not 0 < interaction < 2**63
                or type(body) is not str or not 1 <= len(body.strip()) <= 900
                or type(reference) is not str or bool(reference) != (topic == "finance")):
            raise ValueError("Проверьте текст обращения и выбранную запись.")
        body = body.strip()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS private_requests(
                id INTEGER PRIMARY KEY, guild INTEGER NOT NULL, topic TEXT NOT NULL, member INTEGER NOT NULL,
                source TEXT NOT NULL, request INTEGER NOT NULL, body TEXT NOT NULL, created INTEGER NOT NULL,
                state TEXT NOT NULL DEFAULT 'received', revision INTEGER NOT NULL DEFAULT 1,
                actor INTEGER, response TEXT NOT NULL DEFAULT '', updated INTEGER,
                UNIQUE(guild,request))""")
            previous = db.execute("SELECT * FROM private_requests WHERE guild=? AND request=?",
                                  (guild,interaction)).fetchone()
            if previous:
                if tuple(previous[k] for k in ("member","topic","source","body")) != (member,topic,reference,body):
                    raise ValueError("Этот запрос уже обработан.")
                return previous["id"]
            if reference:
                payments = self.personal_finances(guild,member,with_references=True)
                if not any(item["reference"] == reference and not item["invalid"] for item in payments):
                    raise ValueError("Начисление недоступно. Откройте личную ведомость заново.")
            duplicate = db.execute("""SELECT id FROM private_requests WHERE guild=? AND topic=? AND member=?
                AND source=? AND body=? AND state!='closed'""",(guild,topic,member,reference,body)).fetchone()
            if duplicate:
                return duplicate[0]
            number = db.execute("""INSERT INTO private_requests(guild,topic,member,source,request,body,created)
                VALUES (?,?,?,?,?,?,?)""",(guild,topic,member,reference,interaction,body,int(time.time()))).lastrowid
            self._log(db,guild,None,member,f"Обращение №{number} получено")
        return number

    def request_list(self, guild, topic, actor, *, owner=False, offset=0):
        validate(guild, topic, actor)
        if type(offset) is not int or not 0 <= offset < 2**31:
            raise ValueError("Неверная страница.")
        with self.db() as db:
            db.execute("BEGIN")
            if not exists(db):
                return []
            return [dict(row) for row in db.execute("""SELECT id,topic,member,source,body,created,state,
                    revision,response,updated FROM private_requests
                WHERE guild=? AND topic=? AND (? OR member=?)
                ORDER BY state='closed',id DESC LIMIT 6 OFFSET ?""",(guild,topic,owner is True,actor,offset))]

    def request_review(self, guild, topic, owner, number, expected, response):
        validate(guild,topic,owner)
        if type(expected) is not int or type(number) is not int or (
                response is not None and (type(response) is not str or not 1 <= len(response.strip()) <= 900)):
            raise ValueError("Для закрытия нужен ответ до 900 символов.")
        state = "working" if response is None else "closed"
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not exists(db) or not db.execute("""UPDATE private_requests
                SET state=?,response=?,updated=?,actor=?,revision=revision+1 WHERE guild=? AND topic=? AND id=?
                AND revision=? AND state!='closed' AND (state='received' OR ?='closed')""",
                (state,(response or "").strip(),int(time.time()),owner,guild,topic,number,expected,state)).rowcount:
                raise ValueError("Обращение изменилось или недоступно. Обновите список.")
            self._log(db,guild,None,owner,f"Обращение №{number} · {STATES[state]}")
        with self.db() as db:
            result = db.execute("""SELECT id,state,revision,response FROM private_requests
                WHERE guild=? AND topic=? AND id=?""",(guild,topic,number)).fetchone()
            if not result or result["state"] != state or result["revision"] != expected+1:
                raise ValueError("Не удалось подтвердить ответ. Обновите список.")
            return dict(result)
