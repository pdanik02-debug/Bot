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

    def member_note(self, guild, member, actor, **kwargs):
        from .member_notes import member_note
        return member_note(self, guild, member, actor, **kwargs)

    def notes(self, guild, member, text=None):
        with self.db() as db:
            if text is not None:
                db.execute("INSERT OR REPLACE INTO player_notes VALUES(?,?,?)", (guild,member,text))
            row = db.execute("SELECT notes FROM player_notes WHERE guild=? AND member=?", (guild,member)).fetchone()
            return row[0] if row else ""

    def trash_operation(self, guild, ids, actor, action, *, cancel_sheets=(), reason="", expected=None):
        if action not in ("trash","restore","purge","delete"):
            raise ValueError("Неизвестное действие с историей.")
        if cancel_sheets:
            raise ValueError("Аннулирование выплат выполняется отдельно в Discord.")
        permanent=action in ("purge","delete")
        if permanent:
            path=Path(self.path)
            self.backup(path.with_name(f"{path.name}.before-delete-{time.time_ns()}.sqlite3"))
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            ids=list(dict.fromkeys(ids))
            if expected is not None and (len(ids)!=1 or self._event_deletion_preview(db,guild,ids[0])!=expected):
                raise ValueError("Обязательства изменились. Откройте новый предпросмотр.")
            for event in ids:
                row=db.execute("""SELECT e.title,e.channel,e.message,h.event IS NOT NULL AS hidden
                    FROM rc6_visible_events e LEFT JOIN hidden_events h ON h.event=e.id
                    WHERE e.id=? AND e.guild=? AND e.state<>'active'
                    AND NOT EXISTS(SELECT 1 FROM purged_events p WHERE p.event=e.id)""",(event,guild)).fetchone()
                if not row or action!="delete" and (action=="trash")==bool(row["hidden"]):
                    raise ValueError("Одно из выбранных мероприятий недоступно. Обновите список.")
                if action=="trash":
                    db.execute("INSERT INTO hidden_events VALUES(?)",(event,))
                    db.execute("INSERT OR REPLACE INTO trash_details VALUES(?,?,?)",(event,int(time.time()),actor))
                    display="Перемещено в корзину"
                else:
                    db.execute("DELETE FROM trash_details WHERE event=?",(event,))
                    db.execute("DELETE FROM hidden_events WHERE event=?",(event,))
                    display="Восстановлено из корзины"
                    if permanent:
                        db.execute("INSERT INTO rc6_archived_events VALUES(?,?,?)",(guild,event,"delete-rc7"))
                        display="Окончательно удалено из рабочих списков · финансовые связи сохранены"
                if row["message"] and action!="restore":
                    self._queue_reset_sync(db,guild,"event",row["channel"],row["message"])
                self._log(db,guild,event,actor,f"{display} · {row['title']}")
            self._invalidate_finance_panels(db,guild)
