import csv
import hashlib
import json
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .registration import Registration
from .leave import LeaveData
from .custom_panels import CustomPanels
from .voice_audit import VoiceAuditData
from .event_operations import EventOperations
from .family_features import FamilyFeatures
from .workspace import WorkspaceData
from .multiguild import MultiGuild
from .rc3_data import RC3Data
from .rc4_data import RC4Data
from .capt_results import CaptResults, DEFAULT_RATE, DEFAULT_DAMAGE_RATE, OUTCOMES, whole
from .payouts import Payouts

DEFAULTS = {
    "zone": "Europe/Moscow", "intervals": [60, 30, 15, 5, 0],
    "theme": "Красный", "logo": "", "organizer_role": 0, "test": True,
    "capt_rate": DEFAULT_RATE, "capt_damage_rate": DEFAULT_DAMAGE_RATE, "capt_review_roles": [], "channels": {}, "access": {}, "check_before": 15, "check_after": 60,
    "auto_registration_close": False, "auto_check_close": True, "registration_close_before": 0, "statistics_roles": [],
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(guild INTEGER PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(
 id INTEGER PRIMARY KEY, guild INTEGER NOT NULL, channel INTEGER NOT NULL,
 organizer INTEGER NOT NULL, role INTEGER NOT NULL, title TEXT NOT NULL,
 description TEXT NOT NULL, starts INTEGER NOT NULL, place TEXT NOT NULL,
 kind TEXT NOT NULL, mandatory INTEGER NOT NULL, emergency INTEGER NOT NULL,
 state TEXT NOT NULL DEFAULT 'active', message INTEGER, revision INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS members(
 guild INTEGER, member INTEGER, name TEXT NOT NULL, PRIMARY KEY(guild, member)
);
CREATE TABLE IF NOT EXISTS roster(
 event INTEGER REFERENCES events, member INTEGER, PRIMARY KEY(event, member)
);
CREATE TABLE IF NOT EXISTS replies(
 event INTEGER REFERENCES events, member INTEGER, status TEXT NOT NULL,
 reason TEXT NOT NULL, PRIMARY KEY(event, member)
);
CREATE TABLE IF NOT EXISTS reply_history(
 event INTEGER REFERENCES events, member INTEGER, status TEXT, reason TEXT, recorded INTEGER
);
CREATE TABLE IF NOT EXISTS attendance(
 event INTEGER REFERENCES events, member INTEGER, confirmed_by INTEGER,
 PRIMARY KEY(event, member)
);
CREATE TABLE IF NOT EXISTS deliveries(
 event INTEGER REFERENCES events, revision INTEGER, slot TEXT, claimed INTEGER,
 PRIMARY KEY(event, revision, slot)
);
CREATE TABLE IF NOT EXISTS emergency(guild INTEGER PRIMARY KEY, sent INTEGER);
CREATE TABLE IF NOT EXISTS links(discord INTEGER PRIMARY KEY, telegram INTEGER UNIQUE);
CREATE TABLE IF NOT EXISTS codes(digest TEXT PRIMARY KEY, discord INTEGER UNIQUE, expires INTEGER);
"""


def parse_date(value, zone):
    local = datetime.strptime(value, "%d.%m.%Y %H:%M")
    tz = ZoneInfo(zone)
    first = local.replace(tzinfo=tz, fold=0)
    second = local.replace(tzinfo=tz, fold=1)
    if first.utcoffset() != second.utcoffset():
        raise ValueError("Это время неоднозначно или отсутствует в выбранном часовом поясе.")
    return int(first.timestamp())


def parse_event_time(value, zone, now=None):
    tz = ZoneInfo(zone)
    now = datetime.now(timezone.utc) if now is None else now
    local = now.astimezone(tz)
    value = " ".join(value.casefold().split())
    relative = re.fullmatch(r"через (?:(\d{1,5})(?: (мин(?:ут[аы]?)?|час(?:а|ов)?))?|(час))", value)
    if relative:
        number, unit, hour = relative.groups()
        minutes = (int(number) if number else 1) * (60 if hour or (unit or "").startswith("час") else 1)
        stamp = int(now.timestamp()) + minutes * 60
    else:
        match = re.fullmatch(r"(?:(сегодня|завтра|\d{1,2}\.\d{1,2}(?:\.\d{4})?) )?(\d{1,2}:\d{2})", value)
        if not match:
            raise ValueError("Введите, например, «Сегодня 20:30», «Через 15» или «08.12.2026 20:30».")
        day, clock = match.groups()
        if day in (None, "сегодня", "завтра"):
            target = local.date() + timedelta(days=day == "завтра")
            day = target.strftime("%d.%m.%Y")
        elif day.count(".") == 1:
            day += f".{local.year}"
        try:
            datetime.strptime(f"{day} {clock}", "%d.%m.%Y %H:%M")
        except ValueError:
            raise ValueError("Проверьте дату и время сбора.") from None
        stamp = parse_date(f"{day} {clock}", zone)
    if stamp <= now.timestamp():
        raise ValueError("Это время уже прошло. Уточните дату или укажите время в будущем.")
    return stamp


def registration_defaults(settings, starts):
    return {"check_before": settings["check_before"], "check_after": settings["check_after"],
            "closes": starts - settings["registration_close_before"] * 60
            if settings["auto_registration_close"] else starts, "extras": {"at_start": True}}


from .statistics_admin import StatisticsAdmin
from .family_hub_data import FamilyHubData


from .reset_rc6 import FullStatisticsReset
from .rc7_data import DiscordRC7Data
from .finance_admin import FinanceAdministration
from .personnel import Personnel
from .rank_catalog import RankCatalog
from .publications import Publications
from .private_requests import PrivateRequests


class Store(PrivateRequests, Registration, WorkspaceData, MultiGuild, EventOperations, FamilyFeatures, CaptResults, Payouts, RC3Data, RC4Data, StatisticsAdmin, FamilyHubData, FullStatisticsReset, DiscordRC7Data, FinanceAdministration, Personnel, Publications, RankCatalog, LeaveData, VoiceAuditData, CustomPanels):
    def __init__(self, path):
        self.path = path
        self.migrate()
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
        self.migrate_workspace()
        self.migrate_capt()
        self.migrate_payouts()
        self.migrate_rc3()
        self.migrate_rc4()
        self.migrate_rc5_statistics()
        self.migrate_rc6()
        self.migrate_rc7()
        self.migrate_personnel()
        self.migrate_leave()
        self.migrate_voice_audit()
        self.migrate_custom_panels()
        self.migrate_publications()
        self.migrate_rank_catalog()
        with self.db() as db:
            db.execute("""INSERT OR IGNORE INTO checkins(event,member,method,stamp)
                SELECT e.id,s.member,'attendance',s.registered_at FROM signups s
                JOIN events e ON e.id=s.event JOIN registration_extras x ON x.event=e.id
                WHERE e.state='active' AND e.event_type='regular' AND s.reserved=0
                AND json_extract(x.options,'$.rc4_finish_minutes') IN (5,10)
                AND EXISTS(SELECT 1 FROM action_log a WHERE a.event=e.id AND a.action='Запись на сбор вручную · '||s.member)
                AND NOT EXISTS(SELECT 1 FROM attendance_removals a WHERE a.event=e.id AND a.member=s.member)""")

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    def settings(self, guild):
        with self.db() as db:
            row = db.execute("SELECT data FROM settings WHERE guild=?", (guild,)).fetchone()
            data = json.loads(row[0]) if row else {}
            settings = DEFAULTS | {"reminders_enabled": "intervals" in data} | data
            promotion = self._rc11_config(db,guild,"promotion")
            if promotion["enabled"]:
                settings["personnel_duties"] = {name:promotion[name] for name in ("caller","recruiter")}
            channels = dict(settings["channels"])
            for key in ("public", "capt", "control", "voice", "capt_voice", "history", "stats", "dashboard", "audit"):
                if key in channels:
                    value = channels[key]
                    channels[key] = int(value) if isinstance(value, int) or isinstance(value, str) and value.isdecimal() else 0
            for key, names in (("public", ("public_channel_id", "announcement_channel_id")),
                               ("control", ("control_channel_id", "management_channel_id"))):
                if key not in channels:
                    for name in names:
                        value = channels.get(name) or settings.get(name)
                        if isinstance(value, int) and value > 0 or isinstance(value, str) and value.isdecimal():
                            channels[key] = int(value)
                            break
            return settings | {"channels": channels}

    def save_automation(self, guild, options, expected):
        from zoneinfo import ZoneInfo
        notifications = {"zone","intervals","private_reminders_enabled","test"}
        events = {"auto_registration_close","registration_close_before","auto_finish_regular","auto_finish_capt"}
        if (type(options) is not dict or type(expected) is not dict or options.keys() != expected.keys()
                or set(options) not in (notifications, events, notifications | events)):
            raise ValueError("Передайте полный раздел автоматизации.")
        for key, value in options.items():
            if key == "zone":
                try:
                    if not isinstance(value,str):
                        raise ValueError()
                    ZoneInfo(value)
                except (ValueError,KeyError) as exc:
                    raise ValueError("Проверьте часовой пояс IANA.") from exc
            elif key == "intervals":
                if (type(value) is not list or not 1 <= len(value) <= 20
                        or any(type(n) is not int or not 0 <= n <= 10080 for n in value)
                        or value != sorted(set(value),reverse=True)):
                    raise ValueError("Проверьте интервалы уведомлений.")
            elif key == "registration_close_before":
                if type(value) is not int or not 0 <= value <= 1440:
                    raise ValueError("Проверьте время закрытия регистрации.")
            elif type(value) is not bool:
                raise ValueError("Проверьте переключатели автоматизации.")
        self._write_settings(guild, options, expected)
        confirmed = self.settings(guild)
        if any(confirmed.get(k) != v for k,v in options.items()):
            raise ValueError("Запись не подтверждена. Перечитайте настройки.")
        return {k:confirmed[k] for k in options}

    def update_settings(self, guild, **updates):
        self._write_settings(guild, updates)

    def _write_settings(self, guild, updates, expected=None):
        if "capt_rate" in updates:
            whole(updates["capt_rate"], 1_000_000_000, "Укажите целую ставку от 0 до 1 000 000 000.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT data FROM settings WHERE guild=?", (guild,)).fetchone()
            data = json.loads(row[0]) if row else {}
            if expected is not None:
                current = DEFAULTS | data
                if any(current.get(k, False) != v for k,v in expected.items()):
                    raise ValueError("Настройки уже изменились. Скопируйте свой ввод и перечитайте раздел.")
            data.update(updates)
            db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (guild, json.dumps(data)))
            for kind in ("regular", "capt"):
                if updates.get("auto_finish_" + kind) is False:
                    db.execute("""UPDATE registration_extras SET options=json_remove(options,'$.auto_finish_due')
                                  WHERE json_type(options,'$.rc4_finish_minutes') IS NULL
                                  AND event IN (SELECT id FROM events WHERE guild=? AND event_type=? AND state='active')""",
                               (guild, kind))

    def create(self, *, guild, channel, organizer, role, title, description, starts,
               place, kind, mandatory, emergency, members, member_roles=None, registration=None, event_type="regular",
               request=None, preferences=None, capt_rates=None, publish_pending=False, audit_label=None):
        self.validate(title, description, starts, place, kind)
        if event_type not in ("regular", "capt"):
            raise ValueError("Неизвестный тип сбора.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM guild_registry WHERE guild=? AND disabled=1", (guild,)).fetchone():
                raise ValueError("Сервер отключён.")
            if request is not None:
                existing=db.execute("SELECT event FROM rc3_event_requests WHERE guild=? AND member=? AND request=?",
                                    (guild,organizer,request)).fetchone()
                if existing:
                    return existing[0]
            event = db.execute("SELECT MAX(value)+1 FROM (SELECT COALESCE(MAX(id),0) value FROM events "
                               "UNION ALL SELECT COALESCE(MAX(event),0) FROM purged_events)").fetchone()[0]
            db.execute("""
                INSERT INTO events(id,guild,channel,organizer,role,title,description,starts,place,kind,mandatory,emergency,event_type)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (event, guild, channel, organizer, role, title, description, starts, place,
                  kind, mandatory, emergency, event_type))
            db.executemany("INSERT OR REPLACE INTO members VALUES(?,?,?)",
                           ((guild, member, name) for member, name in members))
            db.executemany("INSERT INTO roster VALUES(?,?)", ((event, member) for member, _ in members))
            db.executemany("INSERT INTO event_member_roles VALUES(?,?,?)",
                           ((event, member, json.dumps(sorted(roles))) for member, roles in (member_roles or {}).items()))
            config = registration or {}
            capacity = config.get("capacity", 30)
            if not 1 <= capacity <= 500:
                raise ValueError("Допустимо 1–500 основных мест.")
            db.execute("""INSERT INTO registration_config(event,capacity,closes,roles,voice,check_before,check_after)
                          VALUES(?,?,?,?,?,?,?)""", (event, capacity, config.get("closes"),
                          json.dumps(config.get("roles", [])), config.get("voice", 0),
                          config.get("check_before", 15), config.get("check_after", 60)))
            if "extras" in config:
                db.execute("INSERT INTO registration_extras VALUES(?,?)", (event, json.dumps(config["extras"])))
            db.execute("INSERT INTO attendance_capture VALUES(?,'waiting')", (event,))
            if event_type == "capt":
                kill,damage = self._capt_rate(db,guild), self._damage_rate(db,guild)
                if capt_rates is not None:
                    kill,damage=(whole(v,1_000_000_000,"Некорректная ставка капта.") for v in capt_rates)
                db.execute("INSERT INTO capt_results(event,rate,individual) VALUES(?,?,?)",(event,kill,capt_rates is not None))
                db.execute("INSERT INTO rc3_capt_policy VALUES(?,?)",(event,damage))
                if capt_rates is not None:
                    self._capt_log(db,guild,event,organizer,"Индивидуальные ставки при создании",new=[kill,damage])
            if request is not None:
                db.execute("INSERT INTO rc3_event_requests VALUES(?,?,?,?)",(guild,organizer,request,event))
            if preferences is not None:
                db.execute("INSERT OR REPLACE INTO rc3_event_preferences VALUES(?,?,?,?)",
                           (guild,organizer,event_type,json.dumps(preferences,ensure_ascii=False)))
            if publish_pending:
                self._discord_enqueue(db,guild,f"event:{event}","event",{"number":event})
            if audit_label:
                self._log(db,guild,event,organizer,audit_label)
            return event

    @staticmethod
    def validate(title, description, starts, place, kind, *, check_start=True):
        if not all(value.strip() for value in (title, kind)):
            raise ValueError("Укажите название и тип сбора.")
        if any(len(value) > limit for value, limit in
               ((title, 150), (description, 1500), (place, 250), (kind, 80))):
            raise ValueError("Превышена допустимая длина поля.")
        if check_start and starts < int(time.time()):
            raise ValueError("Укажите время в будущем.")

    def event(self, event, guild=None, *, include_hidden=False):
        with self.db() as db:
            return db.execute("""SELECT * FROM rc6_visible_events events WHERE id=? AND (? IS NULL OR guild=?)
                AND (? OR NOT EXISTS(SELECT 1 FROM hidden_events WHERE event=events.id))""",
                              (event, guild, guild, include_hidden)).fetchone()

    def events(self, guild=None, active=None):
        with self.db() as db:
            return db.execute("""
                SELECT * FROM rc6_visible_events events WHERE (? IS NULL OR guild=?)
                AND (? IS NULL OR (state='active')=?)
                AND NOT EXISTS(SELECT 1 FROM hidden_events WHERE event=events.id) ORDER BY starts,id
            """, (guild, guild, active, active)).fetchall()

    def edit(self, event, title, description, starts, place, kind, mandatory=None):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT starts FROM events WHERE id=? AND state='active'", (event,)).fetchone()
            if not row:
                return False
            self.validate(title, description, starts, place, kind, check_start=starts != row["starts"])
            db.execute("""
                UPDATE events SET title=?, description=?, revision=revision+(starts<>?), starts=?, place=?, kind=?,
                    mandatory=COALESCE(?,mandatory) WHERE id=?
            """, (title, description, starts, starts, place, kind, mandatory, event))
            if starts != row["starts"]:
                db.execute("""DELETE FROM replacement_runs WHERE event=?
                              AND NOT EXISTS (SELECT 1 FROM replacement_offers WHERE event=?)""", (event, event))
                db.execute("UPDATE registration_config SET closes=closes+? WHERE event=?",
                           (starts - row["starts"], event))
                self._notify(db, event, "rescheduled")
            return True

    def transition(self, event, state):
        if state not in ("cancelled", "completed"):
            raise ValueError("Недопустимый статус")
        with self.db() as db:
            return self._transition(db, event, state)

    def _transition(self, db, event, state, *, outcome=None, automatic=False):
        row = db.execute("SELECT guild,event_type FROM events WHERE id=? AND state='active'", (event,)).fetchone()
        if row and row["event_type"] == "capt" and state == "completed":
            if not automatic and outcome not in OUTCOMES:
                raise ValueError("Для завершения капта выберите победу или поражение.")
            db.execute("""INSERT INTO capt_results(event,outcome,rate,revision,needs_sync) VALUES(?,?,?,1,1)
                          ON CONFLICT(event) DO UPDATE SET outcome=excluded.outcome,revision=revision+1,needs_sync=1""",
                       (event,outcome,self._capt_rate(db,row["guild"])))
        changed = db.execute("UPDATE events SET state=?,completed_at=? WHERE id=? AND state='active'",
                             (state, int(time.time()) if state=="completed" else None, event)).rowcount == 1
        if changed and state == "completed":
            from .attendance_scope import freeze_scope
            freeze_scope(db, event)
            db.execute("INSERT OR IGNORE INTO finalized_rosters VALUES(?)", (event,))
            db.execute("""INSERT INTO completed_lineup SELECT event,member FROM signups
                          WHERE event=? AND reserved=0""", (event,))
            self.freeze_finance(db,event)
        if changed:
            db.execute("DELETE FROM event_moderators WHERE event=?", (event,))
            guild = db.execute("SELECT guild FROM events WHERE id=?", (event,)).fetchone()[0]
            self._log(db, guild, event, None, "Сбор завершён" if state == "completed" else "Сбор отменён")
            db.execute("UPDATE notification_queue SET discord_sent=1,telegram_sent=1 WHERE event=?", (event,))
        return changed

    def message(self, event, message):
        with self.db() as db:
            db.execute("UPDATE events SET message=? WHERE id=?", (message, event))
            archived=db.execute("""SELECT e.guild,e.channel FROM events e JOIN rc6_archived_events a
                ON a.guild=e.guild AND a.event=e.id WHERE e.id=?""",(event,)).fetchone()
            if archived and message:
                self._queue_reset_sync(db,archived["guild"],"event",archived["channel"],message)

    def reply(self, event, member, name, status, reason=""):
        if status not in ("yes", "no", "late"):
            raise ValueError("Недопустимый ответ")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT guild,state FROM events WHERE id=?", (event,)).fetchone()
            if not row or row["state"] != "active":
                raise ValueError("Ответы на этот сбор закрыты.")
            db.execute("INSERT OR REPLACE INTO members VALUES(?,?,?)", (row["guild"], member, name))
            db.execute("INSERT OR IGNORE INTO roster VALUES(?,?)", (event, member))
            result = db.execute("""
                INSERT INTO replies VALUES(?,?,?,?) ON CONFLICT(event,member) DO UPDATE
                SET status=excluded.status,reason=excluded.reason
                WHERE replies.status<>excluded.status OR replies.reason<>excluded.reason
            """, (event, member, status, reason))
            if result.rowcount:
                db.execute("INSERT INTO reply_history VALUES(?,?,?,?,?)",
                           (event, member, status, reason, int(time.time())))

    def confirm(self, event, member, by, present=True):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT state,starts FROM events WHERE id=?", (event,)).fetchone()
            if not row or row["state"] == "cancelled" or row["starts"] > time.time():
                raise ValueError("Посещаемость доступна после начала сбора.")
            db.execute("INSERT OR IGNORE INTO roster VALUES(?,?)", (event, member))
            if present is True:
                db.execute("INSERT OR REPLACE INTO attendance VALUES(?,?,?)", (event, member, by))
            else:
                db.execute("DELETE FROM attendance WHERE event=? AND member=?", (event, member))
            if present is False:
                db.execute("INSERT OR REPLACE INTO attendance_absences VALUES(?,?,?)", (event, member, by))
            else:
                db.execute("DELETE FROM attendance_absences WHERE event=? AND member=?", (event, member))

    def report(self, guild=None, days=None, member=None, event=None, *, since=None, until=None, role=None, statistics=False):
        if days:
            until = int(time.time())
            since = until - int(timedelta(days=days).total_seconds())
        with self.db() as db:
            return db.execute("""
                SELECT e.id,e.guild,e.title,e.starts,e.completed_at,e.event_type,e.state,r.member,
                       COALESCE(dp.nickname,m.name,CAST(r.member AS TEXT)) AS name,
                       COALESCE(p.status, CASE WHEN s.member IS NOT NULL THEN 'yes' END) AS status,
                       s.member IS NOT NULL AS registered, q.member IS NOT NULL AS eligible,
                       EXISTS(SELECT 1 FROM checkins c WHERE c.event=e.id AND c.member=r.member AND c.method IN ('self','ready')) AS checked,
                       EXISTS(SELECT 1 FROM checkins c WHERE c.event=e.id AND c.member=r.member
                              AND c.method='attendance') AND NOT EXISTS(SELECT 1 FROM attendance_removals x
                              WHERE x.event=e.id AND x.member=r.member) AS marked,
                       CASE WHEN e.state='completed' THEN COALESCE(q.present,0)
                            WHEN e.state='active' THEN EXISTS(SELECT 1 FROM checkins c
                              WHERE c.event=e.id AND c.member=r.member AND c.method='attendance')
                              AND NOT EXISTS(SELECT 1 FROM attendance_removals x WHERE x.event=e.id AND x.member=r.member)
                            ELSE 0 END AS present
                FROM rc6_visible_events e LEFT JOIN roster r ON r.event=e.id
                LEFT JOIN members m ON m.guild=e.guild AND m.member=r.member
                LEFT JOIN discord_profiles dp ON dp.guild=e.guild AND dp.member=r.member
                LEFT JOIN replies p ON p.event=e.id AND p.member=r.member
                LEFT JOIN signups s ON s.event=e.id AND s.member=r.member
                LEFT JOIN participation q ON q.event=e.id AND q.member=r.member
                WHERE (? IS NULL OR e.guild=?) AND (? IS NULL OR e.id=?)
                  AND NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=e.id)
                  AND (?=0 OR (
                      NOT EXISTS(SELECT 1 FROM statistics_reset x WHERE x.event=e.id)
                      AND NOT EXISTS(SELECT 1 FROM rc5_stat_exclusions x WHERE x.guild=e.guild
                          AND x.subject=e.id AND x.category IN ('attendance','history',e.event_type)
                          AND x.member IN (0,COALESCE(r.member,0)))))
                  AND (? IS NULL OR r.member=?) AND (? IS NULL OR COALESCE(e.completed_at,e.starts)>=?) AND (? IS NULL OR COALESCE(e.completed_at,e.starts)<=?)
                  AND (? IS NULL OR EXISTS(SELECT 1 FROM event_member_roles mr JOIN json_each(mr.roles)
                     WHERE mr.event=e.id AND mr.member=r.member AND value=?))
                ORDER BY e.starts DESC, e.id, r.member
            """, (guild,guild,event,event,statistics,member,member,since,since,until,until,role,role)).fetchall()

    def pending(self, now, *, private=False):
        for event in self.events(active=True):
            if not self.guild_enabled(event["guild"]) or not event["message"] or now > event["starts"] + 120:
                continue
            settings = self.settings(event["guild"])
            if private and not settings.get("private_reminders_enabled", False):
                continue
            intervals = self.registration(event["id"]).get("intervals")
            if intervals is None:
                intervals = settings["intervals"] if private or settings.get("reminders_enabled", False) else []
            due = [slot for slot in intervals if 0 <= now - (event["starts"] - slot * 60) <= 120]
            if due:
                yield event, min(due)

    def claim(self, event, revision, slot, now):
        with self.db() as db:
            return db.execute("""
                INSERT OR IGNORE INTO deliveries SELECT id,revision,?,? FROM events
                WHERE id=? AND revision=? AND state='active'
            """, (str(slot), now, event, revision)).rowcount == 1

    def emergency_allowed(self, guild, now):
        with self.db() as db:
            return db.execute("""
                INSERT INTO emergency VALUES(?,?) ON CONFLICT(guild) DO UPDATE SET sent=excluded.sent
                WHERE emergency.sent<=excluded.sent-1800
            """, (guild, now)).rowcount == 1

    def backup(self, destination):
        with self.db() as source:
            target = sqlite3.connect(destination)
            try:
                source.backup(target)
            finally:
                target.close()

    def issue_code(self, discord):
        code = secrets.token_hex(16)
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO codes VALUES(?,?,?)",
                       (hashlib.sha256(code.encode()).hexdigest(), discord, int(time.time()) + 600))
        return code

    def consume_code(self, code, telegram):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            digest = hashlib.sha256(code.strip().encode()).hexdigest()
            row = db.execute("SELECT discord FROM codes WHERE digest=? AND expires>=?",
                             (digest, int(time.time()))).fetchone()
            if not row:
                return None
            try:
                db.execute("INSERT INTO links VALUES(?,?)", (row[0], telegram))
            except sqlite3.IntegrityError:
                return None
            db.execute("DELETE FROM codes WHERE digest=?", (digest,))
            return row[0]

    def reply_telegram(self, event, telegram, name, status, reason=""):
        with self.db() as db:
            row = db.execute("SELECT discord FROM links WHERE telegram=?", (telegram,)).fetchone()
            enrolled = row and db.execute("SELECT 1 FROM roster WHERE event=? AND member=?",
                                         (event, row[0])).fetchone()
        if not enrolled:
            raise ValueError("Участник не привязан к этому сбору.")
        self.reply(event, row[0], name, status, reason)


def summarize(rows):
    return {
        "Сборов": len({row["id"] for row in rows}),
        "Будут": sum(row["status"] == "yes" for row in rows),
        "Отказы": sum(row["status"] == "no" for row in rows),
        "Опоздают": sum(row["status"] == "late" for row in rows),
        "Без ответа": sum(row["member"] is not None and row["status"] is None for row in rows),
        "Присутствовали": sum(row["present"] for row in rows),
    }


def write_csv(path, rows):
    def cell(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow(["Номер", "Сервер", "Название", "Начало UTC", "Участник", "Ответ", "Присутствие"])
        for row in rows:
            writer.writerow([row["id"], row["guild"], cell(row["title"]),
                             datetime.fromtimestamp(row["starts"], timezone.utc).isoformat(),
                             cell(row["name"]), {"yes": "Буду", "no": "Не буду", "late": "Опоздаю"}.get(row["status"], ""),
                             "Да" if row["present"] else ""])
