"""Per-server rank catalog and repeatable evaluation of promotion requirements."""
import json
import math
import time
from datetime import datetime, time as midnight, timedelta
from zoneinfo import ZoneInfo

NAMES = ("Без назначенного ранга", "Новичок", "Участник", "Боец", "Проверенный",
         "Старший состав", "Коллер/Рекрут", "Помощник", "Дэп", "Лидер")
LEGACY_MANUAL = {
    2: ("Фамилия Крамер", "Активность в игре", "Соблюдение правил"),
    3: ("Уровень персонажа ≥ 11", "Активность в игре и Discord", "Хорошая репутация"),
    4: ("Помощь новичкам и участникам", "Инициатива"),
    5: ("Помощь в организации", "Лидерские качества и ответственность", "Доверие"),
    6: ("Обязанности и готовность подтверждены руководством",),
}
METRICS = {"visits": "Все посещения", "regular": "Обычные сборы", "capt": "Капты",
           "rate": "Процент посещаемости", "family_days": "Дней в семье", "rank_days": "Дней в ранге",
           "clear": "Нет блокирующего взыскания", "manual": "Ручная проверка",
           "recommend": "Рекомендация старшего состава", "leader": "Решение руководства"}
PERIODS = {"rank": "С получения ранга", "family": "С вступления в семью", "all": "Вся история",
           "days": "Последние дни", "cycle": "Цикл от получения ранга", "cycle_first": "Цикл от первого посещения", "cycle_week": "Цикл от календарной недели", "statistics": "Текущий статистический период"}
OPS = {">=": "Не менее", "<=": "Не более", "=": "Равно"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS rc12_rank_catalog(
    guild INTEGER PRIMARY KEY, revision INTEGER NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rc12_rank_operations(
    guild INTEGER NOT NULL, operation TEXT NOT NULL, actor INTEGER NOT NULL, revision INTEGER NOT NULL,
    data TEXT NOT NULL, players TEXT NOT NULL, status TEXT NOT NULL, stamp INTEGER NOT NULL,
    PRIMARY KEY(guild,operation));
CREATE UNIQUE INDEX IF NOT EXISTS rc12_one_rank_operation ON rc12_rank_operations(guild) WHERE status='sync';
CREATE TABLE IF NOT EXISTS rc12_promotion_snapshots(
    promotion INTEGER PRIMARY KEY REFERENCES rc11_promotions(id) ON DELETE CASCADE,
    current_rank INTEGER, target_rank INTEGER NOT NULL, catalog_revision INTEGER NOT NULL,
    requirements TEXT, evidence TEXT);
CREATE TABLE IF NOT EXISTS rc12_publication_keys(
    guild INTEGER NOT NULL, actor INTEGER NOT NULL, key TEXT NOT NULL,
    publication INTEGER NOT NULL REFERENCES rc11_publications(id) ON DELETE CASCADE,
    PRIMARY KEY(guild,actor,key));
"""


def legacy_catalog(config):
    rows = []
    for identifier, title in enumerate(NAMES[1:],1):
        rules = []
        if threshold := config.get("thresholds",{}).get(str(identifier)):
            rules.append(dict(title="Семейные мероприятия",kind="visits",period="rank",threshold=threshold))
        rules.extend(dict(title=title,kind="manual") for title in LEGACY_MANUAL.get(identifier,()))
        if identifier==4:
            rules.append(dict(title=METRICS["recommend"],kind="recommend"))
        if identifier==5:
            rules.append(dict(title=METRICS["leader"],kind="leader"))
        rows.append(dict(id=identifier,name=title,role=config.get("ranks",{}).get(str(identifier),0),
                         application=2<=identifier<=6,duties=identifier==6, archived=False,rules=rules))
    return {"revision":0,"initial":1,"next_id":10,"rows":rows}


def catalog_of(config):
    return config.get("catalog") or legacy_catalog(config)


def active_ranks(config):
    return [row for row in catalog_of(config)["rows"] if not row["archived"]]


def rank_row(config, identifier):
    return next((row for row in catalog_of(config)["rows"] if row["id"]==identifier),None)


def rank_title(config, identifier):
    row=rank_row(config,identifier)
    return row["name"] if row else NAMES[0]


def rank_position(config, identifier):
    return next((index for index,row in enumerate(active_ranks(config),1) if row["id"]==identifier),0)


def matching_ranks(config,roles):
    return [row["id"] for row in active_ranks(config) if row["role"] and row["role"] in roles]


def next_rank(config,current):
    ranks=active_ranks(config)
    position=rank_position(config,current)
    return ranks[position] if 0<position<len(ranks) else None


def _text(value, maximum, label, *, empty=False):
    if not isinstance(value,str) or not (0 if empty else 1)<=len(value.strip())<=maximum:
        raise ValueError(f"Заполните поле «{label}» до {maximum} символов.")
    return value.strip()


def _integer(value, maximum, label, minimum=0):
    if type(value) is not int or not minimum<=value<=maximum:
        raise ValueError(f"{label} · целое число от {minimum} до {maximum}.")
    return value


def normalize_rule(rule):
    kind=rule.get("kind")
    period=rule.get("period","rank")
    operator=rule.get("operator",">=")
    evidence=rule.get("evidence","check")
    if kind not in METRICS or period not in PERIODS or operator not in OPS or evidence not in ("check","number","text","image","check_image","number_image","text_image"):
        raise ValueError("Выберите поддерживаемый вид, период, сравнение и проверку.")
    if period in ("cycle", "cycle_first", "cycle_week") and (kind not in ("visits", "regular", "capt") or operator != ">="):
        raise ValueError("Цикл доступен только для количества посещений со сравнением «Не менее».")
    threshold = _integer(rule.get("threshold", 0), 100 if kind == "rate" else 100000, "Порог",
                         minimum=int(period in ("cycle", "cycle_first", "cycle_week")))
    normalized = dict(title=_text(rule.get("title"),100,"Требование"),kind=kind,period=period,operator=operator,
                evidence=evidence, days=_integer(rule.get("days",30),3650,"Дней",1),
                threshold=threshold,
                detail=_text(rule.get("detail",""),400,"Описание",empty=True),
                enabled=rule.get("enabled",True) is True)
    if period in ("cycle", "cycle_first", "cycle_week") and rule.get("retain") is True:
        normalized["retain"] = True
    return normalized


def normalize_catalog(data, before, guild, reserved_roles=()):
    if not isinstance(data,dict) or not isinstance(data.get("rows"),list) or any(
            not isinstance(row,dict) for row in data["rows"]):
        raise ValueError("Передайте список рангов в порядке иерархии.")
    existing={row["id"]:row for row in before["rows"]}
    result=[]
    successor=before["next_id"]
    used=set()
    seen_roles={role for role in reserved_roles if role} | {guild}
    names=set()
    for row in data["rows"]:
        identifier=row.get("id")
        if identifier is None:
            identifier=successor
            successor+=1
        elif type(identifier) is not int or identifier not in existing or existing[identifier]["archived"] or identifier in used:
            raise ValueError("Каталог изменился. Загрузите действующие ранги.")
        used.add(identifier)
        name=_text(row.get("name"),80,"Название ранга")
        if name.casefold() in names:
            raise ValueError("Названия рангов должны различаться.")
        names.add(name.casefold())
        role=_integer(row.get("role",0),2**63-1,"ID роли")
        if role and role in seen_roles:
            raise ValueError("Роль ранга уже используется или является общей ролью сервера.")
        if role:
            seen_roles.add(role)
        rules=row.get("rules",[])
        if not isinstance(rules,list) or any(not isinstance(item,dict) for item in rules):
            raise ValueError("Укажите требования по порядку.")
        result.append(dict(id=identifier,role=role,name=name,application=row.get("application") is True,
                           duties=row.get("duties") is True,archived=False,rules=[normalize_rule(rule) for rule in rules]))
    if not result:
        raise ValueError("В каталоге должен оставаться хотя бы один ранг.")
    initial=data.get("initial")
    if type(initial) is not int or initial not in used:
        raise ValueError("Выберите действующий начальный ранг рекрутинга.")
    for identifier, previous in existing.items():
        if identifier not in used:
            result.append(previous | {"archived":True})
    return {"revision":before["revision"]+1,"initial":initial,"next_id":successor,"rows":result}


def calendar_cycle(zone, since, days, now, spans):
    tz = ZoneInfo(zone)
    rank_day = datetime.fromtimestamp(since, tz).date()
    monday = rank_day - timedelta(days=rank_day.weekday())

    def index(stamp):
        paused = sum(max(0, min(stamp, end) - start) for start, end in spans)
        local_day = datetime.fromtimestamp(stamp - paused, tz).date()
        return (local_day - monday).days // days

    def boundary(position, *, deadline):
        day = monday + timedelta(days=position * days)
        wall = max(since, int(datetime.combine(day, midnight.min, tz).timestamp()))
        for start, end in spans:
            if start < wall or (deadline and start == wall):
                wall += end - start
        return wall

    current = index(now)
    start = boundary(current, deadline=False)
    end = boundary(current+1, deadline=True)
    paused = any(begin <= now < finish for begin, finish in spans)
    left = end - now - sum(max(0, finish - max(now, begin)) for begin, finish in spans)
    return start, end, paused, left, index


def criterion_progress(db,guild,member,rule,*,since,joined,blocks,now,zone="UTC"):
    kind=rule["kind"]
    period=rule.get("period","rank")
    days=rule.get("days",30)
    if not rule.get("enabled",True):
        return rule | {"value":None,"status":"disabled"}
    if kind in ("manual","recommend","leader"):
        return rule | {"value":None,"status":"review"}
    if kind=="clear":
        return rule | {"value":blocks,"status":"passed" if not blocks else "failed"}
    cycle = {}
    if period in ("cycle", "cycle_first", "cycle_week"):
        if since is None or now < since:
            value = None
        else:
            from .leave import pause_spans, promotion_clock
            cutoff = since
            if rule.get("retain") and db is not None:
                reviewed = db.execute("""SELECT MAX(stamp) FROM rc11_audit WHERE guild=? AND member=?
                    AND area='promotion' AND action='В повышении отказано'""", (guild, member)).fetchone()[0]
                cutoff = max(since, reviewed + 1 if reviewed is not None else since)
            marks = (attendance_marks(db, guild, member, kind, since, now)
                     if period == "cycle_first" or rule.get("retain") else None)
            anchor = marks[0] if period == "cycle_first" and marks else since
            if period == "cycle_first" and not marks:
                return rule | {"value": 0, "status": "failed", "cycle_waiting": True}
            length = days * 86400
            spans = pause_spans(db, guild, member, anchor, now) if rule.get("retain") or period == "cycle_week" else ()
            if period == "cycle_week":
                start, deadline, paused, remaining, cohort_index = calendar_cycle(zone, since, days, now, spans)
            else:
                start, deadline, paused, remaining = promotion_clock(db, guild, member, anchor, now, length)

                def cohort_index(mark):
                    paused_time = sum(max(0, min(mark, end) - begin) for begin, end in spans)
                    return (mark - anchor - paused_time) // length
            cycle = {"cycle_start": start, "cycle_deadline": deadline, "cycle_paused": paused,
                     "cycle_remaining": remaining}
            if rule.get("retain"):
                cohorts = {}
                for mark in marks:
                    if mark < max(anchor, cutoff):
                        continue
                    cohort = cohort_index(mark)
                    cohorts[cohort] = cohorts.get(cohort, 0) + 1
                value = sum(mark >= max(start, cutoff) for mark in marks)
                if max(cohorts.values(), default=0) >= rule["threshold"]:
                    return rule | cycle | {"value": max(cohorts.values()), "status": "passed", "cycle_retained": True}
            else:
                value = attendance_requirement(db, guild, member, kind, "cycle", start, now)
    elif kind in ("family_days","rank_days"):
        stamp=joined if kind=="family_days" else since
        value=math.floor(max(0,now-stamp)/86400) if stamp is not None else None
    else:
        start={"rank":since,"family":joined,"all":0,"days":now-days*86400}.get(period)
        if period=="statistics":
            start=db.execute("SELECT coalesce(max(stamp),0)-1 FROM rc4_periods WHERE guild=?",(guild,)).fetchone()[0]
        value=None if start is None else attendance_requirement(db,guild,member,kind,period,start,now)
    target=rule.get("threshold",0)
    operator=rule.get("operator",">=")
    passed=value is not None and ((operator==">=" and value>=target) or (operator=="<=" and value<=target) or
                                  (operator=="=" and value==target))
    return rule | cycle | {"value":value,"status":"unknown" if value is None else "passed" if passed else "failed"}


def attendance_events(db, guild, member, kind, start, now, *, statistics, inclusive):
    return db.execute("""SELECT e.id, coalesce(e.completed_at,e.starts) AS stamp FROM rc6_visible_events e
        WHERE e.guild=:guild AND e.state='completed' AND coalesce(e.completed_at,e.starts)>:start-:inclusive
        AND coalesce(e.completed_at,e.starts)<=:end AND (:kind NOT IN ('regular','capt') OR e.event_type=:kind)
        AND NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=e.id)
        AND NOT EXISTS(SELECT 1 FROM purged_events p WHERE p.event=e.id)
        AND (:statistics=0 OR NOT EXISTS(SELECT 1 FROM statistics_reset x WHERE x.event=e.id))
        AND NOT EXISTS(SELECT 1 FROM rc5_stat_exclusions x WHERE x.guild=e.guild AND x.subject=e.id
            AND x.category=e.event_type AND x.member IN (0,:member))
        ORDER BY stamp, e.id""", dict(guild=guild,member=member,start=start,end=now,kind=kind,
                                      statistics=statistics,inclusive=int(inclusive)))


def attendance_marks(db, guild, member, kind, start, now):
    from .attendance_scope import scope_totals

    rows = attendance_events(db, guild, member, kind, start, now, statistics=False, inclusive=True)
    return [stamp for event, stamp in rows if member in scope_totals(db, event, member=member, statistics=True)[2]]


def attendance_requirement(db,guild,member,kind,period,start,now):
    from .attendance_scope import scope_totals

    events = attendance_events(db, guild, member, kind, start, now, statistics=period=="statistics" or kind=="rate",
                               inclusive=period=="cycle")
    eligible=attended=visits=0
    for event, _ in events:
        scope,marks_in_scope,marks=scope_totals(db,event,member=member,statistics=True)
        if kind=="rate" and scope is None:
            return None
        eligible+=scope or 0
        attended+=marks_in_scope or 0
        visits+=len(marks)
    if kind=="rate":
        return round(100*attended/eligible,2) if eligible else None
    return visits


class RankCatalog:
    def migrate_rank_catalog(self):
        with self.db() as db:
            db.executescript(SCHEMA)
            # Existing numeric rank IDs remain stable. Older decisions did not store a source rank
            # separately; preserve what is known without inventing a baseline or taking a new snapshot.
            db.execute("""INSERT OR IGNORE INTO rc12_promotion_snapshots(promotion,current_rank,target_rank,catalog_revision)
                           SELECT id,rank-1,rank,0 FROM rc11_promotions""")

    def rank_catalog(self,guild):
        return catalog_of(self.people_config(guild,"promotion"))

    @staticmethod
    def _rank_operation(db,guild,operation):
        record=db.execute("SELECT * FROM rc12_rank_operations WHERE guild=? AND operation=?",(guild,operation)).fetchone()
        return dict(record)|{"data":json.loads(record["data"]),"players":json.loads(record["players"])} if record else None

    def rank_operation(self,guild,operation=None):
        with self.db() as db:
            if operation is None:
                row=db.execute("SELECT operation FROM rc12_rank_operations WHERE guild=? AND status='sync'",(guild,)).fetchone()
                operation=row[0] if row else None
            return self._rank_operation(db,guild,operation)

    def prepare_rank_operation(self,guild,actor,operation,revision,config_revision,data,players):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if previous:=self._rank_operation(db,guild,operation):
                if previous["actor"]!=actor:
                    raise ValueError("Операция принадлежит другому оператору.")
                return previous
            if db.execute("SELECT 1 FROM rc12_rank_operations WHERE guild=? AND status='sync'",(guild,)).fetchone():
                raise ValueError("Есть незавершённая операция со сменой ролей.")
            config=self._rc11_config(db,guild,"promotion")
            current=catalog_of(config)
            if config["revision"]!=config_revision or current["revision"]!=revision:
                raise ValueError("Ранги или настройки изменились. Обновите редактор.")
            if db.execute("SELECT 1 FROM rc11_promotions WHERE guild=? AND state='sync'",(guild,)).fetchone():
                raise ValueError("Сначала завершите незаконченные назначения рангов.")
            merged=normalize_catalog(data,current,guild,(config["family"],config["caller"],config["recruiter"]))
            active={rank["id"] for rank in active_ranks({"catalog":merged})}
            pending=db.execute("SELECT DISTINCT rank FROM rc11_promotions WHERE guild=? AND state='pending'",(guild,))
            if any(row[0] not in active for row in pending):
                raise ValueError("Ранг используется в активной заявке. Рассмотрите её перед архивированием.")
            db.execute("INSERT INTO rc12_rank_operations VALUES(?,?,?,?,?,?,?,?)",
                       (guild,operation,actor,revision,json.dumps(merged,ensure_ascii=False),json.dumps(players),
                        "sync",int(time.time())))
            return self._rank_operation(db,guild,operation)

    def finish_rank_operation(self,guild,operation):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row=self._rank_operation(db,guild,operation)
            if not row or row["status"]!="sync":
                return row
            config=self._rc11_config(db,guild,"promotion")
            if catalog_of(config)["revision"]!=row["revision"]:
                raise ValueError("Каталог изменился. Проверьте журнал.")
            data=row["data"]
            db.execute("INSERT OR REPLACE INTO rc12_rank_catalog VALUES(?,?,?)",
                       (guild,data["revision"],json.dumps(data,ensure_ascii=False)))
            for player in row["players"]:
                if player["previous_id"]==player["rank_id"]:
                    db.execute("UPDATE rc11_seniority SET role=? WHERE guild=? AND member=? AND rank=?",
                               (player["add"],guild,player["member"],player["rank_id"]))
                else:
                    db.execute("INSERT OR REPLACE INTO rc11_seniority VALUES(?,?,?,?,?)",
                               (guild,player["member"],player["rank_id"],player["add"],int(time.time())))
            db.execute("UPDATE rc12_rank_operations SET status='saved' WHERE guild=? AND operation=?",(guild,operation))
            db.execute("UPDATE rc11_promotions SET changed=NULL WHERE guild=? AND state='pending'",(guild,))
            self._rc11_audit(db, guild, "administration", row["actor"], None, "Изменён каталог рангов",
                             f"Редакция {data['revision'] - 1} → {data['revision']}")
            return self._rank_operation(db,guild,operation)

    def promotion_snapshot(self,guild,number):
        with self.db() as db:
            row=db.execute("""SELECT x.* FROM rc12_promotion_snapshots x JOIN rc11_promotions p ON p.id=x.promotion
                              WHERE p.guild=? AND p.id=?""",(guild,number)).fetchone()
            if row:
                return dict(row)|{key:json.loads(row[key]) if row[key] else None for key in ("requirements","evidence")}

    def desktop_personnel_rows(self,guild,mode,before=None,limit=61):
        with self.db() as db:
            if mode=="promotions":
                query="""SELECT p.id,p.member,p.rank,p.state,p.stamp,p.channel,p.message,p.reason,p.direction
                    FROM rc11_promotions p WHERE p.guild=? AND (? IS NULL OR p.id<?) ORDER BY p.id DESC LIMIT ?"""
            elif mode=="sanctions":
                query="""SELECT id,member,stamp,state,reason,ends,confirmed,terms FROM rc11_sanctions
                    WHERE guild=? AND (? IS NULL OR id<?) ORDER BY id DESC LIMIT ?"""
            elif mode in ("transfer","appeal"):
                query="""SELECT c.id,s.member,c.stamp,c.state,c.amount,c.note,c.decision,s.terms
                    FROM rc11_claims c JOIN rc11_sanctions s ON s.id=c.sanction WHERE s.guild=?
                    AND (? IS NULL OR c.id<?) AND c.kind='%s' ORDER BY c.id DESC LIMIT ?""" % mode
            else:
                raise ValueError("Неизвестный раздел персонала.")
            return [dict(row) for row in db.execute(query,(guild,before,before,limit))]
