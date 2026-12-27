"""Guild-scoped configuration, seniority, promotion and discipline state."""
import json
import time

from .rank_catalog import (NAMES as RANKS, LEGACY_MANUAL as CRITERIA, active_ranks, catalog_of,
                           criterion_progress, matching_ranks, next_rank, rank_row)

THRESHOLDS = {"2": 3, "3": 10, "4": 20, "5": 30}
DISCIPLINE = [
    {"title": title, "days": days, "resource": "бронежилеты", "amount": amount, "blocks": blocks, "early": True}
    for title, days, amount, blocks in (
        ("Предупреждение", 3, 50, False), ("Выговор", 7, 150, True), ("Строгий выговор", 14, 300, True))
]
PANELS = {
    "promotion": {
        "channels": ("review", "audit"),
        "roles": ("reviewers", "recommend", "approve", "leaders", "duties", "baseline"),
        "required_roles": ("reviewers", "recommend", "approve", "leaders", "duties", "baseline"),
    },
    "discipline": {
        "channels": ("panel", "review", "audit"),
        "roles": ("issue", "remove", "verify", "appeal"),
        "required_roles": ("issue", "remove", "verify"),
    },
    "publication": {
        "channels": ("panel", "audit"),
        "roles": ("publish", "edit", "delete", "mentions"),
        "required_roles": ("publish", "edit", "delete"),
    },
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS rc11_card_updates(
    event INTEGER PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE, version INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS rc11_event_reminders(
    event INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE, member INTEGER NOT NULL, stamp INTEGER NOT NULL,
    PRIMARY KEY(event,member));
CREATE TRIGGER IF NOT EXISTS rc11_closed_card AFTER UPDATE OF closed ON registration_config
WHEN OLD.closed<>NEW.closed AND EXISTS(SELECT 1 FROM events e JOIN registration_extras x ON e.id=x.event
    WHERE e.id=NEW.event AND e.event_type='regular' AND json_extract(x.options,'$.rc4_finish_minutes') IN (5,10))
BEGIN
    INSERT INTO rc11_card_updates(event) VALUES(NEW.event)
    ON CONFLICT(event) DO UPDATE SET version=version+1;
END;
CREATE TRIGGER IF NOT EXISTS rc11_final_card AFTER UPDATE OF state ON events
WHEN OLD.state<>NEW.state AND NEW.event_type='regular' AND EXISTS(SELECT 1 FROM registration_extras x
    WHERE x.event=NEW.id AND json_extract(x.options,'$.rc4_finish_minutes') IN (5,10))
BEGIN
    INSERT INTO rc11_card_updates(event) VALUES(NEW.id)
    ON CONFLICT(event) DO UPDATE SET version=version+1;
END;
CREATE TABLE IF NOT EXISTS rc11_settings(
    guild INTEGER NOT NULL, area TEXT NOT NULL, revision INTEGER NOT NULL, data TEXT NOT NULL,
    PRIMARY KEY(guild,area));
CREATE TABLE IF NOT EXISTS rc11_seniority(
    guild INTEGER NOT NULL, member INTEGER NOT NULL, rank INTEGER NOT NULL, role INTEGER NOT NULL,
    since INTEGER NOT NULL, PRIMARY KEY(guild,member));
CREATE TABLE IF NOT EXISTS rc11_qualification(
    guild INTEGER NOT NULL, event INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE, member INTEGER NOT NULL,
    stamp INTEGER NOT NULL, PRIMARY KEY(guild,event,member));
CREATE INDEX IF NOT EXISTS rc11_qualification_member ON rc11_qualification(guild,member,stamp);
CREATE TABLE IF NOT EXISTS rc11_promotions(
    id INTEGER PRIMARY KEY, guild INTEGER NOT NULL, member INTEGER NOT NULL, rank INTEGER NOT NULL,
    direction TEXT NOT NULL, reason TEXT NOT NULL, stamp INTEGER NOT NULL, revision INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending', reviewer INTEGER, decision TEXT NOT NULL DEFAULT '',
    recommended INTEGER, plan TEXT, channel INTEGER, message INTEGER, changed INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS rc11_one_promotion ON rc11_promotions(guild,member)
    WHERE state IN ('pending','sync');
CREATE INDEX IF NOT EXISTS rc11_promotions_queue ON rc11_promotions(guild,state,id);
CREATE TABLE IF NOT EXISTS rc11_sanctions(
    id INTEGER PRIMARY KEY, guild INTEGER NOT NULL, member INTEGER NOT NULL, actor INTEGER NOT NULL,
    reason TEXT NOT NULL, stamp INTEGER NOT NULL, ends INTEGER, terms TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'active', confirmed INTEGER NOT NULL DEFAULT 0,
    closed_by INTEGER, closed_at INTEGER, decision TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS rc11_sanctions_member ON rc11_sanctions(guild,member,state,ends);
CREATE TABLE IF NOT EXISTS rc11_sanction_receipts(
    guild INTEGER NOT NULL, actor INTEGER NOT NULL, operation TEXT NOT NULL,
    sanction INTEGER NOT NULL REFERENCES rc11_sanctions(id), PRIMARY KEY(guild,actor,operation));
CREATE TABLE IF NOT EXISTS rc11_claims(
    id INTEGER PRIMARY KEY, sanction INTEGER NOT NULL REFERENCES rc11_sanctions(id),
    kind TEXT NOT NULL, amount INTEGER NOT NULL, note TEXT NOT NULL, stamp INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending', reviewer INTEGER, decision TEXT NOT NULL DEFAULT '', changed INTEGER);
CREATE TABLE IF NOT EXISTS rc13_discipline_dm(
    sanction INTEGER PRIMARY KEY REFERENCES rc11_sanctions(id) ON DELETE CASCADE,
    state TEXT NOT NULL DEFAULT 'pending', message INTEGER);
CREATE TABLE IF NOT EXISTS rc13_promotion_proof(
    promotion INTEGER NOT NULL REFERENCES rc11_promotions(id), position INTEGER NOT NULL,
    image BLOB NOT NULL, PRIMARY KEY(promotion,position));
CREATE TABLE IF NOT EXISTS rc13_discipline_evidence(
    claim INTEGER PRIMARY KEY REFERENCES rc11_claims(id) ON DELETE CASCADE, image BLOB NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS rc11_one_appeal ON rc11_claims(sanction)
    WHERE kind='appeal' AND state='pending';
CREATE INDEX IF NOT EXISTS rc11_claims_sanction ON rc11_claims(sanction,state);
CREATE TABLE IF NOT EXISTS rc11_audit(
    id INTEGER PRIMARY KEY, guild INTEGER NOT NULL, area TEXT NOT NULL, actor INTEGER,
    member INTEGER, action TEXT NOT NULL, detail TEXT NOT NULL, stamp INTEGER NOT NULL,
    channel INTEGER NOT NULL DEFAULT 0, delivery INTEGER);
CREATE INDEX IF NOT EXISTS rc11_audit_queue ON rc11_audit(guild,delivery,id) WHERE channel<>0;
"""


def rank_for(config, roles):
    matches=matching_ranks(config,roles)
    return matches[-1] if matches else 0


def positive(value, maximum, label, minimum=1):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{label} · целое число от {minimum} до {maximum}.")
    return value


def clean_text(value, maximum, label, minimum=1):
    if not isinstance(value, str) or not minimum <= len(value.strip()) <= maximum:
        raise ValueError(f"{label} · от {minimum} до {maximum} символов.")
    return value.strip()


def snowflake(value):
    return positive(value, 2**63 - 1, "Discord ID", minimum=0)


def identifiers(values):
    if not isinstance(values, (list, tuple)):
        raise ValueError("Выберите роли или каналы из списка сервера.")
    return list(dict.fromkeys(snowflake(value) for value in values if value))


def normalize_config(area, data, guild, *, catalog=None):
    panel = PANELS.get(area)
    if not panel or not isinstance(data, dict):
        raise ValueError("Неизвестный раздел настроек.")
    result = {"enabled": data.get("enabled") is True}
    for key in panel["channels"]:
        result[key] = snowflake(data.get(key, 0))
    for key in panel["roles"]:
        result[key] = identifiers(data.get(key, []))
        if guild in result[key]:
            raise ValueError("Роль @everyone не разрешена.")
    if area == "promotion":
        result["family"] = snowflake(data.get("family", 0))
        result["ranks"] = {str(rank): snowflake(data.get("ranks", {}).get(str(rank), 0)) for rank in range(1, 10)}
        result["caller"] = snowflake(data.get("caller", 0))
        result["recruiter"] = snowflake(data.get("recruiter", 0))
        mapped=active_ranks({"catalog":catalog}) if catalog else ()
        assignments=[rank["role"] for rank in mapped] if catalog else result["ranks"].values()
        roles = [result["family"], *assignments, result["caller"], result["recruiter"]]
        roles = [role for role in roles if role]
        if guild in roles or len(set(roles)) != len(roles):
            raise ValueError("Ранги, семейная роль и обязанности должны быть разными.")
        result["thresholds"] = {key: positive(data.get("thresholds", {}).get(key, value),
                                               1000, "Порог мероприятий") for key, value in THRESHOLDS.items()}
        if result["enabled"] and len(roles) != (len(mapped)+3 if catalog else 12):
            raise ValueError("Укажите семейную роль, роли действующих рангов и две обязанности.")
    if area == "discipline":
        result["appeals"] = data.get("appeals") is True
        templates=data.get("templates", DISCIPLINE)
        if not isinstance(templates,list) or len(templates)!=3 or any(not isinstance(row,dict) for row in templates):
            raise ValueError("Настройте три шаблона взысканий.")
        result["templates"] = [sanction_terms(record, sample) for record, sample in zip(templates, DISCIPLINE)]
        if result["enabled"] and result["appeals"] and not result["appeal"]:
            raise ValueError("Укажите проверяющих апелляции.")
    if area == "publication":
        result["destinations"] = identifiers(data.get("destinations", []))
        result["policy"] = data.get("policy","selected")
        if result["policy"] not in ("selected","all"):
            raise ValueError("Выберите режим доступа к каналам публикаций.")
    if result["enabled"] and any(not result[key] for key in panel["channels"] + panel["required_roles"] if key != "audit"):
        raise ValueError("Назначьте каналы и роли доступа перед включением.")
    return result


def sanction_terms(data, previous):
    amount = positive(data.get("amount", previous["amount"]), 10**9, "Количество ресурсов")
    return {
        "title": previous["title"],
        "days": positive(data.get("days", previous["days"]), 3650, "Срок в днях", minimum=0),
        "resource": clean_text(data.get("resource", previous["resource"]), 80, "Ресурс"),
        "amount": amount,
        "blocks": data.get("blocks", previous["blocks"]) is True,
        "early": data.get("early", previous["early"]) is True,
    }


AREA_LABELS = {"promotion": "Повышения", "discipline": "Дисциплина", "publication": "Публикации"}

class Personnel:
    def migrate_personnel(self):
        with self.db() as db:
            db.executescript(SCHEMA)

    def queued_regular_cards(self):
        with self.db() as db:
            return {row["event"]: row["version"] for row in db.execute("""SELECT q.* FROM rc11_card_updates q
                JOIN events e ON e.id=q.event WHERE e.message IS NOT NULL
                AND NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=q.event)
                AND NOT EXISTS(SELECT 1 FROM purged_events p WHERE p.event=q.event)
                AND NOT EXISTS(SELECT 1 FROM guild_registry g WHERE g.guild=e.guild AND g.disabled=1)
                ORDER BY q.event LIMIT 100""")}

    def regular_card_revision(self, event):
        with self.db() as db:
            row=db.execute("SELECT version FROM rc11_card_updates WHERE event=?",(event,)).fetchone()
            return row[0] if row else None

    def regular_card_delivered(self, event, revision):
        with self.db() as db:
            db.execute("DELETE FROM rc11_card_updates WHERE event=? AND version=?", (event, revision))

    def claim_event_reminder(self, event, member, now):
        with self.db() as db:
            return bool(db.execute("""INSERT INTO rc11_event_reminders VALUES(?,?,?)
                ON CONFLICT(event,member) DO UPDATE SET stamp=excluded.stamp
                WHERE rc11_event_reminders.stamp<=excluded.stamp-300""",(event,member,now)).rowcount)

    @staticmethod
    def _rc11_config(db, guild, area):
        row = db.execute("SELECT revision,data FROM rc11_settings WHERE guild=? AND area=?", (guild, area)).fetchone()
        data = (json.loads(row["data"]) | {"revision": row["revision"]} if row else
                normalize_config(area, {}, guild) | {"revision": 0})
        if area=="promotion":
            catalog=db.execute("SELECT data FROM rc12_rank_catalog WHERE guild=?",(guild,)).fetchone()
            if catalog:
                data["catalog"]=json.loads(catalog[0])
                data["legacy_ranks"]=data["ranks"]
                data["ranks"]={str(rank["id"]):rank["role"] for rank in active_ranks(data)}
        elif area=="publication":
            data.setdefault("policy","selected")
        return data

    def people_config(self, guild, area):
        with self.db() as db:
            return self._rc11_config(db, guild, area)

    def save_people_config(self, guild, actor, area, data, revision):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            old = self._rc11_config(db, guild, area)
            if old["revision"] != revision:
                raise ValueError("Настройки изменились. Откройте окно заново.")
            if area=="promotion" and db.execute("SELECT 1 FROM rc12_rank_operations WHERE guild=? AND status='sync'",(guild,)).fetchone():
                raise ValueError("Дождитесь сверки ранговых ролей.")
            if area=="promotion" and "catalog" in old:
                if data.get("ranks") not in (old["ranks"],old["legacy_ranks"]) or data.get("thresholds")!=old["thresholds"]:
                    raise ValueError("Откройте каталог и требования в Cramer Helper RC12.")
                data=data|{"ranks":old["legacy_ranks"]}
                bound=[data.get("family",0),data.get("caller",0),data.get("recruiter",0)]
                active={rank["role"] for rank in active_ranks(old) if rank["role"]}
                if active.intersection(bound):
                    raise ValueError("Роль, назначенная рангу, не может использоваться как семейная роль или должность.")
            if area=="publication" and "policy" not in data:
                if old.get("policy")=="all":
                    raise ValueError("Этими каналами управляет Cramer Helper RC12.")
                data=data|{"policy":old.get("policy","selected")}
            settings=normalize_config(area,data,guild,catalog=old.get("catalog"))
            db.execute("INSERT OR REPLACE INTO rc11_settings VALUES(?,?,?,?)",
                       (guild, area, revision + 1, json.dumps(settings, ensure_ascii=False)))
            if area=="promotion" and settings["review"]!=old["review"]:
                db.execute("UPDATE rc11_promotions SET changed=NULL WHERE guild=? AND state IN ('pending','sync')",(guild,))
            self._rc11_audit(db, guild, "administration", actor, None, "Настройки изменены",
                             f"Раздел: {AREA_LABELS[area]} · редакция {revision} → {revision + 1}")
        return settings | {"revision": revision + 1}

    def combined_log_routes(self, guild):
        with self.db() as db:
            legacy = db.execute("SELECT data FROM rc7_routes WHERE guild=?", (guild,)).fetchone()
            current = json.loads(legacy[0]) if legacy else {}
            configs = {area: self._rc11_config(db, guild, area) for area in PANELS}
            return {"legacy": current, "personnel_log": configs["promotion"]["audit"] or configs["discipline"]["audit"],
                    "publication_log": configs["publication"]["audit"],
                    "revisions": {area: config["revision"] for area, config in configs.items()}}

    def _rc11_save_log_routes(self, db, guild, actor, extra):
        channels, revisions = extra
        for area in PANELS:
            config = self._rc11_config(db, guild, area)
            revision = config.pop("revision")
            if "catalog" in config:
                config.pop("catalog")
                config["ranks"]=config.pop("legacy_ranks")
            if revision != revisions.get(area):
                raise ValueError("Настройки изменились. Откройте окно заново.")
            key = "publication_log" if area == "publication" else "personnel_log"
            channel = snowflake(channels[key])
            if config["audit"] == channel:
                continue
            config["audit"] = channel
            db.execute("INSERT OR REPLACE INTO rc11_settings VALUES(?,?,?,?)",
                       (guild, area, revision+1, json.dumps(config, ensure_ascii=False)))
            self._rc11_audit(db, guild, "administration", actor, None, "Канал журнала изменён",
                             f"Раздел: {AREA_LABELS[area]} · редакция {revision} → {revision + 1}")

    @staticmethod
    def _rc11_audit(db, guild, area, actor, member, action, detail="", now=None):
        channel = 0 if area == "administration" else Personnel._rc11_config(db, guild, area).get("audit", 0)
        db.execute("""INSERT INTO rc11_audit(guild,area,actor,member,action,detail,stamp,channel)
                      VALUES(?,?,?,?,?,?,?,?)""",
                   (guild, area, actor, member, action, detail, int(time.time()) if now is None else now, channel))

    def people_audit(self, guild, member=None, *, before=None):
        with self.db() as db:
            return [dict(row) for row in db.execute("""SELECT * FROM rc11_audit WHERE guild=?
                AND (? IS NULL OR member=?) AND (? IS NULL OR id<?) ORDER BY id DESC LIMIT 21""",
                                              (guild, member, member, before, before))]

    def people_audit_pending(self, guild):
        with self.db() as db:
            return [dict(row) for row in db.execute("""SELECT * FROM rc11_audit WHERE guild=?
                AND channel<>0 AND delivery IS NULL
                AND action NOT IN ('Настройки изменены', 'Канал журнала изменён', 'Изменён каталог рангов')
                ORDER BY id LIMIT 25""", (guild,))]

    def people_audit_delivered(self, guild, number, message):
        with self.db() as db:
            db.execute("UPDATE rc11_audit SET delivery=? WHERE guild=? AND id=? AND delivery IS NULL",
                       (message, guild, number))

    def people_baseline(self, guild, member, rank, role, stamp, actor=None):
        stamp = positive(stamp, int(time.time()), "Дата получения ранга")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            config = self._rc11_config(db, guild, "promotion")
            if not rank or config["ranks"].get(str(rank)) != role:
                raise ValueError("Текущий ранг изменился или не настроен.")
            old = db.execute("SELECT rank,role,since FROM rc11_seniority WHERE guild=? AND member=?",
                             (guild, member)).fetchone()
            if old and (tuple(old) == (rank, role, stamp) or actor is None and tuple(old)[:2] == (rank, role)):
                return
            db.execute("INSERT OR REPLACE INTO rc11_seniority VALUES(?,?,?,?,?)", (guild, member, rank, role, stamp))
            self._rc11_audit(db, guild, "promotion", actor, member, "Дата получения ранга сохранена",
                             f"{rank} · {stamp}")

    def people_rank_lost(self, guild, member):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("DELETE FROM rc11_seniority WHERE guild=? AND member=?", (guild, member)).rowcount:
                self._rc11_audit(db, guild, "promotion", None, member, "Прежний ранг снят")

    @staticmethod
    def _rc11_roster_progress(db, guild, member, since):
        # Record qualification independently of monthly resets. Eligibility of a stored entry is
        # still constrained by explicit attendance removals and by deletion/cancellation of the event.
        db.execute("""INSERT OR IGNORE INTO rc11_qualification
            SELECT e.guild,e.id,c.member,COALESCE(e.completed_at,e.starts)
            FROM events e JOIN completed_lineup l ON l.event=e.id
            JOIN checkins c ON c.event=e.id AND c.member=l.member AND c.method='attendance'
            WHERE e.guild=? AND e.state='completed' AND c.member=?""", (guild, member))
        return db.execute("""SELECT count(*) FROM rc11_qualification q JOIN events e ON e.id=q.event
            WHERE q.guild=? AND q.member=? AND q.stamp>? AND e.state='completed'
            AND NOT EXISTS(SELECT 1 FROM attendance_removals a WHERE a.event=q.event AND a.member=q.member)
            AND EXISTS(SELECT 1 FROM checkins c WHERE c.event=q.event AND c.member=q.member AND c.method='attendance')
            AND NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=q.event)
            AND NOT EXISTS(SELECT 1 FROM purged_events p WHERE p.event=q.event)""", (guild, member, since)).fetchone()[0]

    @staticmethod
    def _rc11_progress(db, guild, member, roles, now):
        config = Personnel._rc11_config(db, guild, "promotion")
        rank = rank_for(config, roles)
        role = config["ranks"].get(str(rank), 0)
        current = db.execute("SELECT since FROM rc11_seniority WHERE guild=? AND member=? AND rank=? AND role=?",
                             (guild, member, rank, role)).fetchone()
        since = current[0] if current else None
        count = Personnel._rc11_roster_progress(db, guild, member, since) if since is not None else 0
        blocks = db.execute("""SELECT count(*) FROM rc11_sanctions WHERE guild=? AND member=? AND state='active'
            AND (ends IS NULL OR ends>?) AND json_extract(terms,'$.blocks')=1""", (guild, member, now)).fetchone()[0]
        following=next_rank(config,rank)
        target=following["id"] if following and (following["application"] or "catalog" in config) else 0
        custom="catalog" in config
        required = config["thresholds"].get(str(target), 0) if not custom else 0
        options=catalog_of(config)
        applicable = target and following["application"]
        rules=following["rules"] if following else ()
        joined=db.execute("""SELECT min(decided) FROM recruitment WHERE guild=? AND member=?
                              AND status='accepted'""",(guild,member)).fetchone()[0]
        if joined is None and rank==options["initial"]:
            joined=since
        settings = db.execute("SELECT data FROM settings WHERE guild=?", (guild,)).fetchone()
        zone = json.loads(settings[0]).get("zone", "Europe/Moscow") if settings else "Europe/Moscow"
        checks=[criterion_progress(db,guild,member,rule,since=since,joined=joined,blocks=blocks,now=now,zone=zone)
                for rule in rules] if custom else []
        reason = ""
        if not config["enabled"]:
            reason = "Повышения отключены на этом сервере."
        elif config["family"] not in roles:
            reason = "Требуется семейная роль."
        elif custom and len(matching_ranks(config,roles))>1:
            reason="У участника несколько ранговых ролей. Требуется проверка."
        elif not target:
            reason = "Максимальный ранг." if custom and rank else "Для текущего ранга заявка недоступна."
        elif not applicable:
            reason = "Назначается руководством."
        elif db.execute("SELECT 1 FROM rc12_rank_operations WHERE guild=? AND status='sync'",(guild,)).fetchone():
            reason = "Ранговые роли ожидают сверки."
        elif blocks:
            reason = "Есть действующее блокирующее взыскание."
        elif required and since is None:
            reason = "Начало отсчёта не установлено."
        elif count < required:
            reason = f"Не хватает мероприятий · {count}/{required}."
        elif (blocked:=next((row for row in checks if row["status"] in ("failed","unknown")),None)):
            reason=f"{blocked['title']} · "+("нет подтверждённых данных" if blocked["status"]=="unknown" else "условие не выполнено")
        return dict(rank=rank, role=role, target=target, since=since, joined=joined, count=count, required=required,
                    blocks=blocks, reason=reason, revision=config["revision"],catalog_revision=options["revision"],
                    rank_name=(rank_row(config,rank) or {"name":RANKS[0]})["name"],
                    target_name=following["name"] if target else "", checks=checks,duties=bool(target and following["duties"]))

    def people_progress(self, guild, member, roles, now=None):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            return self._rc11_progress(db, guild, member, roles, int(time.time()) if now is None else now)

    @staticmethod
    def _rc11_promotion(db, guild, number):
        row = db.execute("SELECT * FROM rc11_promotions WHERE guild=? AND id=?", (guild, number)).fetchone()
        if row is None:
            raise ValueError("Заявка не найдена на этом сервере.")
        return dict(row)

    def promotion(self, guild, number):
        with self.db() as db:
            return self._rc11_promotion(db, guild, number)

    def promotion_proof(self, guild, number, index=None):
        with self.db() as db:
            if index is None:
                return [row[0] for row in db.execute("""
                    SELECT proof.position FROM rc13_promotion_proof AS proof
                    JOIN rc11_promotions AS request ON request.id=proof.promotion
                    WHERE request.guild=? AND request.id=? ORDER BY proof.position
                """, (guild, number))]
            row = db.execute("""
                SELECT proof.image FROM rc13_promotion_proof AS proof
                JOIN rc11_promotions AS request ON request.id=proof.promotion
                WHERE request.guild=? AND request.id=? AND proof.position=?
            """, (guild, number, index)).fetchone()
            return row[0] if row else None

    def promotion_current(self, guild, member):
        with self.db() as db:
            row = db.execute("SELECT * FROM rc11_promotions WHERE guild=? AND member=? ORDER BY id DESC LIMIT 1",
                             (guild, member)).fetchone()
            return dict(row) if row else None

    def promotion_queue(self, guild):
        with self.db() as db:
            return [dict(row) for row in db.execute("""SELECT * FROM rc11_promotions WHERE guild=? AND
                (state='sync' OR changed IS NULL) ORDER BY id LIMIT 25""", (guild,))]

    def promotion_submit(self, guild, member, roles, direction, reason, now=None):
        reason = clean_text(reason, 650, "Обоснование")
        now = int(time.time()) if now is None else now
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            progress = self._rc11_progress(db, guild, member, roles, now)
            if progress["reason"]:
                raise ValueError(progress["reason"])
            target = progress["target"]
            if (progress["duties"] and direction not in ("caller", "recruiter", "both")) or (not progress["duties"] and direction):
                raise ValueError("Укажите направление заявки.")
            if db.execute("""SELECT 1 FROM rc11_promotions WHERE guild=? AND member=?
                            AND state IN ('pending','sync')""", (guild, member)).fetchone():
                raise ValueError("У вас уже есть активная заявка.")
            number = db.execute("""INSERT INTO rc11_promotions(guild,member,rank,direction,reason,stamp,revision)
                       VALUES(?,?,?,?,?,?,?)""", (guild, member, target, direction, reason, now, progress["revision"])).lastrowid
            db.execute("""INSERT INTO rc12_promotion_snapshots(promotion,current_rank,target_rank,catalog_revision,requirements)
                       VALUES(?,?,?,?,?)""",(number,progress["rank"],target,progress["catalog_revision"],json.dumps(progress,ensure_ascii=False)))
            self._rc11_audit(db, guild, "promotion", member, member, "Подана заявка на повышение", str(target), now)
            return number

    def promotion_decide(self, guild, number, actor, action, detail="", *, plan=None, roles=(), now=None, proof=()):
        now = int(time.time()) if now is None else now
        if action == "reject":
            detail = clean_text(detail, 550, "Причина отказа")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._rc11_promotion(db, guild, number)
            candidate = row["member"]
            if row["state"] != "pending" or (actor == candidate) != (action == "cancel"):
                raise ValueError("Действие недоступно для этой заявки.")
            config = self._rc11_config(db, guild, "promotion")
            rank=rank_row(config,row["rank"])
            rules=[rule for rule in rank["rules"] if rule.get("enabled",True)] if rank else []
            needs_recommendation=any(rule["kind"]=="recommend" for rule in rules)
            if action == "recommend":
                if not config["enabled"] or not needs_recommendation or row["recommended"] is not None:
                    raise ValueError("Для заявки нельзя сохранить рекомендацию.")
                db.execute("UPDATE rc11_promotions SET recommended=?,changed=NULL WHERE id=?", (actor, number))
                self._rc11_audit(db, guild, "promotion", actor, candidate, "Дана рекомендация", str(row["rank"]), now)
                return
            if action == "accept":
                progress = self._rc11_progress(db, guild, candidate, roles, now)
                if row["rank"] != progress["target"]:
                    raise ValueError("Текущий ранг изменился. Нужна актуальная заявка.")
                if progress["reason"]:
                    raise ValueError(progress["reason"])
                if needs_recommendation and not row["recommended"]:
                    raise ValueError("Требуется рекомендация старшего состава.")
                if not plan or plan["revision"] != config["revision"]:
                    raise ValueError("Настройки изменились. Проверьте условия заново.")
                snapshot=db.execute("SELECT * FROM rc12_promotion_snapshots WHERE promotion=?",(number,)).fetchone()
                if snapshot and snapshot["current_rank"]!=progress["rank"]:
                    raise ValueError("Исходный ранг изменился. Нужна актуальная заявка.")
                if "catalog" in config:
                    if plan.get("catalog_revision")!=progress["catalog_revision"]:
                        raise ValueError("Правила изменились. Проверьте требования заново.")
                    manual=[rule for rule in rules if rule["kind"]=="manual"]
                    evidence=plan.get("evidence",{})
                    required_images = [index for index, rule in enumerate(manual) if rule.get("evidence", "").endswith("image")]
                    if len(proof) != len(required_images):
                        raise ValueError("Прикрепите по одному скриншоту на каждое ручное условие с изображением.")
                    from .evidence import screenshot
                    for index, image in zip(required_images, proof):
                        db.execute("INSERT INTO rc13_promotion_proof VALUES(?,?,?)", (number, index, screenshot(image)))
                    for index,rule in enumerate(manual):
                        answer=evidence.get(str(index))
                        mode=rule.get("evidence","check").removesuffix("_image")
                        if (mode=="check" and answer is not True or mode=="number" and type(answer) is not int
                                or mode=="text" and not isinstance(answer,str)):
                            raise ValueError("Подтвердите каждое ручное условие.")
                    db.execute("UPDATE rc12_promotion_snapshots SET evidence=? WHERE promotion=?",
                               (json.dumps(evidence,ensure_ascii=False),number))
                detail = clean_text(detail, 550, "Подтверждение ручных условий")
            status = {"cancel": "cancelled", "reject": "rejected", "accept": "sync"}.get(action)
            if status is None:
                raise ValueError("Неизвестное решение.")
            db.execute("UPDATE rc11_promotions SET state=?,reviewer=?,decision=?,plan=?,changed=NULL WHERE id=?",
                       (status, actor, detail, json.dumps(plan) if plan else None, number))
            self._rc11_audit(db, guild, "promotion", actor, candidate,
                            {"sync": "Начато назначение ранга", "cancelled": "Заявка отменена",
                             "rejected": "В повышении отказано"}[status], detail, now)

    def promotion_link(self, guild, number, channel, message, *, snapshot):
        with self.db() as db:
            db.execute("""UPDATE rc11_promotions SET channel=?,message=?,changed=
                          CASE WHEN state=? AND recommended IS ? THEN ? ELSE NULL END WHERE guild=? AND id=?""",
                       (channel, message, snapshot["state"], snapshot["recommended"], int(time.time()), guild, number))

    def promotion_synced(self, guild, number, actual, *, conflict=False, now=None):
        now = int(time.time()) if now is None else now
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._rc11_promotion(db, guild, number)
            if row["state"] != "sync":
                return
            plan = json.loads(row["plan"])
            candidate, actor = row["member"], row["reviewer"]
            actual = set(actual)
            if not conflict:
                if not set(plan["add"]) <= actual or set(plan["remove"]) & actual or plan["family"] not in actual:
                    raise ValueError("Discord ещё не подтвердил назначение роли.")
                db.execute("INSERT OR REPLACE INTO rc11_seniority VALUES(?,?,?,?,?)",
                           (guild, candidate, row["rank"], plan["target"], now))
            state = "conflict" if conflict else "accepted"
            db.execute("UPDATE rc11_promotions SET state=?,changed=NULL WHERE id=?", (state, number))
            self._rc11_audit(db, guild, "promotion", actor, candidate,
                            "Требуется проверка изменения ролей" if conflict else "Ранг назначен и подтверждён",
                            str(row["rank"]), now)

    @staticmethod
    def _rc11_sanction(db, guild, number):
        row = db.execute("SELECT * FROM rc11_sanctions WHERE guild=? AND id=?", (guild, number)).fetchone()
        if row is None:
            raise ValueError("Взыскание недоступно.")
        return dict(row) | {"terms": json.loads(row["terms"])}

    def discipline_counts(self, guild, member=None):
        with self.db() as db:
            result=db.execute("""SELECT count(*) AS active,
                coalesce(sum((SELECT count(*) FROM rc11_claims c WHERE c.sanction=s.id AND c.state='pending')),0) AS pending
                FROM rc11_sanctions s WHERE s.guild=? AND (? IS NULL OR s.member=?) AND s.state='active'
                AND (s.ends IS NULL OR s.ends>?)""",(guild,member,member,int(time.time()))).fetchone()
            return dict(result)

    def sanction(self, guild, number):
        with self.db() as db:
            return self._rc11_sanction(db, guild, number)

    def sanctions(self, guild, member=None, *, active=False, offset=0):
        with self.db() as db:
            return [dict(row) | {"terms": json.loads(row["terms"])} for row in db.execute("""
                SELECT * FROM rc11_sanctions WHERE guild=? AND (? IS NULL OR member=?)
                AND (?=0 OR (state='active' AND (ends IS NULL OR ends>?))) ORDER BY id DESC LIMIT 9 OFFSET ?""",
                (guild, member, member, active, int(time.time()), max(0, offset)))]

    def sanction_issue(self, guild, actor, member, template, reason, overrides, revision, *, now=None, operation=None):
        now = int(time.time()) if now is None else now
        reason = clean_text(reason, 650, "Причина взыскания")
        positive(template, 2, "Вид взыскания", minimum=0)
        if actor == member:
            raise ValueError("Нельзя выдать взыскание себе.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if operation:
                previous=db.execute("SELECT sanction FROM rc11_sanction_receipts WHERE guild=? AND actor=? AND operation=?",
                                    (guild,actor,operation)).fetchone()
                if previous:
                    return previous[0]
            config = self._rc11_config(db, guild, "discipline")
            if not config["enabled"] or config["revision"] != revision:
                raise ValueError("Настройки взысканий изменились. Откройте форму заново.")
            terms = sanction_terms(overrides, config["templates"][template])
            ends = now + terms["days"] * 86400 if terms["days"] else None
            number = db.execute("""INSERT INTO rc11_sanctions(guild,member,actor,reason,stamp,ends,terms)
                                  VALUES(?,?,?,?,?,?,?)""",
                                (guild, member, actor, reason, now, ends, json.dumps(terms, ensure_ascii=False))).lastrowid
            if operation:
                db.execute("INSERT INTO rc11_sanction_receipts VALUES(?,?,?,?)",(guild,actor,operation,number))
            db.execute("INSERT INTO rc13_discipline_dm(sanction) VALUES(?)", (number,))
            self._rc11_audit(db, guild, "discipline", actor, member, "Выдано взыскание", terms["title"], now)
            return number

    def discipline_dm_pending(self, guild):
        with self.db() as db:
            return [row[0] for row in db.execute("""SELECT n.sanction FROM rc13_discipline_dm n
                JOIN rc11_sanctions s ON s.id=n.sanction WHERE s.guild=? AND n.state='pending'
                ORDER BY n.sanction LIMIT 10""", (guild,))]

    def discipline_dm_claim(self, guild, number):
        with self.db() as db:
            return bool(db.execute("""UPDATE rc13_discipline_dm SET state='uncertain'
                WHERE sanction=? AND state='pending'
                AND EXISTS(SELECT 1 FROM rc11_sanctions WHERE id=? AND guild=?)""",
                (number, number, guild)).rowcount)

    def discipline_dm_record(self, guild, number, state, message=None):
        if state not in ("delivered", "forbidden"):
            raise ValueError("Неизвестное состояние доставки.")
        with self.db() as db:
            db.execute("""UPDATE rc13_discipline_dm SET state=?,message=?
                WHERE sanction=? AND state='uncertain'
                AND EXISTS(SELECT 1 FROM rc11_sanctions WHERE id=? AND guild=?)""",
                (state, message, number, number, guild))

    def discipline_dm_status(self, guild, number):
        with self.db() as db:
            row = db.execute("""SELECT n.state,n.message FROM rc13_discipline_dm n
                JOIN rc11_sanctions s ON s.id=n.sanction WHERE s.guild=? AND n.sanction=?""",
                (guild, number)).fetchone()
            return dict(row) if row else None

    @staticmethod
    def _rc11_close_sanction(db, case, actor, now, state, detail):
        db.execute("UPDATE rc11_sanctions SET state=?,closed_by=?,closed_at=?,decision=? WHERE id=?",
                   (state, actor, now, detail, case["id"]))
        db.execute("""UPDATE rc11_claims SET state='closed',changed=? WHERE sanction=? AND state='pending'""",
                   (now, case["id"]))
        Personnel._rc11_audit(db, case["guild"], "discipline", actor, case["member"],
                            {"removed": "Взыскание снято", "expired": "Взыскание истекло",
                             "fulfilled": "Взыскание погашено"}[state], detail, now)

    def sanctions_expire(self, guild, now=None):
        now = int(time.time()) if now is None else now
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            for row in db.execute("""SELECT * FROM rc11_sanctions WHERE guild=? AND state='active'
                                     AND ends<=?""", (guild, now)).fetchall():
                self._rc11_close_sanction(db, row, None, now, "expired", "Срок истёк")

    @staticmethod
    def _rc11_live_case(db, guild, number, now):
        row = Personnel._rc11_sanction(db, guild, number)
        if row["state"] != "active" or row["ends"] is not None and row["ends"] <= now:
            raise ValueError("Взыскание уже закрыто или истекло.")
        return row

    def sanction_remove(self, guild, number, actor, detail, *, now=None):
        now = int(time.time()) if now is None else now
        detail = clean_text(detail, 650, "Причина снятия")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            case = self._rc11_live_case(db, guild, number, now)
            if actor == case["member"]:
                raise ValueError("Нельзя снять собственное взыскание.")
            self._rc11_close_sanction(db, case, actor, now, "removed", detail)

    def sanction_claim(self, guild, number, actor, kind, amount, note, *, now=None, evidence=None):
        if kind == "transfer":
            from .evidence import screenshot
            evidence = screenshot(evidence)
        else:
            evidence = None
        now = int(time.time()) if now is None else now
        note = clean_text(note, 550, "Комментарий", minimum=int(kind == "appeal"))
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            case = self._rc11_live_case(db, guild, number, now)
            config = self._rc11_config(db, guild, "discipline")
            if not config["enabled"] or actor != case["member"]:
                raise ValueError("Действие недоступно для этого взыскания.")
            if kind == "transfer" and case["terms"]["early"]:
                pending = db.execute("""SELECT coalesce(sum(amount),0) FROM rc11_claims
                    WHERE sanction=? AND kind='transfer' AND state='pending'""", (number,)).fetchone()[0]
                remaining = case["terms"]["amount"] - case["confirmed"] - pending
                if remaining <= 0:
                    raise ValueError("Остаток уже передан на проверку.")
                amount = positive(amount, remaining, "Количество ресурсов")
            elif kind == "appeal" and config["appeals"]:
                if db.execute("SELECT 1 FROM rc11_claims WHERE sanction=? AND kind='appeal' AND state='pending'",
                              (number,)).fetchone():
                    raise ValueError("Апелляция уже на рассмотрении.")
                amount = 0
            else:
                raise ValueError("Это действие выключено для взыскания.")
            claim = db.execute("INSERT INTO rc11_claims(sanction,kind,amount,note,stamp) VALUES(?,?,?,?,?)",
                               (number, kind, amount, note, now)).lastrowid
            if evidence is not None:
                db.execute("INSERT INTO rc13_discipline_evidence VALUES(?,?)", (claim, evidence))
            self._rc11_audit(db, guild, "discipline", actor, actor,
                            "Подана апелляция" if kind == "appeal" else "Передача ожидает проверки", "", now)
            return claim

    def sanction_evidence(self, guild, claim):
        with self.db() as db:
            row = db.execute("""SELECT e.image FROM rc13_discipline_evidence e
                JOIN rc11_claims c ON c.id=e.claim JOIN rc11_sanctions s ON s.id=c.sanction
                WHERE s.guild=? AND e.claim=?""", (guild, claim)).fetchone()
            return row[0] if row else None

    def sanction_claims(self, guild, *, sanction=None, pending=False, offset=0, kinds=None):
        with self.db() as db:
            return [dict(row) for row in db.execute("""SELECT c.*,s.member FROM rc11_claims c
                JOIN rc11_sanctions s ON s.id=c.sanction WHERE s.guild=? AND (? IS NULL OR c.sanction=?)
                AND (?=0 OR c.state='pending') AND (? IS NULL OR c.kind IN (SELECT value FROM json_each(?)))
                ORDER BY c.id DESC LIMIT 9 OFFSET ?""",
                (guild, sanction, sanction, pending, None if kinds is None else 1, json.dumps(kinds), max(0, offset)))]

    def sanction_review(self, guild, number, actor, approve, detail, *, amount=None, now=None, kind=None):
        now = int(time.time()) if now is None else now
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            claim = db.execute("""SELECT c.* FROM rc11_claims c JOIN rc11_sanctions s ON c.sanction=s.id
                                  WHERE s.guild=? AND c.id=? AND c.state='pending'""", (guild, number)).fetchone()
            if not claim or (kind is not None and claim["kind"] != kind):
                raise ValueError("Отчёт уже обработан или недоступен.")
            case = self._rc11_live_case(db, guild, claim["sanction"], now)
            if actor == case["member"]:
                raise ValueError("Нельзя проверять собственный отчёт или апелляцию.")
            adjusted = amount is not None
            detail = clean_text(detail, 550, "Причина решения",
                                minimum=int(not approve or adjusted or claim["kind"] == "appeal"))
            verified = claim["amount"]
            if claim["kind"] == "transfer" and approve:
                pending = db.execute("""SELECT coalesce(sum(amount),0) FROM rc11_claims
                    WHERE sanction=? AND kind='transfer' AND state='pending' AND id<>?""",
                                     (case["id"], number)).fetchone()[0]
                verified = positive(amount if adjusted else verified,
                                    case["terms"]["amount"] - case["confirmed"] - pending, "Проверенное количество")
            db.execute("""UPDATE rc11_claims SET state=?,amount=?,reviewer=?,decision=?,changed=? WHERE id=?""",
                       ("approved" if approve else "rejected", verified, actor, detail, now, number))
            if claim["kind"] == "transfer" and approve:
                total = case["confirmed"] + verified
                db.execute("UPDATE rc11_sanctions SET confirmed=? WHERE id=?", (total, case["id"]))
                if total == case["terms"]["amount"]:
                    self._rc11_close_sanction(db, case, actor, now, "fulfilled", "Передача подтверждена полностью")
            self._rc11_audit(db, guild, "discipline", actor, case["member"],
                            "Решение по апелляции" if claim["kind"] == "appeal" else "Решение по передаче",
                            ("Подтверждено" if approve else "Отклонено") + (f" · {detail}" if detail else ""), now)
