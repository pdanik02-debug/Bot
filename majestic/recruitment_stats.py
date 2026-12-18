"""Recruitment cohorts, attribution and exports shared by reporting clients."""
import csv
import io
from datetime import datetime
from zoneinfo import ZoneInfo


UNKNOWN = "Профиль не синхронизирован"


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def metrics():
    return dict(total=0, waiting=0, accepted=0, rejected=0, interviews=0, finished=0, retained=0, left=0, unknown=0,
                duration=0, timed=0)


def summarize(rows, profiles, active, membership, start, end, zone, *, decision_start=None, monthly=False):
    zone = ZoneInfo(zone)
    minimum = start if decision_start is None else decision_start
    people = {member: metrics() for member in active}
    history = {}
    overall = metrics()
    trend = {}

    def bucket(stamp):
        day = datetime.fromtimestamp(stamp, zone)
        return trend.setdefault(day.strftime("%Y-%m" if monthly else "%Y-%m-%d"), metrics())

    for row in rows:
        if start <= row["created"] < end and not dict(row).get("statistics_hidden"):
            if not dict(row).get("cohort_hidden"):
                overall["total"] += 1
                bucket(row["created"])["total"] += 1
            if row["status"] in ("pending", "processing"):
                overall["waiting"] += 1
        status, decided, interviewer, interview = (row[key] for key in ("status", "decided", "interviewer", "interview_at"))
        if interview is not None and minimum <= interview < end:
            overall["interviews"] += 1
            bucket(interview)["interviews"] += 1
            if interviewer:
                people.setdefault(interviewer, metrics())["interviews"] += 1
                history.setdefault(interviewer, {})[row["id"]] = row
        finished = row["interview_finished"]
        if finished is not None and minimum <= finished < end:
            overall["finished"] += 1
            if interviewer:
                people.setdefault(interviewer, metrics())["finished"] += 1
                history.setdefault(interviewer, {})[row["id"]] = row
        if status not in ("accepted", "rejected") or decided is None or not minimum <= decided < end:
            continue
        targets = [overall, bucket(decided)]
        actor = row["actor"]
        if actor:
            targets.append(people.setdefault(actor, metrics()))
            history.setdefault(actor, {})[row["id"]] = row
        for target in targets:
            target[status] += 1
            if status == "accepted":
                target[membership.get(row["member"], "unknown")] += 1
            if 0 < row["created"] <= decided:
                target["duration"] += decided - row["created"]
                target["timed"] += 1

    def enrich(item):
        item["decided"] = item["accepted"] + item["rejected"]
        item["acceptance"] = ratio(item["accepted"], item["decided"])
        item["retention"] = ratio(item["retained"], item["retained"] + item["left"])
        item["mean_seconds"] = ratio(item["duration"], item["timed"])

    enrich(overall)
    for member, item in people.items():
        item.update(profiles.get(member, {}))
        item["name"] = item.get("name") or UNKNOWN
        item["member"] = member
        enrich(item)
    return dict(overall=overall, people=list(people.values()), history=history,
                trend=dict(sorted(trend.items())), membership=membership, profiles=profiles)


def statistics_csv(items):
    def safe(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
            return "'" + value
        return value

    output = io.StringIO(newline="")
    writer = csv.writer(output, delimiter=";")
    writer.writerow(("Рекрутер", "Static ID", "Discord ID", "Рассмотрено", "Принято", "Отказано",
                     "Назначено интервью", "Остались", "Вне семьи", "Неизвестно",
                     "Принятие (%)", "Удержание (%)", "Среднее время (сек)"))
    for row in items:
        writer.writerow([safe(row.get(key, "")) for key in
                         ("name", "static", "member", "decided", "accepted", "rejected", "interviews",
                          "retained", "left", "unknown")] +
                        ["" if row[key] is None else round(row[key] * scale, 2)
                         for key, scale in (("acceptance", 100), ("retention", 100), ("mean_seconds", 1))])
    return output.getvalue()
