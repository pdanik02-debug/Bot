"""Scheduled roster reconciliation and completed contract exports."""
import time

from .discord_profiles import parse_nickname


class EventOperations:
    def process_replacements(self, now):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("""
                SELECT e.*,r.stamp FROM events e LEFT JOIN replacement_runs r ON r.event=e.id
                LEFT JOIN guild_registry g ON g.guild=e.guild
                WHERE e.state='active' AND e.message>0 AND COALESCE(g.disabled,0)=0
            """).fetchall()
            changed = []
            for event in rows:
                number = event["id"]
                replace = event["stamp"] is None and now <= event["starts"] <= now + 300
                if replace:
                    db.execute("INSERT INTO replacement_runs VALUES(?,?)", (number, now))
                if self._rebalance(db, event, replace=replace, now=now):
                    changed.append(number)
                db.execute("UPDATE replacement_offers SET state='expired' WHERE event=? AND state='pending' AND expires<=?",
                           (number, now))
            return changed, []

    def accept_replacement(self, event, member, now=None):
        now = int(time.time()) if now is None else now
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._active(db, event)
            offer = db.execute("""SELECT 1 FROM replacement_offers WHERE event=? AND member=?
                AND state='pending' AND expires>?""", (event,member,now)).fetchone()
            if not offer:
                raise ValueError("Для вас сейчас нет действующего предложения места.")
            updated = db.execute("""UPDATE signups SET reserved=0 WHERE event=? AND member=? AND reserved=1
                AND (SELECT COUNT(*) FROM signups WHERE event=? AND reserved=0) <
                    (SELECT capacity FROM registration_config WHERE event=?)""",
                                 (event,member,event,event)).rowcount
            if not updated:
                raise ValueError("Место уже недоступно.")
            db.execute("UPDATE replacement_offers SET state='accepted' WHERE event=? AND member=?", (event,member))
            self._log(db, row["guild"], event, member, "Резервист занял предложенное место")

    def has_replacement_offer(self, event, member=None):
        with self.db() as db:
            return bool(db.execute("SELECT 1 FROM replacement_offers WHERE event=? AND state='pending' AND expires>? AND (? IS NULL OR member=?)",
                                   (event,int(time.time()),member,member)).fetchone())

    def contract_payout(self, guild, event, actor, *, static_ids=None):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if self._finance_hidden(db,guild,"contract",event) or self._finance_hidden(db,guild,"event_due",event):
                raise ValueError("Финансовая запись недоступна.")
            if db.execute("SELECT 1 FROM rc4_settlements WHERE event=? AND state IN ('exported','paid')",(event,)).fetchone():
                raise ValueError("Для мероприятия уже сформирована ведомость.")
            row = db.execute("SELECT title,event_type FROM rc6_visible_events events WHERE id=? AND guild=? AND state='completed' AND NOT EXISTS (SELECT 1 FROM hidden_events WHERE event=events.id)",
                             (event,guild)).fetchone()
            if not row:
                raise ValueError("Выплата доступна только после завершения сбора.")
            if not db.execute("SELECT 1 FROM finalized_rosters WHERE event=?", (event,)).fetchone():
                raise ValueError("В этой версии базы не сохранён достоверный итоговый состав мероприятия.")
            saved = db.execute("SELECT file_text FROM contract_payouts WHERE event=?", (event,)).fetchone()
            if saved:
                return saved["file_text"], False
            if db.execute("SELECT 1 FROM bonus_exports WHERE event=?",(event,)).fetchone():
                raise ValueError("Для мероприятия уже сохранён TXT премии.")
            if row["event_type"] == "capt":
                raise ValueError("Капты оплачиваются через дневные ведомости.")
            title = row["title"]
            if any(char in title for char in ";\r\n"):
                raise ValueError("Название содержит символы, несовместимые с форматом выплаты.")
            players = db.execute("""SELECT f.member,dp.server_nickname,m.name,b.static_id
                FROM completed_lineup f LEFT JOIN signups s USING(event,member)
                LEFT JOIN finance_lineup b USING(event,member)
                LEFT JOIN discord_profiles dp ON dp.guild=? AND dp.member=f.member
                LEFT JOIN members m ON m.guild=? AND m.member=f.member
                WHERE f.event=? ORDER BY s.id,f.member""", (guild,guild,event)).fetchall()
            if not players:
                raise ValueError("Итоговый основной состав пуст.")
            if static_ids:
                players = self._current_static(db, guild, event, players, static_ids, kind="contract")
            identifiers = []
            missing = []
            for player in players:
                nickname = player["server_nickname"]
                static = player["static_id"] or (parse_nickname(nickname)[1] if static_ids is None and nickname else "")
                if not static:
                    missing.append(nickname or player["name"] or str(player["member"]))
                identifiers.append(static)
            if missing:
                raise ValueError("Исправьте Discord-никнеймы «Ник | Static ID»: " + ", ".join(missing[:10]))
            if len({value.lstrip("0") or "0" for value in identifiers}) != len(identifiers):
                raise ValueError("В итоговом составе есть повторяющиеся Static ID. Проверьте никнеймы Discord.")
            result = "\r\n".join(f"{static};;{title}" for static in identifiers) + "\r\n"
            db.execute("INSERT INTO contract_payouts VALUES(?,?,?,?)", (event,result,actor,int(time.time())))
            self._log(db,guild,event,actor,f"Сформирована выплата за контракт · {len(identifiers)}")
            return result, True
