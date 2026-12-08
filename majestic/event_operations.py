"""Durable replacement offers and completed contract exports."""
import json
import time

from .discord_profiles import parse_nickname

OFFER_SECONDS = 60


class EventOperations:
    def process_replacements(self, now):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("""
                SELECT e.*,run.stamp, c.capacity FROM events e
                JOIN registration_config c ON c.event=e.id
                LEFT JOIN replacement_runs run ON run.event=e.id
                LEFT JOIN guild_registry g ON g.guild=e.guild
                WHERE e.state='active' AND e.message>0 AND e.starts<=?+300 AND COALESCE(g.disabled,0)=0
                    AND (run.stamp IS NOT NULL OR e.starts>=?)
            """, (now, now)).fetchall()
            changed, offers = [], []
            for event in rows:
                number, guild = event["id"], event["guild"]
                if event["stamp"] is None:
                    db.execute("INSERT INTO replacement_runs VALUES(?,?)", (number,now))
                    demoted = db.execute("""UPDATE signups SET reserved=1
                        WHERE event=? AND reserved=0 AND NOT EXISTS(
                            SELECT 1 FROM checkins c WHERE c.event=signups.event AND c.member=signups.member
                            AND c.method='attendance' AND NOT EXISTS(SELECT 1 FROM attendance_removals a
                                WHERE a.event=c.event AND a.member=c.member))
                        RETURNING member""", (number,)).fetchall()
                    db.executemany("INSERT OR IGNORE INTO replacement_offers VALUES(?,?,?,'released')",
                                   ((number, member, now) for (member,) in demoted))
                    for (member,) in demoted:
                        self._log(db, guild, number, None, f"Место освобождено · {member} не отметился")
                    if demoted:
                        changed.append(number)
                expired = db.execute("""UPDATE replacement_offers SET state='expired'
                    WHERE event=? AND state='pending' AND (expires<=? OR NOT EXISTS(
                        SELECT 1 FROM signups s WHERE s.event=replacement_offers.event
                            AND s.member=replacement_offers.member AND s.reserved=1))
                    RETURNING member""", (number, now)).fetchall()
                for (member,) in expired:
                    self._log(db, guild, number, None, f"Предложение места истекло · {member}")
                if expired:
                    changed.append(number)
                if db.execute("SELECT 1 FROM replacement_offers WHERE event=? AND state='pending'", (number,)).fetchone():
                    continue
                if db.execute("SELECT count(*) FROM signups WHERE event=? AND reserved=0",
                              (number,)).fetchone()[0] >= event["capacity"]:
                    continue
                settings = db.execute("SELECT data FROM settings WHERE guild=?", (guild,)).fetchone()
                data = json.loads(settings[0]) if settings else {}
                key = "capt_priorities" if event["event_type"]=="capt" else "rank_priorities"
                order = {role:i for i,role in enumerate(data.get(key, []))} if data.get(key+"_enabled") else {}
                candidates = db.execute("""SELECT s.* FROM signups s WHERE s.event=? AND s.reserved=1
                    AND EXISTS(SELECT 1 FROM checkins c WHERE c.event=s.event AND c.member=s.member
                                   AND c.method IN ('ready','self'))
                    AND NOT EXISTS(SELECT 1 FROM replacement_offers o WHERE o.event=s.event AND o.member=s.member)
                    """, (number,)).fetchall()
                if not candidates:
                    continue
                def rank(player):
                    return (min((order.get(role,len(order)) for role in json.loads(player["role_ids"])),
                                default=len(order)), player["registered_at"] or 0, player["id"])
                member = min(candidates,key=rank)["member"]
                db.execute("INSERT INTO replacement_offers VALUES(?,?,?,'pending')",
                           (number,member,now+OFFER_SECONDS))
                self._log(db, guild, number, None, f"Место предложено резервисту · {member}")
                offers.append((number, guild, event["channel"], event["message"], member,
                               event["title"], now+OFFER_SECONDS))
                changed.append(number)
            return list(dict.fromkeys(changed)), offers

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

    def contract_payout(self, guild, event, actor):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT title FROM events WHERE id=? AND guild=? AND state='completed' AND NOT EXISTS (SELECT 1 FROM hidden_events WHERE event=events.id)",
                             (event,guild)).fetchone()
            if not row:
                raise ValueError("Выплата доступна только после завершения сбора.")
            saved = db.execute("SELECT file_text FROM contract_payouts WHERE event=?", (event,)).fetchone()
            if saved:
                return saved["file_text"], False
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
            identifiers = []
            missing = []
            for player in players:
                nickname = player["server_nickname"]
                static = player["static_id"] or (parse_nickname(nickname)[1] if nickname is not None else "")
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
