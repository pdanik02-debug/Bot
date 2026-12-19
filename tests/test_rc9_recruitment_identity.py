"""Regression checks on a separate copy of a seeded recruitment database."""
import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from majestic.bot import FamilyBot
from majestic.desktop_actions import DesktopActions
from majestic.family_features import QUESTIONS
from majestic.service_discord import application_status
from majestic.store import Store
from test_audit_scenarios import Interaction
from test_discord_inventory import Gateway, guild_payload


class RecruitmentIdentityTests(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        directory=Path(folder.name)
        source=Store(directory/"source.sqlite3")
        source.update_settings(100,family_roles=[101])
        self.accepted=self.submit(source,93,"101")
        source.recruitment_action(100,self.accepted,92,"claim")
        source.recruitment_action(100,self.accepted,92,"accepted",roles=[101])
        self.pending=self.submit(source,93,"202")
        self.other=self.submit(source,94,"303")
        source.update_directory(100,[(93,"Свой","","",0,1),(95,"Другой","","",0,1)],
            profiles=[(93,"Свой","0101","",{101:["Семья",""]},"",""),
                      (95,"Другой","0404","",{101:["Семья",""]},"","")])
        self.path=directory/"working-copy.sqlite3"
        source.backup(self.path)
        self.source=source
        self.store=Store(self.path)

    @staticmethod
    def submit(store,member,static):
        answers={q["id"]:"25" if q["type"]=="number" else "Кандидат" for q in QUESTIONS}
        store.recruitment_draft(100,member,QUESTIONS,answers|{"static":static})
        return store.recruitment_submit(100,member)

    def test_current_and_own_historical_static_are_available_for_edit(self):
        self.store.edit_recruitment_static(100,self.pending,93,"0202","202")
        self.store.edit_recruitment_static(100,self.pending,93,"0101","202")
        self.assertEqual(self.store.recruitment_row(100,self.pending)["static"],"101")

    def test_accepted_can_keep_its_static(self):
        self.store.edit_recruitment_static(100,self.accepted,93,"0101","101")
        self.assertEqual(self.store.recruitment_row(100,self.accepted)["status"],"accepted")

    def test_edit_keeps_application_and_recruitment_history_after_restart(self):
        original=self.store.recruitment_row(100,self.accepted)
        directory=self.store.directory(100)
        self.store.edit_recruitment_identity(100,self.accepted,93,"Новое имя","0111","101",
                                             expected_nick="Кандидат",self_edit=True)
        updated=Store(self.path).recruitment_row(100,self.accepted)
        self.assertEqual((updated["nick"],updated["static"]),("Новое имя","111"))
        self.assertEqual(json.loads(updated["answers"]),json.loads(original["answers"])|{"nick":"Новое имя","static":"111"})
        changes={"nick","static","answers"}
        self.assertEqual({k:v for k,v in updated.items() if k not in changes},
                         {k:v for k,v in original.items() if k not in changes})
        self.assertEqual(updated["decision_roles"],[101])
        self.assertEqual(self.store.directory(100),directory)
        self.assertEqual([r["id"] for r in self.store.recruitment_rows(100)],[self.other,self.pending,self.accepted])
        self.assertEqual(self.source.recruitment_row(100,self.accepted),original)

    def test_foreign_ids_and_stale_edits_leave_record_unchanged(self):
        original=self.store.recruitment_row(100,self.pending)
        for identifier in ("0303","404"):
            with self.assertRaisesRegex(ValueError,"другого участника|другим участником"):
                self.store.edit_recruitment_identity(100,self.pending,93,"Новое имя",identifier,"202",
                                                     expected_nick="Кандидат",self_edit=True)
        with self.assertRaisesRegex(ValueError,"недоступна"):
            self.store.edit_recruitment_identity(100,self.pending,94,"Чужой","555","202",self_edit=True)
        with self.assertRaisesRegex(ValueError,"изменилась"):
            self.store.edit_recruitment_identity(100,self.pending,93,"Устаревшее имя","202","202",expected_nick="Старый")
        self.assertEqual(self.store.recruitment_row(100,self.pending),original)

    def test_concurrent_edits_can_assign_an_id_to_only_one_candidate(self):
        def edit(number,previous):
            try:
                self.store.edit_recruitment_identity(100,number,92,"Кандидат","555",previous)
            except ValueError as error:
                self.assertIn("другого участника",str(error))
                return False
            return True
        with ThreadPoolExecutor(max_workers=2) as executor:
            results=list(executor.map(edit,(self.pending,self.other),("202","303")))
        self.assertEqual(results.count(True),1)
        self.assertEqual(len(self.store.recruitment_rows(100)),3)

    def test_discord_candidate_can_edit_pending_and_accepted_from_my_application(self):
        self.store.recruitment_action(100,self.other,92,"claim")
        self.store.recruitment_action(100,self.other,92,"accepted",roles=[101])
        guild=Gateway(self.store,[guild_payload(100,"Тест")]).guilds[0]

        async def run():
            async with FamilyBot(self.store) as bot:
                for member,number,static,status in ((93,self.pending,"202","pending"),(94,self.other,"303","accepted")):
                    candidate=SimpleNamespace(id=member)
                    opened=Interaction(guild,candidate)
                    await application_status(bot,opened)
                    edit=next(button for button in opened.response_view().children if button.label=="Изменить анкету")
                    selected=Interaction(guild,candidate)
                    await edit.callback(selected)
                    modal=selected.response.send_modal.call_args.args[0]
                    self.assertEqual((modal.nickname.default,modal.static.default),("Кандидат",static))
                    modal.nickname._value="Исправленный"
                    modal.static._value="0"+static
                    with self.assertRaisesRegex(ValueError,"собственную"):
                        await modal.on_submit(Interaction(guild,SimpleNamespace(id=99)))
                    await modal.on_submit(Interaction(guild,candidate))
                    saved=self.store.recruitment_row(100,number)
                    self.assertEqual((saved["nick"],saved["static"],saved["status"]),("Исправленный",static,status))
        asyncio.run(run())

    def test_windows_owner_edits_both_statuses_in_existing_form(self):
        from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QPushButton
        from majestic.ui import GarpiWindow

        app=QApplication.instance() or QApplication([])
        gateway=Gateway(self.store,[guild_payload(100,"Тест")])
        guild=gateway.guilds[0]
        worker=DesktopActions()
        worker.bot=gateway
        worker.resolve_guild=lambda _:guild
        worker.operator=AsyncMock(return_value=(guild.get_member(92),3))
        win=GarpiWindow(self.store,self.path.parent,smoke=True)
        win.timer.stop()
        try:
            win.receive_inventory([{"id":100,"name":"Тест","available":True,"roles":[],"channels":[],"voice":[]}])
            win.status="Подключён"
            original=win.form_dialog
            def intercept(title,*args,**kwargs):
                dialog,form=original(title,*args,**kwargs)
                def execute():
                    if title=="Изменить анкету":
                        nickname,static=dialog.findChildren(QLineEdit)
                        nickname.setText("Владелец сохранил")
                        static.setText("0"+static.text())
                        return QDialog.DialogCode.Accepted
                    next(button for button in dialog.findChildren(QPushButton)
                         if button.text()=="Изменить анкету").click()
                    return dialog.result()
                dialog.exec=execute
                return dialog,form
            def network(make,done,*args,**kwargs):
                done(asyncio.run(make(worker)))
            with patch.object(win,"form_dialog",side_effect=intercept), patch.object(win,"network",side_effect=network):
                for number,status in ((self.pending,"pending"),(self.accepted,"accepted")):
                    win.recruit_application(100,number)
                    saved=self.store.recruitment_row(100,number)
                    self.assertEqual((saved["nick"],saved["status"]),("Владелец сохранил",status))
            self.assertEqual(worker.operator.await_count,2)
        finally:
            win.close()
            app.processEvents()
