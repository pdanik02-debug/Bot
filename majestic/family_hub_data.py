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
