import asyncio
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from majestic.bot import FamilyBot
from majestic.render import event_embed
from majestic.store import Store
from test_audit_scenarios import Interaction
from test_discord_inventory import Gateway, guild_payload


class VisualUpdateTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "isolated.sqlite")

    def event(self, *, guild=11, starts=None, kind="regular"):
        return self.store.create(guild=guild, channel=100, organizer=1, role=0, title="Тест",
                                 description="", starts=starts or int(time.time())+900, place="", kind="Тест",
                                 mandatory=False, emergency=False, members=[], event_type=kind,
                                 registration={"capacity": 3})

    def test_upgrade_repairs_ready_reserve_without_releasing_new_main(self):
        event = self.event()
        self.store.message(event, 321)
        self.store.save_rank_priorities(11, True, [9,8])
        for member, roles in ((1,[8]),(2,[9]),(3,[9]),(4,[])):
            self.store.signup(event, member, str(member), roles)
        with self.store.db() as db:
            db.execute("UPDATE signups SET reserved=1 WHERE event=?", (event,))
            db.executemany("INSERT INTO checkins VALUES(?,?,'ready',?)",
                           ((event, member, int(time.time())) for member in (1,2,3)))
            db.execute("INSERT INTO replacement_runs VALUES(?,?)", (event,int(time.time())))
            db.execute("INSERT INTO replacement_offers VALUES(?,?,?,'pending')", (event,2,int(time.time())+60))
            db.execute("PRAGMA user_version=14")
        upgraded = Store(self.store.path)
        self.assertEqual([(r["member"],r["reserved"]) for r in upgraded.lineup(event)], [(1,0),(2,0),(3,0),(4,1)])
        self.assertEqual(upgraded.process_replacements(int(time.time())), ([], []))
        self.assertEqual(len(list(Path(self.store.path).parent.glob("*.pre-2.6-*.sqlite3"))),1)

    def test_short_notice_swaps_only_ready_candidates_and_publishes_no_offer(self):
        starts = int(time.time())+180
        event = self.event(starts=starts)
        self.store.message(event, 123)
        for member in range(1,5):
            self.store.signup(event,member,str(member),[])
        self.store.ready(event,4)
        self.assertTrue(self.store.checkin(event,1))
        self.assertEqual(self.store.process_replacements(starts-120),([event],[]))
        self.assertEqual(self.store.process_replacements(starts-60),([],[]))
        self.assertEqual([p["member"] for p in self.store.lineup(event) if not p["reserved"]],[1,2,4])
        self.assertEqual(self.store.auto_close(starts),[event])
        self.assertEqual(self.store.event(event)["state"],"active")

    def test_legacy_finance_history_pages_use_event_and_guild_ids(self):
        for n in range(27):
            event = self.event(kind="capt" if n==0 else "regular")
            with patch("majestic.store.time.time",return_value=1_650_000_000+n):
                if n == 0:
                    self.store.finish_capt(11,event,101,"win")
                    with self.store.db() as db:
                        db.execute("DELETE FROM capt_results WHERE event=?", (event,))
                        db.execute("INSERT INTO bonus_exports VALUES(?,1,101,1650000000,'{}')", (event,))
                else:
                    self.store.transition(event,"completed")
        old = self.event()
        with self.store.db() as db:
            db.execute("UPDATE events SET state='completed' WHERE id=?", (old,))
        other = self.event(guild=22)
        self.store.transition(other,"completed")
        first, pages = self.store.finance_events(11, "тЕсТ")
        second, _ = self.store.finance_events(11, "тЕсТ", page=1)
        self.assertEqual((pages,len(first),len(second)),(2,25,3))
        self.assertEqual(len({r["id"] for r in [*first,*second]}),28)
        self.assertNotIn(other,{r["id"] for r in [*first,*second]})
        self.assertEqual(len(self.store.finance_events(11,kind="capt")[0]),1)
        with self.assertRaisesRegex(ValueError,"достоверный"):
            self.store.finance_lineup(11,old)

    def test_static_is_not_appended_when_present_in_server_nickname(self):
        event = self.event()
        self.store.update_directory(11,[],profiles=[(1,"Garpi","423305","",{},"Garpi | 423305","")])
        self.store.signup(event,1,"Garpi",[])
        embed = event_embed(self.store.event(event),self.store.registration(event),
                            [dict(row) for row in self.store.lineup(event)])
        self.assertIn("<@1>",embed.description)
        self.assertNotIn("#423305",embed.description)

    def test_wizard_back_keeps_time_and_prevents_double_publish(self):
        async def run():
            guild = Gateway(self.store,[guild_payload(100,"Test")]).guilds[0]
            owner = guild.get_member(92)
            self.store.update_settings(100, channels={"capt":110,"capt_voice":111}, family_roles=[101], access={"caller":[102]})
            async with FamilyBot(self.store) as bot:
                switches = {"send": AsyncMock(return_value=SimpleNamespace(id=900))}
                with patch.multiple(discord.TextChannel,**switches):
                    def interaction():
                        return Interaction(guild,owner)
                    start = interaction()
                    command = bot.tree.get_command("капт")
                    self.assertFalse(command.parameters)
                    await command.callback(start)
                    quick = interaction()
                    await start.response_view().children[0].callback(quick)
                    preview = interaction()
                    await quick.response_view().children[-1].callback(preview)
                    self.assertIn("<#111>",preview.response.send_message.call_args.kwargs["embed"].description)
                    back = interaction()
                    await preview.response_view().children[0].callback(back)
                    self.assertIn("Капт",back.response.send_message.call_args.kwargs["embed"].description)
                    latest = interaction()
                    await back.response_view().children[-1].callback(latest)
                    publish = latest.response_view().children[-1]
                    await publish.callback(interaction())
                    with self.assertRaises(ValueError):
                        await publish.callback(interaction())
                    self.assertEqual(len(self.store.events(100)),1)
                    self.assertEqual(self.store.event_preferences(100,owner.id,"capt")["voice"],111)
                    self.assertEqual(self.store.event_preferences(100,owner.id,"regular"),{})
        asyncio.run(run())

    def test_role_picker_search_apply_and_cancel(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication, QCheckBox, QDialogButtonBox, QLineEdit, QListWidget
        from majestic.widgets import MultiChoice

        app = QApplication.instance() or QApplication([])
        widget = MultiChoice([(i,f"Role {i:02}") for i in range(15)], [2])
        output = []
        def interact(apply):
            dialog = app.activeModalWidget()
            listing = dialog.findChild(QListWidget)
            dialog.findChild(QLineEdit).setText("rOlE 10")
            output.append(sum(not listing.item(i).isHidden() for i in range(listing.count())))
            dialog.findChildren(QCheckBox)[10].click()
            text = "Применить" if apply else "Отмена"
            next(button for button in dialog.findChild(QDialogButtonBox).buttons() if button.text() == text).click()
        QTimer.singleShot(0,lambda:interact(False))
        widget.edit()
        self.assertEqual(widget.selected,[2])
        QTimer.singleShot(0,lambda:interact(True))
        widget.edit()
        self.assertEqual(widget.selected,[2,10])
        self.assertEqual(output,[1,1])
