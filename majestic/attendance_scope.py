"""Versioned snapshots for statistics, independent of the payment roster."""
import json
import time


def observed_scope(db, event, now):
    row = db.execute("""SELECT e.guild,e.starts,c.roles FROM events e
                      JOIN registration_config c ON c.event=e.id WHERE e.id=?""", (event,)).fetchone()
    if row is None:
        return None
    guild = row["guild"]
    cutoff = min(row["starts"], now)
    snapshot = db.execute("SELECT stamp FROM directory_freshness WHERE guild=?", (guild,)).fetchone()
    record = db.execute("SELECT data FROM settings WHERE guild=?", (guild,)).fetchone()
    settings = json.loads(record[0]) if record else {}
    family = set(settings.get("family_roles", ())) - {guild}
    access = set(json.loads(row["roles"])) - {guild}
    statistics = set(settings.get("statistics_roles", ())) - {guild}
    if not snapshot or not cutoff - 600 <= snapshot[0] <= cutoff + 60 or not (access or family):
        return None
    people = {}
    for profile in db.execute("""SELECT member,roles FROM discord_profiles p WHERE guild=?
        AND NOT EXISTS(SELECT 1 FROM recruitment_departed d WHERE d.guild=p.guild AND d.member=p.member)""", (guild,)):
        roles = {int(key) for key in json.loads(profile["roles"])}
        if roles & (access or family) and (not statistics or roles & statistics):
            people[profile["member"]] = sorted(roles)
    for signup in db.execute("""SELECT member,role_ids FROM signups s WHERE event=? AND EXISTS(
        SELECT 1 FROM action_log a WHERE a.event=s.event AND
        a.action IN ('Запись на сбор вручную · '||s.member,'Запись в резерв вручную · '||s.member))""", (event,)):
        people.setdefault(signup["member"], json.loads(signup["role_ids"]))
    return people


def freeze_scope(db, event, now=None):
    if not db.execute("SELECT 1 FROM attendance_capture WHERE event=? AND state='waiting'", (event,)).fetchone():
        return
    people = observed_scope(db, event, int(time.time()) if now is None else now)
    db.execute("UPDATE attendance_capture SET state=? WHERE event=?", ("known" if people is not None else "unknown", event))
    if people is not None:
        db.executemany("INSERT INTO attendance_scope VALUES(?,?,?)",
                       ((event, member, json.dumps(roles)) for member, roles in people.items()))


def enroll_late(db, event, member, role_ids):
    if db.execute("SELECT 1 FROM attendance_capture WHERE event=? AND state='known'", (event,)).fetchone():
        db.execute("INSERT OR IGNORE INTO attendance_scope VALUES(?,?,?)", (event, member, role_ids))


def scope_totals(db, event, *, role=None, member=None, statistics=False):
    capture = db.execute("SELECT state FROM attendance_capture WHERE event=?", (event,)).fetchone()
    known = bool(capture and capture[0] == "known")
    scoped = {row[0] for row in db.execute("""SELECT member FROM attendance_scope s WHERE event=?
        AND (? IS NULL OR EXISTS(SELECT 1 FROM json_each(s.roles) WHERE value=?))
        AND (? IS NULL OR member=?)""", (event, role, role, member, member))}
    if capture and capture[0] == "waiting":
        preview = observed_scope(db, event, int(time.time()))
        if preview is not None:
            known = True
            scoped = {identifier for identifier, roles in preview.items() if (role is None or role in roles)
                      and (member is None or member == identifier)}
    marks = {row[0] for row in db.execute("""SELECT c.member FROM checkins c JOIN events e ON e.id=c.event
        WHERE c.event=? AND c.method='attendance'
        AND (? IS NULL OR c.member=?)
        AND NOT EXISTS(SELECT 1 FROM attendance_removals x WHERE x.event=c.event AND x.member=c.member)
        AND (e.state='completed' AND EXISTS(SELECT 1 FROM completed_lineup f WHERE f.event=c.event AND f.member=c.member)
          OR e.state='active' AND EXISTS(SELECT 1 FROM signups s WHERE s.event=c.event AND s.member=c.member AND s.reserved=0))
        AND (? IS NULL OR EXISTS(SELECT 1 FROM event_member_roles m JOIN json_each(m.roles)
          WHERE m.event=c.event AND m.member=c.member AND value=?))""",
                                         (event, member, member, None if known else role, role))}
    if statistics:
        excluded = {row[0] for row in db.execute("""SELECT x.member FROM rc5_stat_exclusions x JOIN events e
            ON x.guild=e.guild AND x.subject=e.id WHERE e.id=? AND x.category='attendance'""", (event,))}
        if 0 in excluded:
            return (0 if known else None, 0 if known else None, set())
        scoped.difference_update(excluded)
        marks.difference_update(excluded)
        if scoped:
            excused = {row[0] for row in db.execute("""SELECT l.member FROM rc13_leave l
                JOIN events e ON e.guild=l.guild AND e.id=?
                WHERE l.excuse=1 AND l.state IN ('approved','completed')
                  AND l.starts<=e.starts AND l.ends>e.starts""", (event,))}
            scoped.difference_update(excused - marks)
    return (len(scoped) if known else None, len(marks & scoped) if known else None, marks)
