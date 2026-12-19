"""Durable sessions and state for RC4, within SQLite schema generation 19."""
import json
import time
from pathlib import Path
from .finance_admin import FinanceAdministration

DDL = (
    """CREATE TABLE IF NOT EXISTS rc4_drafts(guild INTEGER, actor INTEGER, kind TEXT, token TEXT NOT NULL,
        revision INTEGER NOT NULL, data TEXT NOT NULL, PRIMARY KEY(guild,actor,kind))""",
    """CREATE TABLE IF NOT EXISTS rc4_capt_review(event INTEGER PRIMARY KEY REFERENCES events ON DELETE CASCADE,
        closed INTEGER)""",
    """CREATE TABLE IF NOT EXISTS rc4_settlements(id INTEGER PRIMARY KEY,guild INTEGER NOT NULL,
        event INTEGER NOT NULL, actor INTEGER NOT NULL, stamp INTEGER NOT NULL, mode TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('exported','paid','cancelled')), operation TEXT NOT NULL,
        snapshot TEXT NOT NULL, UNIQUE(guild,actor,operation))""",
    """CREATE UNIQUE INDEX IF NOT EXISTS rc4_open_settlement ON rc4_settlements(event)
        WHERE state IN ('exported','paid')""",
    """CREATE TABLE IF NOT EXISTS rc4_periods(guild INTEGER NOT NULL, stamp INTEGER NOT NULL,
        actor INTEGER NOT NULL, PRIMARY KEY(guild,stamp))""",
    """CREATE TABLE IF NOT EXISTS rc4_test_finance_archive(guild INTEGER NOT NULL, source TEXT NOT NULL,
        number INTEGER NOT NULL, stamp INTEGER NOT NULL, actor INTEGER NOT NULL,
        PRIMARY KEY(guild,source,number))""",
    """CREATE TABLE IF NOT EXISTS rc4_static_pins(guild INTEGER,member INTEGER,static TEXT NOT NULL,
        PRIMARY KEY(guild,member))""",
)


class RC4Data:
    def migrate_rc4(self):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='rc4_periods'").fetchone():
                return
            if db.execute("SELECT 1 FROM events UNION ALL SELECT 1 FROM settings LIMIT 1").fetchone():
                path=Path(self.path)
                self.backup(path.with_name(f"{path.name}.pre-4.1-rc4-{time.time_ns()}.sqlite3"))
            for query in DDL:
                db.execute(query)
            from .discord_profiles import parse_nickname
            for profile in db.execute("SELECT guild,member,server_nickname FROM discord_profiles WHERE static_id=''").fetchall():
                nickname,identity,real_name=parse_nickname(profile["server_nickname"])
                if identity:
                    db.execute("UPDATE discord_profiles SET nickname=?,static_id=?,real_name=? WHERE guild=? AND member=?",
                               (nickname,identity,real_name,profile["guild"],profile["member"]))
            db.execute("""UPDATE registration_extras SET options=json_remove(options,'$.auto_finish_due')
                WHERE event IN (SELECT id FROM events WHERE state='active') AND json_type(options,'$.auto_finish_due') IS NOT NULL""")

    def event_draft(self,guild,actor,kind,token=None,revision=None,data=None,*,delete=False):
        with self.db() as db:
            if token is not None:
                db.execute("BEGIN IMMEDIATE")
                if delete:
                    db.execute("""DELETE FROM rc4_drafts WHERE guild=? AND actor=? AND kind=? AND token=? AND revision<=?""",
                               (guild,actor,kind,token,revision))
                    return
                updated=db.execute("""INSERT INTO rc4_drafts VALUES(?,?,?,?,?,?)
                    ON CONFLICT(guild,actor,kind) DO UPDATE SET token=excluded.token,revision=excluded.revision,data=excluded.data
                    WHERE rc4_drafts.token=excluded.token AND rc4_drafts.revision<=excluded.revision""",
                    (guild,actor,kind,token,revision,json.dumps(data,ensure_ascii=False))).rowcount
                if not updated:
                    raise ValueError("Откройте последний черновик этого мероприятия.")
            row=db.execute("SELECT token,revision,data FROM rc4_drafts WHERE guild=? AND actor=? AND kind=?",
                           (guild,actor,kind)).fetchone()
            return (row["token"],row["revision"],json.loads(row["data"])) if row else None

    def capt_windows_open(self,now):
        with self.db() as db:
            return [row[0] for row in db.execute("""SELECT e.id FROM events e JOIN registration_extras x ON x.event=e.id
                JOIN registration_config c ON c.event=e.id WHERE e.state='active' AND e.event_type='capt'
                AND e.message IS NOT NULL AND e.starts BETWEEN ? AND ?
                AND json_type(x.options,'$.rc4_finish_minutes') IS NOT NULL""",(now+280,now+300))]

    def statistics_period(self,guild):
        with self.db() as db:
            return db.execute("SELECT COALESCE(MAX(stamp),0) FROM rc4_periods WHERE guild=?",(guild,)).fetchone()[0]

    def start_statistics_period(self,guild,actor):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            stamp=int(time.time())
            db.execute("INSERT OR IGNORE INTO rc4_periods VALUES(?,?,?)",(guild,stamp,actor))
            db.execute("""INSERT OR IGNORE INTO statistics_reset SELECT id FROM events
                WHERE guild=? AND state='completed'""",(guild,))
            self._log(db,guild,None,actor,"Начат новый период статистики")
            return stamp

    def _verified_backup(self,prefix):
        from contextlib import closing
        import sqlite3
        from tempfile import TemporaryDirectory
        folder=Path(self.path).parent/"backups"
        folder.mkdir(exist_ok=True,mode=0o700)
        target=folder/f"{prefix}-{time.time_ns()}.sqlite3"
        with TemporaryDirectory(dir=folder) as temporary:
            staged=Path(temporary)/"snapshot.sqlite3"
            self.backup(staged)
            with closing(sqlite3.connect(staged.resolve().as_uri()+"?mode=ro",uri=True)) as source:
                restored=Path(temporary)/"restore.sqlite3"
                with closing(sqlite3.connect(restored)) as copy:
                    source.backup(copy)
                    if copy.execute("PRAGMA integrity_check").fetchone()[0]!="ok" or copy.execute(
                            "PRAGMA foreign_key_check").fetchone():
                        raise ValueError("Проверочное восстановление не прошло.")
            staged.chmod(0o600)
            staged.replace(target)
        return target.name

    def backup_and_start_period(self,guild,actor):
        backup=self._verified_backup("statistics")
        return {"stamp":self.start_statistics_period(guild,actor),"backup":backup}

    def archive_test_rows(self,guild,actor,events,finances):
        sources={"event":"rc4_settlements","capt":"capt_sheets","calculator":"manual_payouts"}
        events=list(dict.fromkeys(events))
        finances=list(dict.fromkeys((source,number) for source,number in finances))
        if not events and not finances or len(events)+len(finances)>250:
            raise ValueError("Выберите от 1 до 250 тестовых записей.")
        backup=self._verified_backup("test-archive")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            stamp=int(time.time())
            for source,number in finances:
                table=sources.get(source)
                if table is None:
                    raise ValueError("Старые финансовые записи сохраняются в истории.")
                row=db.execute(f"SELECT state FROM {table} WHERE guild=? AND id=?",(guild,number)).fetchone()
                if not row or row["state"]=="paid":
                    raise ValueError("Оплаченная или недоступная ведомость не архивируется.")
                db.execute(f"UPDATE {table} SET state='cancelled' WHERE guild=? AND id=?",(guild,number))
                if source=="capt":
                    db.execute("UPDATE capt_sheet_events SET reserved=0 WHERE sheet=?",(number,))
                db.execute("INSERT OR IGNORE INTO rc4_test_finance_archive VALUES(?,?,?,?,?)",
                           (guild,source,number,stamp,actor))
                self._log(db,guild,None,actor,f"Архив TEST · {source} · {number}")
            for event in events:
                row=db.execute("SELECT 1 FROM events WHERE guild=? AND id=? AND state IN ('completed','cancelled')",
                               (guild,event)).fetchone()
                if (not row or self._settlement_blocked(db,event) or self._capt_legacy_paid(db,event)
                        or self._capt_sheet_state(db,event)):
                    raise ValueError("Архивировать можно завершённое или отменённое событие без действующих выплат.")
                db.execute("INSERT OR IGNORE INTO hidden_events VALUES(?)",(event,))
                db.execute("INSERT OR IGNORE INTO trash_details VALUES(?,?,?)",(event,stamp,actor))
                self._log(db,guild,event,actor,"Архив события TEST")
        return {"backup":backup,"count":len(events)+len(finances)}

    @staticmethod
    def _settlement_blocked(db,event):
        return db.execute("""SELECT 1 FROM rc4_settlements WHERE event=? AND state IN ('exported','paid')
            UNION ALL SELECT 1 FROM bonus_exports WHERE event=?
            UNION ALL SELECT 1 FROM contract_payouts WHERE event=?
            UNION ALL SELECT 1 FROM rc7_finance_hidden WHERE source='event_due' AND number=? LIMIT 1""",(event,event,event,event)).fetchone() is not None

    def settlement_events(self,guild,offset=0,query="",*,archived=False):
        with self.db() as db:
            rows=db.execute("""SELECT e.id,e.title,e.starts FROM events e JOIN finalized_rosters f ON f.event=e.id
                WHERE e.guild=? AND e.state='completed' AND e.event_type='regular'
                AND EXISTS(SELECT 1 FROM rc6_archived_events a WHERE a.event=e.id AND a.guild=e.guild)=?
                AND (? OR NOT EXISTS(SELECT 1 FROM hidden_events WHERE event=e.id))
                AND NOT EXISTS(SELECT 1 FROM purged_events WHERE event=e.id)
                AND NOT EXISTS(SELECT 1 FROM rc4_settlements WHERE event=e.id AND state IN ('exported','paid'))
                AND NOT EXISTS(SELECT 1 FROM bonus_exports WHERE event=e.id)
                AND NOT EXISTS(SELECT 1 FROM contract_payouts WHERE event=e.id)
                AND NOT EXISTS(SELECT 1 FROM rc7_finance_hidden WHERE guild=e.guild AND source='event_due' AND number=e.id)
                ORDER BY e.starts DESC,e.id DESC""",(guild,archived,archived)).fetchall()
            matches=[dict(row) for row in rows if query.casefold() in f"{row['title']} {row['id']}".casefold()]
            return matches[max(0,offset):max(0,offset)+21]

    def _settlement_players(self,db,guild,event,defaults=False):
        from .attendance_scope import scope_totals
        self._require_regular_premium(db.execute("SELECT event_type FROM events WHERE id=? AND guild=?",(event,guild)).fetchone())
        title,rows=self._finance_rows(db,guild,event,protected=True)
        players=self._current_static(db,guild,event,rows)
        options=db.execute("SELECT data FROM settings WHERE guild=?",(guild,)).fetchone()
        settings=json.loads(options[0]).get("finance",{}) if options else {}
        recent=bool(self._registration_options(db,event).get("rc5_event"))
        marked=scope_totals(db,event)[2] if defaults or recent else set()
        if recent:
            players=[player for player in players if player["member"] in marked]
        for p in players:
            p["selected"]=p["member"] in marked and p["member"] not in settings.get("exclude_users",()) and not set(
                settings.get("exclude_roles",())).intersection(json.loads(p["roles"]))
        return title,players

    @staticmethod
    def _check_settlement_context(db,guild,event,archived):
        if FinanceAdministration._finance_hidden(db,guild,"event_due",event):
            raise ValueError("Обязательство по мероприятию аннулировано.")
        stored=db.execute("SELECT 1 FROM rc6_archived_events WHERE guild=? AND event=?",(guild,event)).fetchone()
        if bool(stored) != archived:
            raise ValueError("Список мероприятий изменился. Откройте актуальный раздел выплат.")

    def settlement_players(self,guild,event,*,archived=False):
        with self.db() as db:
            self._check_settlement_context(db,guild,event,archived)
            return self._settlement_players(db,guild,event,True)

    @staticmethod
    def _settlement_row(db,guild,number):
        row=db.execute("SELECT * FROM rc4_settlements WHERE guild=? AND id=?",(guild,number)).fetchone()
        if not row or FinanceAdministration._finance_hidden(db,guild,"event",number):
            raise ValueError("Ведомость недоступна.")
        return dict(row)|{"snapshot":json.loads(row["snapshot"])}

    def settlement(self,guild,number):
        with self.db() as db:
            return self._settlement_row(db,guild,number)

    def settlement_export(self,guild,actor,event,operation,members,*,mode,profit="",percent="",archived=False):
        from .capt_results import TXT_HEADER
        from .payouts import decimal_input
        if mode not in ("premium","contract") or not isinstance(operation,str) or len(operation)!=32:
            raise ValueError("Откройте актуальную форму выплаты.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            previous=db.execute("SELECT id,event FROM rc4_settlements WHERE guild=? AND actor=? AND operation=?",
                                (guild,actor,operation)).fetchone()
            if previous:
                if previous["event"]!=event:
                    raise ValueError("Ключ операции уже использован.")
                return self._settlement_row(db,guild,previous["id"])
            self._check_settlement_context(db,guild,event,archived)
            if self._settlement_blocked(db,event):
                raise ValueError("Для этого мероприятия уже существует ведомость.")
            title,players=self._settlement_players(db,guild,event)
            chosen=set(members)
            recipients=[p for p in players if p["member"] in chosen]
            if not recipients or len(recipients)!=len(chosen):
                raise ValueError("Выберите получателей из итогового состава.")
            if any(c in title for c in ";\r\n\0"):
                raise ValueError("Название несовместимо с форматом TXT.")
            identities={}
            for p in recipients:
                identity=(p["static_id"] or p["suggested_static"]).lstrip("0")
                if p["static_conflict"]:
                    raise ValueError(f"Конфликт Static ID у игрока «{p['nickname']}».")
                if not identity or not identity.isascii() or not identity.isdecimal():
                    raise ValueError(f"У игрока «{p['nickname']}» отсутствует корректный Static ID.")
                if identity in identities:
                    raise ValueError(f"Общий Static ID у игроков «{identities[identity]}» и «{p['nickname']}».")
                identities[identity]=p["nickname"]
            if mode=="premium":
                amount=decimal_input(profit,10**15)
                rate=decimal_input(percent,100)
                total=int(amount*rate/100)
                each,extra=divmod(total,len(identities))
                if not each:
                    raise ValueError("Фонда недостаточно для выбранного числа получателей.")
                text=TXT_HEADER+"".join(f"{key};{each+(index<extra)};{title}\r\n" for index,key in enumerate(identities))
            else:
                total=None
                text="".join(f"{key};;{title}\r\n" for key in identities)
            lines=[{"member":person["member"],"amount":each+(index<extra) if total is not None else 0}
                   for index,person in enumerate(recipients)]
            snapshot={"title":title,"total":total,"text":text,"count":len(identities),"lines":lines}
            number=db.execute("""INSERT INTO rc4_settlements(guild,event,actor,stamp,mode,state,operation,snapshot)
                VALUES(?,?,?,?,?,'exported',?,?)""",(guild,event,actor,int(time.time()),mode,operation,
                json.dumps(snapshot,ensure_ascii=False))).lastrowid
            self._log(db,guild,event,actor,"Сформирован TXT выплаты за МП")
            return self._settlement_row(db,guild,number)

    def settlement_action(self,guild,actor,number,action):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row=self._settlement_row(db,guild,number)
            if action not in ("pay","cancel"):
                raise ValueError("Действие недоступно.")
            state="paid" if action=="pay" else "cancelled"
            if row["state"]==state and action=="pay":
                return row
            if row["state"]!="exported":
                raise ValueError("Состояние выплаты уже изменилось.")
            db.execute("UPDATE rc4_settlements SET state=? WHERE id=?",(state,number))
            self._log(db,guild,row["event"],actor,"Выплата подтверждена" if action=="pay" else "Выплата отменена")
            return row|{"state":state}

    def family_rating(self,guild,since,until,metric):
        stats={"visits":"COUNT(*)","kills":"SUM(COALESCE(k.kills,0))","damage":"SUM(COALESCE(d.damage,0))"}
        if metric not in stats:
            raise ValueError("Неизвестная метрика.")
        with self.db() as db:
            return [dict(row) for row in db.execute(f"""SELECT COALESCE(o.nickname,p.nickname,f.name) nickname,
                {stats[metric]} AS score FROM rc6_visible_events e JOIN completed_lineup c ON c.event=e.id
                JOIN directory_members f ON f.guild=e.guild AND f.member=c.member AND f.family=1
                JOIN checkins a ON a.event=e.id AND a.member=c.member AND a.method='attendance'
                LEFT JOIN discord_profiles p ON p.guild=e.guild AND p.member=c.member
                LEFT JOIN profile_overrides o ON o.guild=e.guild AND o.member=c.member
                LEFT JOIN capt_kills k ON k.event=e.id AND k.member=c.member AND e.event_type='capt'
                LEFT JOIN rc3_capt_damage d ON d.event=e.id AND d.member=c.member
                WHERE e.guild=? AND e.state='completed' AND COALESCE(e.completed_at,e.starts) BETWEEN ? AND ?
                AND NOT EXISTS(SELECT 1 FROM attendance_removals r WHERE r.event=e.id AND r.member=c.member)
                AND NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=e.id)
                AND NOT EXISTS(SELECT 1 FROM purged_events h WHERE h.event=e.id)
                AND NOT EXISTS(SELECT 1 FROM statistics_reset h WHERE h.event=e.id)
                AND NOT EXISTS(SELECT 1 FROM rc5_stat_exclusions x WHERE x.guild=e.guild AND x.category='rating'
                    AND x.subject=e.id AND x.member IN (0,c.member))
                GROUP BY c.member HAVING score>0 ORDER BY score DESC,nickname,c.member LIMIT 15""",(guild,since,until))]
