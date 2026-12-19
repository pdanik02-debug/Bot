"""RC8 window and publishing regressions use isolated data."""
import os
import json
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from pathlib import Path
import time
import unittest
from unittest.mock import AsyncMock, patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QFormLayout, QLabel, QTabWidget

from majestic.desktop_actions import DesktopActions
from majestic.family_features import QUESTIONS
from majestic.store import Store
from majestic.ui import GarpiWindow
from majestic.render import defaults, publication_buttons
from scripts.manager_helper import database_generation, release_generation


class RC8WindowsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        directory=Path(folder.name)
        self.store=Store(directory/"isolated.sqlite3")
        self.store.update_settings(11,zone="UTC")
        self.window=GarpiWindow(self.store,directory,smoke=True)
        self.window.timer.stop()
        self.window.receive_inventory([{"id":11,"name":"Тест","available":True,"channels":[],"voice":[],"roles":[]}])
        self.addCleanup(self.window.deleteLater)

    def test_statistics_controls_and_navigation_remain_functional(self):
        win=self.window
        win.go("Каналы и права")
        self.assertFalse(win.main_sidebar.isHidden())
        win.go("Статистика")
        self.assertNotIsInstance(win.stats_event_type,QTabWidget)
        win.period.setCurrentIndex(win.period.findData(7))
        self.assertEqual(win.first_date.date().daysTo(win.last_date.date()),6)

    def test_calendar_keeps_selected_day_and_filters_event_type(self):
        win=self.window
        now=int(time.time())+60
        for title,kind in (("Тест Капт","capt"),("Тест Банк","regular")):
            self.store.create(guild=11,channel=22,organizer=1,role=0,title=title,description="",starts=now,
                place="",kind=title,mandatory=False,emergency=False,members=[],event_type=kind)
        win.go("Календарь")
        win.choose_day(win.local_date(now).date())
        win.calendar_type.setCurrentIndex(win.calendar_type.findData("capt"))
        self.assertEqual(win.calendar_grid.count(),7+42)
        self.assertEqual(win.calendar_details.itemAt(0).widget().accessibleName(),"Тест Капт")
        self.assertEqual(win.calendar_details.count(),2)

    def test_preview_uses_same_buttons_as_publication(self):
        def keys(kind,event_type):
            return [key for key,*_ in publication_buttons(kind,defaults(kind),
                modern=event_type,capture=event_type=="capt")]
        self.assertEqual(keys("public","capt"),["join","leave","status","roster","manage"])
        self.assertNotIn("join",keys("closed","regular"))
        self.assertNotIn("ready",keys("public","regular"))

    def test_new_capt_rates_can_be_reset_to_guild_defaults(self):
        dialog=QDialog()
        fields=self.window.event_fields(QFormLayout(dialog),{"event_type":"capt"})
        fields["title"].setText("Капт")
        fields["capt_custom_rates"].setChecked(True)
        fields["capt_kill_rate"].setValue(0)
        fields["capt_damage_rate"].setValue(32)
        self.assertEqual(self.window.collect_fields(fields)["capt_rates"],(0,32))
        fields["capt_custom_rates"].setChecked(False)
        self.assertNotIn("capt_rates",self.window.collect_fields(fields))
        self.assertEqual(fields["capt_damage_rate"].value(),self.store.settings(11)["capt_damage_rate"])

    def test_event_editor_accepts_discord_channel_inventory_metadata(self):
        self.window.inventory[11]["channels"]=[(22,"сборы",True,[]),(23,"закрыт",False,["view_channel"])]
        dialog=QDialog()
        fields=self.window.event_fields(QFormLayout(dialog),{"guild":11,"channel":22})
        self.assertEqual(fields["channel"].currentData(),22)
        self.assertEqual(fields["channel"].findData(23),-1)

    def test_discord_preview_displays_configured_mentions_and_clears_them(self):
        self.store.update_settings(11,notification_roles=[44,45])
        self.window.inventory[11]["roles"]=[(44,"Семья"),(45,"Коллеры")]
        fields={"event_type":"regular","title":"Сбор","description":"","starts":int(time.time())+60,
                "place":"","roles":[],"role":44,"voice":0,"capacity":20}
        views=[]
        def capture():
            dialog=self.app.activeModalWidget()
            if dialog is None:
                return
            views.append([item.text() for item in dialog.findChildren(QLabel)])
            dialog.reject()
        for role in (44,0):
            QTimer.singleShot(10,capture)
            self.window.event_preview(11,fields|{"role":role},None)
        self.assertIn("@Семья @Коллеры",views[0])
        self.assertFalse(any(item.startswith("@") for item in views[1]))

    def test_cancelling_draft_is_versioned_and_scoped(self):
        _,_,stale=self.store.recruitment_draft(11,20,QUESTIONS,versioned=True)
        _,_,current=self.store.recruitment_draft(11,20,answers={"nick":"Исправлено"},expected=stale,versioned=True)
        self.store.recruitment_draft(12,20,QUESTIONS)
        self.store.recruitment_draft(11,21,QUESTIONS)
        with self.assertRaises(ValueError):
            self.store.cancel_recruitment_draft(11,20,stale)
        self.store.cancel_recruitment_draft(11,20,current)
        self.assertIsNone(self.store.recruitment_draft(11,20))
        self.assertIsNotNone(self.store.recruitment_draft(12,20))
        self.assertIsNotNone(self.store.recruitment_draft(11,21))

    def test_static_id_update_preserves_photo_and_rejects_conflicts_after_restart(self):
        def submit(member,identifier):
            answers={q["id"]:"12" if q["type"]=="number" else "Кандидат" for q in QUESTIONS}
            answers["static"]=identifier
            self.store.recruitment_draft(11,member,QUESTIONS,answers)
            return self.store.recruitment_submit(11,member)
        number=submit(20,"101")
        with self.store.db() as db:
            db.execute("UPDATE recruitment SET photo=?,filename=? WHERE id=?",(b"photo-bytes","photo.png",number))
        submit(21,"202")
        with self.assertRaises(ValueError):
            self.store.edit_recruitment_static(11,number,1,"0202","101")
        with self.assertRaises(ValueError):
            self.store.edit_recruitment_static(12,number,1,"303","101")
        self.store.edit_recruitment_static(11,number,1,"0303","101")
        with self.assertRaises(ValueError):
            self.store.edit_recruitment_static(11,number,1,"404","101")
        row=Store(self.store.path).recruitment_row(11,number)
        self.assertEqual((row["static"],json.loads(row["answers"])["static"]),("303","303"))
        self.assertEqual(row["photo"],b"photo-bytes")

    def test_manager_distinguishes_rc7_database_from_rc6(self):
        self.assertEqual(database_generation(self.store.path),8)
        self.assertEqual(release_generation("v4.1.0-rc.9"),8)
        self.assertEqual(release_generation("v4.1.0-rc.6"),6)
        self.assertEqual(release_generation("v4.1.0-rc.8"),7)


class RC8PublicationTests(unittest.IsolatedAsyncioTestCase):
    async def test_post_failure_keeps_single_saved_event_in_retry_queue(self):
        with TemporaryDirectory() as directory:
            store=Store(Path(directory)/"isolated.sqlite3")
            async def call(method,*args,**kwargs):
                return getattr(store,method)(*args,**kwargs)
            adapter=DesktopActions()
            adapter.bot=SimpleNamespace(call=call)
            adapter.resolve_guild=lambda _:SimpleNamespace(id=11,chunked=True,members=[])
            adapter.operator=AsyncMock(return_value=(SimpleNamespace(id=1),3))
            fields={"voice":0,"channel":22,"title":"Капт","description":"","starts":int(time.time())+300,
                    "place":"","capacity":20,"roles":[],"role":0,"event_type":"capt","capt_rates":[25,4],
                    "request":"0123456789abcdef0123456789abcdef"}
            with patch("majestic.desktop_actions.configured_text_channel",return_value=SimpleNamespace(id=22)), \
                 patch("majestic.desktop_actions.publish",side_effect=OSError("timeout")):
                result=await adapter.desktop_event(11,fields)
                self.assertEqual(await adapter.desktop_event(11,fields),result)
            self.assertEqual(result,{"number":1,"pending":True})
            self.assertEqual([row["id"] for row in store.event_cards(11)],[1])
            self.assertEqual([row["key"] for row in store.discord_delivery(11)],["event:1"])
            self.assertEqual(store.capt_detail(11,1)["rate"],25)
