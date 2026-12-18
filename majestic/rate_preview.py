"""Text for the same rate plan in Discord and Qt."""
from collections import Counter


def amount(value):
    return f"{value:,}".replace(",", " ")


def summary_lines(plan):
    reasons=Counter(row["reason"] for row in plan["exclusions"])
    return [
        f"За килл: {amount(plan['old'])} → {amount(plan['rate'])} $",
        f"За 500 урона: {amount(plan['old_damage'])} → {amount(plan['damage_rate'])} $",
        f"Начислено: {amount(plan['before'])} → {amount(plan['after'])} $",
        f"Разница: {'+' if plan['delta'] > 0 else ''}{amount(plan['delta'])} $",
        f"Затронуто: {len(plan['events'])} · Исключено: {len(plan['exclusions'])}",
        " · ".join(f"{reason}: {count}" for reason,count in reasons.items()),
    ]


def event_lines(plan):
    for event in plan["events"]:
        kind="Индивидуальная" if event["individual"] else "Общая"
        result={"win":"Победа","loss":"Поражение"}.get(event["outcome"],"Результат ожидается")
        if event["pending"] and event["outcome"]:
            result += " · ожидает утверждения"
        old_damage="—" if event["damage_old"] is None else amount(event["damage_old"])
        new_damage="—" if event["damage_target"] is None else amount(event["damage_target"])
        yield (event, [
            f"{kind} · {result}",
            f"Ставки: {amount(event['rate'])} → {amount(plan['rate'])} $ / килл · {old_damage} → {new_damage} $ / 500",
            f"Киллы: {event['kills']} · Урон: {event['damage']} · {amount(event['before'])} → {amount(event['after'])} $",
        ])
