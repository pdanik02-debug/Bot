"""Read-only timeline over the original audit sources."""
import re


def work_journal(store, guild, areas, query="", member=None):
    rows = []
    with store.db() as db:
        for row in db.execute("""SELECT area,actor,member,stamp,action,detail FROM rc11_audit
            WHERE guild=? AND (? IS NULL OR member=?) ORDER BY id DESC LIMIT 1000""", (guild, member, member)):
            item = dict(row)
            if item["action"] in ("Настройки изменены", "Канал журнала изменён", "Изменён каталог рангов"):
                item["area"] = "administration"
            if item["area"] in areas:
                rows.append(item)
        if "leave" in areas:
            captions = {"submitted": "Подана заявка на отпуск", "approve": "Отпуск одобрен",
                        "reject": "Заявка на отпуск отклонена", "started": "Отпуск начался",
                        "extend": "Отпуск продлён", "finish": "Отпуск завершён досрочно",
                        "completed": "Отпуск завершён", "cancel": "Заявка на отпуск отменена",
                        "cancelled": "Заявка на отпуск закрыта"}
            for row in db.execute("""SELECT h.actor,l.member,h.stamp,h.action,h.detail
                FROM rc13_leave_history h JOIN rc13_leave l ON l.id=h.request WHERE l.guild=?
                AND (? IS NULL OR l.member=?) ORDER BY h.id DESC LIMIT 1000""", (guild, member, member)):
                rows.append(dict(row) | {"area": "leave", "action": captions.get(row["action"], "Изменён отпуск")})
        if "voice" in areas:
            for row in db.execute("""SELECT member,previous,channel,stamp,duration FROM rc13_voice_log WHERE guild=?
                AND (? IS NULL OR member=?) ORDER BY id DESC LIMIT 1000""", (guild, member, member)):
                rows.append(dict(row) | {"area": "voice", "actor": None, "action": "Переход между каналами" if
                    row["previous"] and row["channel"] else "Вход в голосовой канал" if row["channel"]
                    else "Выход из голосового канала", "detail": f"Длительность: {row['duration']} с"
                    if row["duration"] is not None else ""})
        if member is None and {"events", "recruitment", "finance"}.intersection(areas):
            for row in db.execute("""SELECT actor,event,stamp,action FROM action_log WHERE guild=?
                ORDER BY id DESC LIMIT 1000""", (guild,)):
                action = row["action"]
                if action.startswith("Рекрутинг · заявка №"):
                    area = "recruitment"
                elif re.match(r"^Сбор (завершён|отменён)$|^Мероприятие отменено$|^Изменён сбор", action):
                    area = "events"
                else:
                    continue
                if area in areas:
                    rows.append(dict(row) | {"area": area, "member": None,
                                            "detail": f"Мероприятие №{row['event']}" if row["event"] else ""})
    needle = query.casefold()
    rows.sort(key=lambda row: row["stamp"], reverse=True)
    return [row for row in rows if not needle or any(needle in str(row[key]).casefold()
                for key in ("action", "detail", "actor", "member"))][:100]
