"""Voice-state metadata. No voice connection or recording is used."""
import time

import discord

SCHEMA = """
CREATE TABLE IF NOT EXISTS rc13_voice_route(guild INTEGER PRIMARY KEY, channel INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS rc13_voice_open(
    guild INTEGER NOT NULL, member INTEGER NOT NULL, channel INTEGER NOT NULL, started INTEGER,
    PRIMARY KEY(guild,member));
CREATE TABLE IF NOT EXISTS rc13_voice_log(
    id INTEGER PRIMARY KEY, guild INTEGER NOT NULL, member INTEGER NOT NULL,
    previous INTEGER, channel INTEGER, stamp INTEGER NOT NULL, duration INTEGER,
    destination INTEGER NOT NULL, delivery TEXT NOT NULL DEFAULT 'pending');
CREATE INDEX IF NOT EXISTS rc13_voice_log_search ON rc13_voice_log(guild,member,id);
"""


class VoiceAuditData:
    def migrate_voice_audit(self):
        with self.db() as db:
            db.executescript(SCHEMA)

    def voice_route(self, guild):
        with self.db() as db:
            row = db.execute("SELECT channel FROM rc13_voice_route WHERE guild=?", (guild,)).fetchone()
            return row[0] if row else 0

    def save_voice_route(self, guild, actor, channel):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not channel:
                db.execute("DELETE FROM rc13_voice_open WHERE guild=?", (guild,))
            db.execute("INSERT OR REPLACE INTO rc13_voice_route VALUES(?,?)", (guild, channel))
            self._rc11_audit(db, guild, "administration", actor, None, "Маршрут голосового журнала изменён")

    def voice_transition(self, guild, member, previous, channel, now=None):
        if previous == channel:
            return None
        now = int(time.time()) if now is None else now
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            route = db.execute("SELECT channel FROM rc13_voice_route WHERE guild=?", (guild,)).fetchone()
            if not route or not route[0]:
                return None
            current = db.execute("SELECT channel,started FROM rc13_voice_open WHERE guild=? AND member=?",
                                 (guild, member)).fetchone()
            if (current["channel"] if current else None) != previous:
                return None
            duration = max(0, now - current["started"]) if current and current["started"] is not None else None
            if channel is None:
                db.execute("DELETE FROM rc13_voice_open WHERE guild=? AND member=?", (guild, member))
            else:
                db.execute("INSERT OR REPLACE INTO rc13_voice_open VALUES(?,?,?,?)", (guild, member, channel, now))
            return db.execute("""INSERT INTO rc13_voice_log(guild,member,previous,channel,stamp,duration,destination)
                VALUES(?,?,?,?,?,?,?)""", (guild, member, previous, channel, now, duration, route[0])).lastrowid

    def voice_reconcile(self, guild, actual):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM rc13_voice_open WHERE guild=?", (guild,))
            route = db.execute("SELECT channel FROM rc13_voice_route WHERE guild=?", (guild,)).fetchone()
            if route and route[0]:
                db.executemany("INSERT INTO rc13_voice_open VALUES(?,?,?,NULL)",
                               ((guild, member, channel) for member, channel in actual.items()))

    def voice_logs(self, guild, member=None, *, before=None, pending=False):
        with self.db() as db:
            return [dict(row) for row in db.execute("""SELECT * FROM rc13_voice_log WHERE guild=?
                AND (? IS NULL OR member=?) AND (? IS NULL OR id<?) AND (?=0 OR delivery='pending')
                ORDER BY id DESC LIMIT 50""", (guild, member, member, before, before, pending))]

    def voice_delivery(self, guild, number, revision, state):
        with self.db() as db:
            return bool(db.execute("""UPDATE rc13_voice_log SET delivery=? WHERE guild=? AND id=?
                AND delivery=?""", (state, guild, number, revision)).rowcount)


async def voice_destination(bot, guild, identifier):
    from .personnel_discord import checked_channel
    from .service_discord import private_channel

    staff = getattr(bot, "staff_access_api", None)
    if not staff or guild.id not in staff.roles:
        raise ValueError("Настройте роли руководства для голосового журнала.")
    channel = await checked_channel(guild, identifier, closed=True)
    private_channel(channel, guild, staff.roles[guild.id], "голосового журнала")
    return channel


async def flush_voice_logs(bot, guild):
    from .control import QUIET, card

    destination = await bot.call("voice_route", guild.id)
    if not destination:
        return
    try:
        channel = await voice_destination(bot, guild, destination)
    except (ValueError, discord.HTTPException, OSError):
        return
    for item in await bot.call("voice_logs", guild.id, pending=True):
        if item["destination"] != destination:
            await bot.call("voice_delivery", guild.id, item["id"], "pending", "route_changed")
            continue
        if not await bot.call("voice_delivery", guild.id, item["id"], "pending", "uncertain"):
            continue
        previous = f"<#{item['previous']}>" if item["previous"] else "—"
        current = f"<#{item['channel']}>" if item["channel"] else "—"
        duration = f"{item['duration']} с" if item["duration"] is not None else "нет данных"
        embed = card("ГОЛОСОВАЯ АКТИВНОСТЬ",
                     f"<@{item['member']}> · {previous} → {current}\n"
                     f"Время <t:{item['stamp']}:f> · длительность предыдущей сессии: {duration}")
        embed.set_footer(text=f"Cramer · voice:{item['id']}")
        try:
            await channel.send(embed=embed, allowed_mentions=QUIET, nonce=f"voice:{item['id']}")
        except (discord.HTTPException, OSError):
            continue
        await bot.call("voice_delivery", guild.id, item["id"], "uncertain", "delivered")
