"""Queries shared by Family Hub and the application."""
import json


class FamilyHubData:
    def hub_events(self, guild, now):
        with self.db() as db:
            return [dict(row) for row in db.execute("""SELECT e.title,e.starts,e.event_type,c.capacity,
                (SELECT COUNT(*) FROM signups s WHERE s.event=e.id AND s.reserved=0) AS registered
                FROM events e LEFT JOIN registration_config c ON c.event=e.id
                WHERE e.guild=? AND e.state='active' AND e.starts>=? AND e.message IS NOT NULL
                AND NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=e.id)
                ORDER BY e.starts,e.id LIMIT 5""", (guild,now))]

    def personal_paid(self,guild,member):
        with self.db() as db:
            regular = db.execute("""SELECT COALESCE(SUM(json_extract(line.value,'$.amount')),0) FROM rc4_settlements s
                JOIN json_each(s.snapshot,'$.lines') line WHERE s.guild=? AND s.state='paid' AND NOT EXISTS(SELECT 1 FROM rc7_finance_hidden h
                    WHERE h.guild=s.guild AND h.source='event' AND h.number=s.id)
                AND json_extract(line.value,'$.member')=?""",(guild,member)).fetchone()[0]
            captures = db.execute("""SELECT COALESCE(SUM(json_extract(line.value,'$.amount')),0) FROM capt_sheets s
                JOIN json_each(s.snapshot,'$.entries') line WHERE s.guild=? AND s.state='paid' AND NOT EXISTS(SELECT 1 FROM rc7_finance_hidden h
                    WHERE h.guild=s.guild AND h.source='capt' AND h.number=s.id)
                AND json_extract(line.value,'$.member')=?""",(guild,member)).fetchone()[0]
            calculator = 0
            for row in db.execute("SELECT snapshot FROM manual_payouts s WHERE guild=? AND state='paid' AND NOT EXISTS(SELECT 1 FROM rc7_finance_hidden h WHERE h.guild=s.guild AND h.source='calculator' AND h.number=s.id)",(guild,)):
                snapshot=json.loads(row[0])
                for recipient,line in zip(snapshot["recipients"],snapshot["text"].splitlines()[1:]):
                    if recipient["member"]==member:
                        calculator+=int(line.split(";",2)[1])
        return regular,captures,calculator

    def personal_finances(self,guild,member,*,with_references=False):
        with self.db() as db:
            db.execute("BEGIN")
            rows=[]
            sources=(
                ("event","rc4_settlements","Мероприятие семьи"),
                ("capt","capt_sheets","Капты"),
                ("calculator","manual_payouts","Калькулятор"),
            )
            for source,table,title in sources:
                for row in db.execute(f"""SELECT s.id,stamp,state,snapshot,EXISTS(
                    SELECT 1 FROM rc7_finance_hidden h WHERE h.guild=s.guild AND h.source=? AND h.number=s.id) AS hidden
                    FROM {table} s WHERE guild=? AND state IN ('approved','exported','paid','cancelled')""",(source,guild)):
                    snapshot=json.loads(row["snapshot"])
                    detail=""
                    if source=="calculator":
                        lines=snapshot["text"].splitlines()[1:]
                        amount=sum(int(line.split(";",2)[1]) for person,line in zip(snapshot["recipients"],lines)
                                   if person["member"]==member)
                        detail=snapshot.get("comment","")
                    else:
                        entries=snapshot["entries" if source=="capt" else "lines"]
                        line=next((item for item in entries if item["member"]==member),None)
                        amount=line["amount"] if line else 0
                        if source=="capt" and line:
                            detail=line.get("paid_kills",0)
                        elif source=="event":
                            detail=snapshot.get("title","")
                    if amount>0:
                        rows.append(dict(title=title,stamp=row["stamp"],amount=amount,
                                         paid=row["state"]=="paid",detail=detail,ledger_state=row["state"],
                                         invalid=bool(row["hidden"]) or row["state"]=="cancelled"))
                        if with_references:
                            rows[-1]["reference"] = f"{source}/{row['id']}"
            for event in db.execute("""SELECT e.* FROM events e JOIN capt_results r ON r.event=e.id
                JOIN completed_lineup l ON l.event=e.id AND l.member=?
                WHERE e.guild=? AND e.event_type='capt' AND e.state='completed' AND r.approved IS NOT NULL
                  AND r.outcome='win' AND NOT EXISTS(SELECT 1 FROM purged_events p WHERE p.event=e.id)
                  AND NOT EXISTS(SELECT 1 FROM capt_sheet_events c WHERE c.event=e.id AND c.reserved=1)""",(member,guild)):
                player=next((item for item in self._capture_due_players(db,event) if item["member"]==member),None)
                if player:
                    rows.append(dict(title="Капты",stamp=event["completed_at"] or event["starts"],amount=player["amount"],
                                     paid=False,detail=player["kills"] or "",ledger_state="due",invalid=False))
                    if with_references:
                        rows[-1]["reference"] = f"due/{event['id']}"
        return sorted(rows,key=lambda row:row["stamp"],reverse=True)
