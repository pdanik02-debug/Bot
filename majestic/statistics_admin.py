"""Statistics exclusions, independent of operational events and payment records."""
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time

CATEGORIES = {
    "regular": "Статистика обычных сборов", "capt": "Статистика каптов",
    "attendance": "Статистика явок", "callers": "Статистика коллеров",
    "recruiters": "Статистика рекрутеров", "player": "Статистика отдельных игроков",
    "rating": "Рейтинг игроков", "history": "История мероприятий",
}
PERIOD_CATEGORIES = ("regular", "capt", "attendance", "callers", "recruiters", "rating")


class StatisticsAdmin:
    def migrate_rc5_statistics(self):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='rc5_stat_resets'").fetchone():
                return
            if db.execute("SELECT guild FROM settings UNION ALL SELECT guild FROM events LIMIT 1").fetchone():
                path = Path(self.path)
                self.backup(path.with_name(f"{path.name}.pre-4.1-rc5-{time.time_ns()}.sqlite3"))
            db.execute("""CREATE TABLE rc5_stat_exclusions(
                guild INTEGER NOT NULL, category TEXT NOT NULL, subject INTEGER NOT NULL, member INTEGER NOT NULL,
                PRIMARY KEY(guild,category,subject,member)) WITHOUT ROWID""")
            db.execute("""CREATE TABLE rc5_stat_resets(
                guild INTEGER NOT NULL, actor INTEGER NOT NULL, receipt TEXT NOT NULL, digest TEXT NOT NULL,
                stamp INTEGER NOT NULL, result TEXT NOT NULL, PRIMARY KEY(guild,actor,receipt)) WITHOUT ROWID""")
            db.execute("""CREATE TABLE rc5_stat_periods(
                id INTEGER PRIMARY KEY,guild INTEGER NOT NULL,stamp INTEGER NOT NULL,summary TEXT NOT NULL)""")

    def statistics_periods(self, guild):
        with self.db() as db:
            result=[]
            for row in db.execute("SELECT id,stamp,summary FROM rc5_stat_periods WHERE guild=? ORDER BY id DESC",(guild,)):
                saved=json.loads(row["summary"])
                result.append(dict(row)|{"summary":saved.get("categories",saved),"details":saved.get("details",{})})
            return result

    def _stats_selection(self, db, guild, action, event, member, category):
        if action not in (*CATEGORIES, "period", "all"):
            raise ValueError("Неизвестная категория статистики.")
        if event and action not in ("history", "attendance"):
            raise ValueError("Выбор мероприятия доступен для истории и явок.")
        if ((action == "player" and not member) or (member and action not in ("player", "attendance"))
                or (action == "attendance" and member and not event)):
            raise ValueError("Укажите участника и мероприятие для выбранного действия.")
        if action == "player" and category not in ("all", "regular", "capt", "attendance", "callers", "recruiters", "rating"):
            raise ValueError("Выберите категорию игрока.")
        if member and not db.execute("""SELECT 1 FROM directory_members WHERE guild=? AND member=? AND family=1
                UNION ALL SELECT 1 FROM roster r JOIN rc6_visible_events e ON e.id=r.event WHERE e.guild=? AND r.member=?""",
                                       (guild,member,guild,member)).fetchone():
            raise ValueError("Игрок не найден в данных сервера.")
        rows = db.execute("""SELECT id,event_type FROM rc6_visible_events e WHERE guild=? AND state='completed'
                AND (? IS NULL OR id=?) AND NOT EXISTS(SELECT 1 FROM purged_events p WHERE p.event=e.id)
                ORDER BY id""", (guild,event,event)).fetchall()
        if event and not rows:
            raise ValueError("Завершённое мероприятие не найдено на этом сервере.")
        if action == "attendance" and member and not db.execute(
                "SELECT 1 FROM checkins WHERE event=? AND member=? AND method='attendance'",(event,member)).fetchone():
            raise ValueError("Фактическая отметка не найдена.")
        selected = (tuple(CATEGORIES) if action=="all" else PERIOD_CATEGORIES if action=="period"
                    else PERIOD_CATEGORIES if action=="player" and category=="all"
                    else (category,) if action=="player" else (action,))
        exclusions = []
        for kind in selected:
            if kind=="player":
                continue
            if kind=="recruiters":
                exclusions.extend((kind,row[0],member or 0) for row in db.execute("""SELECT id FROM rc6_visible_recruitment
                    WHERE guild=? AND status IN ('accepted','rejected') AND (? IS NULL OR actor=?)
                    ORDER BY id""",(guild,member,member)))
                exclusions.extend(("recruiter_interview",row[0],member or 0) for row in db.execute(
                    """SELECT id FROM rc6_visible_recruitment WHERE guild=? AND interview_at IS NOT NULL
                       AND (? IS NULL OR interviewer=?) ORDER BY id""",(guild,member,member)))
            else:
                target = member or 0
                exclusions.extend((kind, row["id"], target) for row in rows
                                  if kind not in ("regular","capt") or row["event_type"]==kind)
        existing = {tuple(row) for row in db.execute(
            "SELECT category,subject,member FROM rc5_stat_exclusions WHERE guild=?", (guild,))}
        return [item for item in exclusions if item not in existing and (item[0],item[1],0) not in existing]

    def _statistics_plan(self, db, guild, action, event, member, category):
        selected = self._stats_selection(db,guild,action,event,member,category)
        fingerprint = hashlib.sha256(json.dumps([guild,action,event,member,category,selected]).encode()).hexdigest()
        return selected, fingerprint

    def statistics_reset_plan(self, guild, action, *, event=None, member=None, category=None):
        with self.db() as db:
            if action == "all":
                db.execute("BEGIN")
                if event or member or category:
                    raise ValueError("Полный сброс выполняется для всего сервера.")
                return self._full_reset_plan(db, guild)[2]
            selected, digest = self._statistics_plan(db,guild,action,event,member,category)
            return {"count":len({(kind in ("recruiters","recruiter_interview"), subject) for kind,subject,_ in selected}),"digest":digest,
                    "category":CATEGORIES.get(action, "Новый период" if action=="period" else "Полный сброс")}

    def apply_statistics_reset(self, guild, actor, action, digest, receipt, *, event=None, member=None,
                               category=None, confirmation=""):
        if not isinstance(receipt,str) or not re.fullmatch("[0-9a-f]{32}",receipt):
            raise ValueError("Обновите окно подтверждения.")
        if action == "all":
            if event or member or category:
                raise ValueError("Полный сброс выполняется для всего сервера.")
            return self.apply_full_reset(guild, actor, receipt, digest, confirmation)
        with self.db() as db:
            previous = self._statistics_receipt(db,guild,actor,receipt,digest)
            if previous is not None:
                return previous
        try:
            backup = self._verified_backup("statistics-rc5")
        except (OSError, ValueError, sqlite3.Error):
            with self.db() as db:
                self._log(db,guild,None,actor,f"Статистика · {action} · ошибка проверки копии")
            raise ValueError("Сброс отменён. Резервная копия не прошла проверку.") from None
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = self._statistics_receipt(db,guild,actor,receipt,digest)
            if previous is not None:
                return previous
            selected, current = self._statistics_plan(db,guild,action,event,member,category)
            if digest!=current:
                raise ValueError("Данные изменились. Проверьте объём операции ещё раз.")
            stamp = int(time.time())
            if action=="period":
                summary = {name: sum(kind==name for kind,_,_ in selected) for name in PERIOD_CATEGORIES}
                from .attendance_scope import scope_totals
                summary["attendance"]=sum(len(scope_totals(db,subject,statistics=True)[2])
                                          for kind,subject,_ in selected if kind=="attendance")
                rankings={metric:self.family_rating(guild,0,stamp,metric) for metric in ("visits","kills","damage")}
                visits=self.attendance_summary(guild,0,stamp)
                saved={"categories":summary,"details":{"rating":rankings,"attendance":visits,
                        "callers":[dict(row) for row in db.execute("""SELECT e.organizer,COUNT(*) count FROM rc6_visible_events e
                            WHERE e.guild=? AND e.state='completed' AND NOT EXISTS(SELECT 1 FROM rc5_stat_exclusions x
                                WHERE x.guild=e.guild AND x.category='callers' AND x.subject=e.id AND x.member IN (0,e.organizer))
                                GROUP BY e.organizer ORDER BY count DESC""",(guild,))]}}
                db.execute("INSERT INTO rc5_stat_periods(guild,stamp,summary) VALUES(?,?,?)",
                           (guild,stamp,json.dumps(saved,ensure_ascii=False)))
            db.executemany("INSERT INTO rc5_stat_exclusions VALUES(?,?,?,?)",
                           ((guild,*row) for row in selected))
            result = {"backup":backup,"count":len({(kind in ("recruiters","recruiter_interview"), subject) for kind,subject,_ in selected})}
            db.execute("INSERT INTO rc5_stat_resets VALUES(?,?,?,?,?,?)",
                       (guild,actor,receipt,digest,stamp,json.dumps(result)))
            self._log(db,guild,event,actor,
                      f"Статистика · {action} · {category or ''} · {result['count']} · {backup} · Успешно"
                      + (f" · Участник {member}" if member else ""))
            return result

    @staticmethod
    def _statistics_receipt(db,guild,actor,receipt,digest):
        row = db.execute("SELECT digest,result FROM rc5_stat_resets WHERE guild=? AND actor=? AND receipt=?",
                         (guild,actor,receipt)).fetchone()
        if row:
            if row["digest"]!=digest:
                raise ValueError("Подтверждение уже относится к другой операции.")
            return json.loads(row["result"])
        return None
