import asyncio
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from majestic.bot import FamilyBot, publish
from majestic.family_features import QUESTIONS
from majestic.help_discord import GUIDE
from majestic.interviews import invitation, interview_channels
from majestic.service_discord import finance_menu
from majestic.store import Store
from majestic.workspace import month_window
from test_audit_scenarios import Interaction
from test_discord_inventory import Gateway, guild_payload


class ReleaseThreeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "isolated.sqlite3"
        self.store = Store(self.path)

    def event(self, guild=100, **registration):
        return self.store.create(guild=guild, channel=110, organizer=2, role=0, title="Сбор",
                                 description="", starts=int(time.time()) + 900, place="", kind="Сбор",
                                 mandatory=False, emergency=False, members=[(2,"Один"),(3,"Два")],
                                 registration=registration or {"capacity":1})

    def test_ready_dispatches_by_current_transactional_roster(self):
        event = self.event()
        self.store.signup(event, 2, "Main", [])
        self.store.signup(event, 3, "Reserve", [])
        self.assertEqual(self.store.mark_player(event, 3), ("ready", True))
        self.assertEqual(self.store.mark_player(event, 2), ("attendance", True))
        self.store.leave(event, 2)
        self.assertFalse(next(row for row in self.store.lineup(event) if row["member"] == 3)["present"])
        self.assertEqual(self.store.mark_player(event, 3), ("attendance", True))
        self.assertEqual(self.store.mark_player(event, 3), ("attendance", False))

    def test_voice_waits_when_full_and_reserves_pending_moves(self):
        class Voice:
            def __init__(self, identifier, members):
                self.id, self.members, self.name = identifier, members, str(identifier)
                self.user_limit = 2

            def permissions_for(self, member):
                return NS(connect=True, view_channel=True, move_members=True)

        async def run():
            waiting, first, second = Voice(1, []), Voice(2, [NS(id=90),NS(id=91)]), Voice(3, [NS(id=92)])
            guild = NS(id=100, me=NS(id=99), get_channel={1:waiting,2:first,3:second}.get)
            config = dict(waiting_voice=1, interview_voice_1=2, interview_voice_2=3)
            candidates = [NS(id=identifier, voice=NS(channel=waiting), move_to=AsyncMock()) for identifier in (2,3)]
            with patch("majestic.interviews.discord.VoiceChannel", Voice):
                async with FamilyBot(self.store) as bot:
                    _, status = await invitation(bot, guild, candidates[0], config)
                    self.assertIn("направлен", status)
                    first.members.clear()
                    message, status = await invitation(bot, guild, candidates[0], config)
                    self.assertIsNone(message)
                    self.assertIn("уже запрошен", status)
                    first.members.extend([NS(id=90), NS(id=91)])
                    candidates[0].move_to.assert_awaited_once()
                    message, status = await invitation(bot, guild, candidates[1], config)
                    self.assertIn("<#1>", message)
                    self.assertIn("обе", status.casefold())
                    candidates[1].move_to.assert_not_awaited()
                    second.user_limit = 3
                    with self.assertRaisesRegex(ValueError, "лимит 2"):
                        interview_channels(guild, config)
        asyncio.run(run())

    def test_rescheduling_rearms_a_replacement_pass_without_offers(self):
        event = self.event()
        self.store.message(event, 999)
        starts = self.store.event(event)["starts"]
        self.store.process_replacements(starts - 300)
        with self.store.db() as db:
            self.assertIsNotNone(db.execute("SELECT stamp FROM replacement_runs WHERE event=?", (event,)).fetchone())
        self.assertTrue(self.store.edit(event, "Сбор", "", starts + 600, "", "Сбор"))
        self.store.process_replacements(starts + 300)
        with self.store.db() as db:
            self.assertEqual(db.execute("SELECT stamp FROM replacement_runs WHERE event=?", (event,)).fetchone()[0],
                             starts + 300)

    def test_publish_reuses_nonce_if_message_recording_fails(self):
        async def run():
            event = NS(message=None, emergency=False)
            channel = NS(send=AsyncMock(return_value=NS(id=345)))
            bot = NS(call=AsyncMock(side_effect=[vars(event), OSError(), vars(event), None]),
                     event_lock=lambda _: asyncio.Lock(), presentation=AsyncMock(side_effect=[{"content": ""}, {"content": ""}]),
                     roster_files=AsyncMock(return_value=[]), telegram=None)
            with self.assertRaises(OSError):
                await publish(bot, 42, channel, None, {"test": True})
            await publish(bot, 42, channel, None, {"test": True})
            self.assertEqual([call.kwargs["nonce"] for call in channel.send.await_args_list], ["cramer-event-42"] * 2)
        asyncio.run(run())

    def test_old_draft_migrates_and_old_windows_cannot_overwrite_or_submit(self):
        answers = {question["id"]: "42" if question["type"] == "number" else "Example" for question in QUESTIONS}
        self.store.recruitment_draft(100, 2, QUESTIONS, answers)
        with self.store.db() as db:
            db.execute("ALTER TABLE recruitment_drafts DROP COLUMN revision")
            db.execute("ALTER TABLE recruitment_drafts DROP COLUMN draft_key")
            db.execute("PRAGMA user_version=15")
        updated = Store(self.path)
        self.assertEqual(updated.recruitment_draft(100,2), (QUESTIONS,answers))
        backup, = self.path.parent.glob("*.pre-3.0-*.sqlite3")
        with closing(sqlite3.connect(backup)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (15,))
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
        _, _, original = updated.recruitment_draft(100,2,versioned=True)
        _, _, changed = updated.recruitment_draft(100,2,answers={"age":"45"},expected=original,versioned=True)
        with self.assertRaisesRegex(ValueError, "уже изменился"):
            updated.recruitment_draft(100,2,answers={"age":"22"},expected=original,versioned=True)
        with self.assertRaisesRegex(ValueError, "уже изменился"):
            updated.recruitment_submit(100,2,b"old photo","image.png",expected=original)
        app = updated.recruitment_submit(100,2,b"latest photo","image.png",expected=changed)
        self.assertEqual(updated.recruitment_row(100,app)["photo"], b"latest photo")

    def test_guide_contains_18_registered_commands_and_shows_live_arguments(self):
        async def run():
            guild = Gateway(self.store, [guild_payload(100,"Test")]).guilds[0]
            async with FamilyBot(self.store) as bot:
                commands = {item.name:item for item in bot.tree.get_commands()}
                self.assertEqual(len(commands),18)
                self.assertEqual(set(commands),set(GUIDE))
                for name, command in commands.items():
                    self.assertTrue(command.description, name)
                    self.assertTrue(command.guild_only, name)
                interaction = Interaction(guild,guild.get_member(93))
                await commands["помощь"].callback(interaction)
                view = interaction.response_view()
                picker = view.children[1]
                picker._values = ["управление"]
                details = Interaction(guild,guild.get_member(93))
                await picker.callback(details)
                text = details.response.send_message.call_args.args[0]
                self.assertIn("номер — обязательный",text)
                self.assertIn("модератор",text)
                with self.assertRaises(ValueError):
                    await picker.callback(Interaction(guild,guild.get_member(92)))
        asyncio.run(run())

    def test_finance_confirmation_keeps_preview_and_rechecks_actor(self):
        async def run():
            guild = Gateway(self.store, [guild_payload(100,"Test")]).guilds[0]
            actor = guild.get_member(92)
            self.store.update_settings(100, finance={"roles":[102]})
            self.store.update_directory(100, [], profiles=[(2,"One","12","",{},"One | 12","")])
            event = self.event()
            self.store.signup(event,2,"One",[])
            self.store.transition(event,"completed")
            state = {"profit":"101","percent":"50","excluded":[]}
            async with FamilyBot(self.store) as bot:
                first = Interaction(guild,actor)
                await finance_menu(bot,first,100,event,actor.id,"bonus",state)
                state["excluded"].append(2)
                second = Interaction(guild,actor)
                await first.response_view().children[0].callback(second)
                final = Interaction(guild,actor)
                await second.response_view().children[0].callback(final)
                self.assertEqual(self.store.bonus_export(100,event,actor.id)[0]["each"],50)
        asyncio.run(run())

    def test_month_boundary_uses_server_zone_across_all_three_roles(self):
        class FixedDate(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 2, 28, 22, 30, tzinfo=timezone.utc).astimezone(tz)

        self.store.update_settings(100, zone="Asia/Jerusalem")
        with patch("majestic.workspace.datetime", FixedDate):
            first, last = month_window("Asia/Jerusalem")
        self.assertEqual(first, int(datetime(2026,2,28,22,tzinfo=timezone.utc).timestamp()))
        event = self.event()
        self.store.signup(event,2,"Caller",[])
        self.store.mark_player(event, 2)
        answers = {question["id"]: "42" if question["type"] == "number" else "Candidate" for question in QUESTIONS}
        self.store.recruitment_draft(100, 4, QUESTIONS, answers)
        app = self.store.recruitment_submit(100, 4, b"fixture", "image.png")
        with patch("time.time", return_value=first):
            self.store.transition(event,"completed")
            self.store.recruitment_action(100,app,2,"claim")
            self.store.recruitment_action(100,app,2,"accepted")
        self.assertEqual(sum(row["present"] for row in self.store.report(100,member=2,since=first,until=last-1)),1)
        self.assertEqual([row["organizer"] for row in self.store.analytics(100,first,last-1)],[2])
        self.assertEqual(self.store.recruiter_stats(100,first,last)[0]["accepted"],1)
        self.assertEqual(self.store.recruiter_stats(100,first-86400,first),[])

    def test_recruiter_claim_recovery_keeps_single_decision(self):
        answers = {question["id"]: "42" if question["type"] == "number" else "Candidate" for question in QUESTIONS}
        self.store.recruitment_draft(100, 4, QUESTIONS, answers)
        app = self.store.recruitment_submit(100,4,b"fixture","image.png")
        self.store.recruitment_action(100,app,2,"claim")
        with self.assertRaises(ValueError):
            self.store.recruitment_action(100,app,3,"claim")
        self.store.recruitment_action(100,app,1,"claim",recover=True)
        self.store.recruitment_action(100,app,1,"accepted")
        with self.assertRaises(ValueError):
            self.store.recruitment_action(100,app,2,"accepted")
        self.assertEqual(self.store.recruitment_row(100,app)["actor"],1)
