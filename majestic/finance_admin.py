"""Logical financial cleanup: immutable payment snapshots and permanent debt tombstones."""
import json
from pathlib import Path
import sqlite3
import tarfile
from tempfile import TemporaryDirectory
import time

from scripts.server_backup import bundle, restore_bundle


LEDGER = """SELECT 'event' source,id number,state,stamp,json_extract(snapshot,'$.total') amount FROM rc4_settlements WHERE guild=:guild
    UNION ALL SELECT 'capt',id,state,stamp,json_extract(snapshot,'$.total') FROM capt_sheets
        WHERE guild=:guild AND NOT EXISTS(SELECT 1 FROM json_each(selection) chosen JOIN events e ON e.id=chosen.value
            WHERE e.guild=:guild AND e.state='active')
    UNION ALL SELECT 'calculator',id,state,stamp,json_extract(snapshot,'$.total') FROM manual_payouts WHERE guild=:guild
    UNION ALL SELECT 'bonus',e.id,'legacy',max(a.stamp),max(json_extract(a.data,'$.total'))
        FROM bonus_exports a JOIN events e ON e.id=a.event WHERE e.guild=:guild AND e.state<>'active' GROUP BY e.id
    UNION ALL SELECT 'contract',e.id,'legacy',a.stamp,NULL
        FROM contract_payouts a JOIN events e ON e.id=a.event WHERE e.guild=:guild AND e.state<>'active'"""


class FinanceAdministration:
    @staticmethod
    def _finance_hidden(db,guild,source,number):
        return db.execute("SELECT 1 FROM rc7_finance_hidden WHERE guild=? AND source=? AND number=?",
                          (guild,source,number)).fetchone() is not None

    def finance_overview(self,guild):
        with self.db() as db:
            amounts={"accrued":0,"paid":0,"reserved":0,"unpriced":0}
            rows=db.execute("SELECT * FROM ("+LEDGER+""") ledger WHERE NOT EXISTS(
                SELECT 1 FROM rc7_finance_hidden h WHERE h.guild=:guild AND h.source=ledger.source AND h.number=ledger.number)
                AND state IN ('approved','exported','paid')""",{"guild":guild})
            for row in rows:
                if row["amount"] is None:
                    amounts["unpriced"]+=1
                    continue
                amount=row["amount"]
                amounts["accrued"]+=amount
                amounts["paid" if row["state"]=="paid" else "reserved"]+=amount
            return amounts

    def _regular_due(self,db,guild,event):
        if self._settlement_blocked(db,event):
            return None
        title,players=self._settlement_players(db,guild,event,True)
        recent=self._registration_options(db,event).get("rc5_event")
        payable=[p for p in players if p["selected"] or not recent]
        if not payable:
            return None
        return title,payable

    def _capture_due(self,db,row):
        return sum(p["amount"] for p in self._capture_due_players(db,row))

    def _capture_due_players(self,db,row):
        details=self._capt_details(db,row)
        if (not details["approved"] or details["outcome"]!="win" or details["legacy_paid"] or details["sheet_state"]
                or self._finance_hidden(db,row["guild"],"capt_due",row["id"])):
            return []
        row_config=db.execute("SELECT data FROM settings WHERE guild=?",(row["guild"],)).fetchone()
        config=json.loads(row_config[0]).get("finance",{}) if row_config else {}
        if roles:=set(config.get("capt_exclude_roles",())):
            excluded={p["member"] for p in db.execute("SELECT member,roles FROM finance_lineup WHERE event=?",(row["id"],))
                      if roles.intersection(json.loads(p["roles"]))}
        else:
            excluded=set()
        excluded.update(config.get("capt_exclude_users",()))
        return [p for p in details["players"] if p["member"] not in excluded and p["amount"]>0]

    def discord_regular_dues(self,guild,offset=0,*,archived=False):
        with self.db() as db:
            events=db.execute("""SELECT e.id,e.title,e.starts FROM events e JOIN finalized_rosters f ON f.event=e.id
                WHERE e.guild=? AND e.event_type='regular' AND e.state='completed'
                AND EXISTS(SELECT 1 FROM rc6_archived_events a WHERE a.guild=e.guild AND a.event=e.id)=?
                AND (? OR NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=e.id))
                AND NOT EXISTS(SELECT 1 FROM purged_events p WHERE p.event=e.id)
                ORDER BY e.starts DESC,e.id DESC""",(guild,archived,archived))
            rows=[]
            for row in events:
                if self._regular_due(db,guild,row["id"]):
                    rows.append(dict(row))
                    if len(rows)==offset+21:
                        break
            return rows[offset:offset+21]

    def discord_capture_dues(self,guild,day,*,archived=False):
        _,start,end=self._capt_dates(day,self.settings(guild)["zone"])
        with self.db() as db:
            rows=db.execute("""SELECT e.* FROM events e WHERE e.guild=? AND e.event_type='capt' AND e.state='completed'
                AND COALESCE(e.completed_at,e.starts)>=? AND COALESCE(e.completed_at,e.starts)<?
                AND EXISTS(SELECT 1 FROM rc6_archived_events a WHERE a.guild=e.guild AND a.event=e.id)=?
                AND (? OR NOT EXISTS(SELECT 1 FROM hidden_events h WHERE h.event=e.id))
                AND NOT EXISTS(SELECT 1 FROM purged_events p WHERE p.event=e.id) ORDER BY e.starts,e.id""",
                (guild,start,end,archived,archived)).fetchall()
            result=[]
            for row in rows:
                if amount:=self._capture_due(db,row):
                    result.append(dict(row)|{"amount":amount})
            return result

    def _finance_plan(self,db,guild,mode):
        from .payouts import fingerprint
        if mode not in ("closed","full"):
            raise ValueError("Выберите режим очистки.")
        rows=[dict(row) for row in db.execute("SELECT * FROM ("+LEDGER+""") ledger WHERE NOT EXISTS(
            SELECT 1 FROM rc7_finance_hidden h WHERE h.guild=:guild AND h.source=ledger.source AND h.number=ledger.number)
            ORDER BY source,number""",{"guild":guild})]
        if mode=="full":
            for row in db.execute("""SELECT e.* FROM events e JOIN finalized_rosters f ON f.event=e.id
                WHERE e.guild=? AND e.state='completed'
                AND NOT EXISTS(SELECT 1 FROM purged_events p WHERE p.event=e.id) ORDER BY e.id""",(guild,)):
                if row["event_type"]=="capt":
                    if amount:=self._capture_due(db,row):
                        rows.append(dict(source="capt_due",number=row["id"],state="due",stamp=row["revision"],amount=amount))
                elif self._regular_due(db,guild,row["id"]):
                    rows.append(dict(source="event_due",number=row["id"],state="due",stamp=row["revision"],amount=None))
        categories={}
        selected=[]
        for row in rows:
            status=row["state"]
            group="closed" if status in ("paid","cancelled","legacy") else "reserved" if status in ("approved","exported") else "draft" if status=="draft" else "due"
            if mode=="closed" and group!="closed":
                continue
            result=categories.setdefault(group,dict(count=0,amount=0,unknown=0))
            result["count"]+=1
            result["amount"]+=row["amount"] or 0
            result["unknown"]+=row["amount"] is None
            selected.append(row)
        return selected,dict(mode=mode,categories=categories,digest=fingerprint([guild,mode,selected]),count=len(selected))

    def finance_cleanup_plan(self,guild,mode):
        with self.db() as db:
            db.execute("BEGIN")
            return self._finance_plan(db,guild,mode)[1]

    def prepare_finance_cleanup(self,guild,actor,mode,receipt,digest):
        self._check_reset_receipt(receipt)
        plan=self.finance_cleanup_plan(guild,mode)
        if plan["digest"]!=digest or not plan["count"]:
            raise ValueError("Данные изменились или история пуста. Откройте новый предпросмотр.")
        try:
            source=Path(self.path)
            backup=bundle(source,source.parent/"backups")
            with TemporaryDirectory(dir=backup.parent) as directory:
                restore_bundle(backup,Path(directory)/"restored")
            checksum=self._reset_checksum(backup)
        except (OSError,ValueError,sqlite3.Error,tarfile.TarError,KeyError):
            self.audit(guild,None,actor,"Очистка выплат · проверка копии не пройдена")
            raise ValueError("Резервная копия не прошла проверку. Очистка отменена.") from None
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if self._finance_plan(db,guild,mode)[1]["digest"]!=digest:
                raise ValueError("Данные изменились при создании копии. Откройте новый предпросмотр.")
            db.execute("DELETE FROM rc7_finance_operations WHERE expires<? AND result IS NULL",(int(time.time()),))
            db.execute("""INSERT OR IGNORE INTO rc7_finance_operations VALUES(?,?,?,?,?,?,?,NULL)""",
                       (guild,actor,receipt,digest,str(backup),checksum,int(time.time())+600))
        return {"sha256":checksum}

    def apply_finance_cleanup(self,guild,actor,mode,receipt,digest,phrase,*,renounce=False):
        self._check_reset_receipt(receipt)
        if phrase!="ОЧИСТИТЬ ВЫПЛАТЫ" or (mode=="full" and renounce is not True):
            raise ValueError("Не подтверждена очистка выплат и аннулирование выбранных обязательств.")
        def operation(db):
            row=db.execute("SELECT * FROM rc7_finance_operations WHERE guild=? AND actor=? AND receipt=?",
                           (guild,actor,receipt)).fetchone()
            if not row or row["digest"]!=digest or (not row["result"] and row["expires"]<time.time()):
                raise ValueError("Проверьте копию для текущего предпросмотра.")
            return row
        with self.db() as db:
            saved=operation(db)
            if saved["result"]:
                return json.loads(saved["result"])
        try:
            valid=self._reset_checksum(saved["backup"])==saved["checksum"]
        except OSError:
            valid=False
        if not valid:
            raise ValueError("Контрольная сумма копии изменилась. Очистка отменена.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            saved=operation(db)
            if saved["result"]:
                return json.loads(saved["result"])
            rows,plan=self._finance_plan(db,guild,mode)
            if plan["digest"]!=digest or not rows:
                raise ValueError("Финансовые данные изменились. Выполните новый предпросмотр.")
            db.executemany("INSERT INTO rc7_finance_hidden VALUES(?,?,?,?)",
                           ((guild,row["source"],row["number"],receipt) for row in rows))
            result=plan|{"sha256":saved["checksum"]}
            db.execute("UPDATE rc7_finance_operations SET result=? WHERE guild=? AND actor=? AND receipt=?",
                       (json.dumps(result),guild,actor,receipt))
            self._invalidate_finance_panels(db,guild)
            caption="аннулирование подтверждено" if mode=="full" else "долги сохранены"
            self._log(db,guild,None,actor,f"Очистка выплат · {receipt} · {caption} · записей {len(rows)} · SHA-256 {saved['checksum']}")
            return result

    def _invalidate_finance_panels(self,db,guild):
        self._queue_reset_sync(db,guild,"panels")
        db.execute("""INSERT INTO rc6_reset_revisions VALUES(?,1)
            ON CONFLICT(guild) DO UPDATE SET revision=revision+1""",(guild,))

    def event_deletion_preview(self,guild,event):
        with self.db() as db:
            return self._event_deletion_preview(db,guild,event)

    def _event_deletion_preview(self,db,guild,event):
        row=db.execute("SELECT * FROM rc6_visible_events WHERE guild=? AND id=? AND state<>'active'",(guild,event)).fetchone()
        if not row:
            raise ValueError("Мероприятие недоступно.")
        if row["event_type"]=="capt":
            amount=self._capture_due(db,row)
            reserved=db.execute("""SELECT sum(json_extract(line.value,'$.amount')) FROM capt_sheet_events i
                JOIN capt_sheets s ON s.id=i.sheet JOIN json_each(s.snapshot,'$.entries') recipient
                JOIN json_each(recipient.value,'$.details') line WHERE i.event=? AND s.guild=?
                AND i.reserved=1 AND s.state IN ('approved','exported') AND json_extract(line.value,'$.event')=i.event
                AND NOT EXISTS(SELECT 1 FROM rc7_finance_hidden h WHERE h.guild=s.guild AND h.source='capt' AND h.number=s.id)""",
                (event,guild)).fetchone()[0]
            return dict(title=row["title"],amount=amount+(reserved or 0),unpriced=False)
        if row["state"]=="completed":
            amount=db.execute("""SELECT json_extract(s.snapshot,'$.total') FROM rc4_settlements s
                WHERE s.event=? AND s.guild=? AND s.state='exported'
                AND NOT EXISTS(SELECT 1 FROM rc7_finance_hidden h WHERE h.guild=s.guild AND h.source='event' AND h.number=s.id)""",
                (event,guild)).fetchone()
            due=self._regular_due(db,guild,event)
            return dict(title=row["title"],amount=amount[0] if amount and amount[0] else 0,
                        unpriced=bool(due or amount and amount[0] is None))
        return dict(title=row["title"],amount=0,unpriced=False)
