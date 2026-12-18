"""Server lifecycle, scoped history and profiles."""
import time
from pathlib import Path

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS guild_registry(
       guild INTEGER PRIMARY KEY, name TEXT NOT NULL DEFAULT '', disabled INTEGER NOT NULL DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS player_notes(
       guild INTEGER, member INTEGER, notes TEXT NOT NULL, PRIMARY KEY(guild,member))""",
    """CREATE TABLE IF NOT EXISTS purged_events(
       event INTEGER PRIMARY KEY, guild INTEGER NOT NULL, removed INTEGER NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS trash_details(event INTEGER PRIMARY KEY, removed INTEGER, actor INTEGER)""",
)


class MultiGuild:
    def remember_guild(self, guild, name):
        with self.db() as db:
            db.execute("""INSERT INTO guild_registry(guild,name) VALUES(?,?)
                          ON CONFLICT(guild) DO UPDATE SET name=excluded.name""", (guild,name))

    def guild_info(self):
        with self.db() as db:
            return {row["guild"]: dict(row) for row in db.execute("SELECT * FROM guild_registry")}

    def guild_enabled(self, guild):
        if guild is None:
            return False
        with self.db() as db:
            row = db.execute("SELECT disabled FROM guild_registry WHERE guild=?", (guild,)).fetchone()
            return not row or not row[0]

    def set_guild_enabled(self, guild, enabled, actor):
        with self.db() as db:
            db.execute("""INSERT INTO guild_registry(guild,disabled) VALUES(?,?)
                          ON CONFLICT(guild) DO UPDATE SET disabled=excluded.disabled""", (guild,not enabled))
            self._log(db, guild, None, actor, "Сервер подключён" if enabled else "Сервер отключён")

    def notes(self, guild, member, text=None):
        with self.db() as db:
            if text is not None:
                db.execute("INSERT OR REPLACE INTO player_notes VALUES(?,?,?)", (guild,member,text))
            row = db.execute("SELECT notes FROM player_notes WHERE guild=? AND member=?", (guild,member)).fetchone()
            return row[0] if row else ""

    def trash_operation(self, guild, ids, actor, action, *, cancel_sheets=(), reason=""):
        if action not in ("trash", "restore", "purge", "delete"):
            raise ValueError("Неизвестное действие с историей.")
        if action in ("delete", "purge"):
            path = Path(self.path)
            self.backup(path.with_name(f"{path.name}.before-delete-{time.time_ns()}.sqlite3"))
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            ids=list(dict.fromkeys(ids))
            if cancel_sheets:
                from .capt_results import reason_text
                reason=reason_text(reason)
                bound={r["id"] for event in ids for r in db.execute("""SELECT s.id FROM capt_sheet_events i
                       JOIN capt_sheets s ON s.id=i.sheet WHERE i.event=? AND i.reserved=1
                       AND s.guild=? AND s.state IN ('approved','exported')""",(event,guild))}
                if action!="delete" or bound!=set(cancel_sheets):
                    raise ValueError("Связанные ведомости изменились. Повторите подтверждение.")
                for sheet in sorted(bound):
                    self._cancel_capt_sheet(db,guild,actor,sheet,reason)
            for event in ids:
                row = db.execute("""SELECT e.title,h.event IS NOT NULL AS hidden
                   FROM rc6_visible_events e LEFT JOIN hidden_events h ON h.event=e.id
                   WHERE e.id=? AND e.guild=? AND e.state<>'active'
                     AND NOT EXISTS(SELECT 1 FROM purged_events p WHERE p.event=e.id)""", (event,guild)).fetchone()
                if not row or (action != "delete" and (action == "trash") == bool(row["hidden"])):
                    raise ValueError("Один из выбранных сборов недоступен. Обновите список.")
                settlement = self._capt_sheet_state(db,event)
                if settlement in ("approved","exported") and action != "restore":
                    raise ValueError("Сначала отмените неоплаченную ведомость каптов.")
                if settlement=="paid" and action in ("purge","delete"):
                    db.execute("INSERT OR IGNORE INTO hidden_events VALUES(?)",(event,))
                    db.execute("INSERT OR IGNORE INTO purged_events VALUES(?,?,?)",(event,guild,int(time.time())))
                    self._log(db,guild,event,actor,f"Оплаченный капт скрыт, финансовый снимок сохранён · {row['title']}")
                    continue
                if action == "trash":
                    db.execute("INSERT INTO hidden_events VALUES(?)", (event,))
                    db.execute("INSERT OR REPLACE INTO trash_details VALUES(?,?,?)", (event,int(time.time()),actor))
                    display = "Перемещён в корзину"
                else:
                    db.execute("DELETE FROM trash_details WHERE event=?", (event,))
                    db.execute("DELETE FROM hidden_events WHERE event=?", (event,))
                    display = "Восстановлен из корзины"
                    if action in ("purge", "delete"):
                        db.execute("INSERT INTO purged_events VALUES(?,?,?)", (event,guild,int(time.time())))
                        paid = db.execute("""SELECT 1 FROM bonus_exports WHERE event=? UNION ALL
                                             SELECT 1 FROM contract_payouts WHERE event=?""", (event,event)).fetchone()
                        for table in ("attendance_scope", "attendance_capture", "registration_extras", "registration_config", "event_pages", "finalized_rosters", "completed_lineup",
                                      "signups", "checkins", "event_moderators", "notification_queue", "telegram_cards",
                                      "event_member_roles", "attendance_removals", "statistics_reset", "replacement_offers",
                                      "replacement_runs",
                                      "replies", "reply_history", "attendance", "attendance_absences", "roster", "deliveries"):
                            db.execute(f"DELETE FROM {table} WHERE event=?", (event,))
                        if paid or settlement == "paid":
                            db.execute("INSERT INTO hidden_events VALUES(?)", (event,))
                        else:
                            db.execute("DELETE FROM finance_lineup WHERE event=?", (event,))
                            db.execute("DELETE FROM events WHERE id=?", (event,))
                        display = "Окончательно удалён"
                self._log(db, guild, event, actor, f"{display} · {row['title']}")
