import asyncio
import os
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import AsyncMock, patch

from majestic.app import BotThread
from majestic.channels import ChannelProblem, configured_text_channel
from majestic.store import Store
from test_discord_inventory import Gateway, guild_payload


class WindowsControlsTests(unittest.TestCase):
    def test_wheel_scrolls_container_without_editing_controls(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtWidgets import (QApplication, QDateEdit, QDateTimeEdit, QDoubleSpinBox, QLabel,
                                      QScrollArea, QSlider, QSpinBox, QTimeEdit, QVBoxLayout, QWidget)
        from majestic.widgets import ChoiceBox, install_wheel_guard

        app = QApplication.instance() or QApplication([])
        install_wheel_guard(app)
        page = QScrollArea()
        page.setWidgetResizable(True)
        body = QWidget()
        box = QVBoxLayout(body)
        combo = ChoiceBox()
        combo.addItems([f"Канал {i}" for i in range(25)])
        controls = [(combo, combo.currentIndex)]
        for cls in (QSpinBox, QDoubleSpinBox, QDateEdit, QTimeEdit, QDateTimeEdit, QSlider):
            widget = cls()
            getter = widget.dateTime if isinstance(widget, QDateTimeEdit) else widget.value
            controls.append((widget, getter))
        controls[-1][0].setOrientation(Qt.Orientation.Horizontal)
        for widget, _ in controls:
            box.addWidget(widget)
        filler = QLabel()
        filler.setFixedHeight(1200)
        box.addWidget(filler)
        page.setWidget(body)
        page.resize(420,420)
        page.show()
        app.processEvents()

        def wheel(widget):
            point = widget.rect().center()
            event = QWheelEvent(point, widget.mapToGlobal(point), QPoint(), QPoint(0,-120),
                                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                Qt.ScrollPhase.NoScrollPhase, False)
            QApplication.sendEvent(widget,event)

        for widget, get in controls:
            widget.setFocus()
            page.verticalScrollBar().setValue(0)
            before = get()
            wheel(widget)
            self.assertEqual(get(), before)
            self.assertGreater(page.verticalScrollBar().value(),0)
        page.verticalScrollBar().setValue(0)
        combo.showPopup()
        app.processEvents()
        wheel(combo.view().viewport())
        self.assertEqual(combo.currentIndex(), 0)
        self.assertGreater(combo.view().verticalScrollBar().value(), 0)
        combo.hidePopup()
        page.hide()

    def test_save_roles_automatically_updates_counts_and_keeps_history(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/"data.sqlite"
            store = Store(path)
            worker = BotThread(store,None)
            payload = guild_payload(100,"Первый")
            # The second participant is a caller but does not have the configured family role.
            payload["members"][2]["roles"] = ["102"]
            payload["channels"].append({"id":"113","type":0,"name":"управление","position":2})
            worker.bot = Gateway(store,[payload])
            guild = worker.bot.guilds[0]
            routes = {"public":110,"control":113,"voice":0}
            roles = {"family":[101,103],"caller":[102],"lead":[103],"admin":[]}
            with (patch.object(worker,"resolve_guild",return_value=guild),
                  patch.object(worker,"operator",AsyncMock(return_value=(guild.me,3))),
                  patch.object(worker,"check_routes",AsyncMock(return_value=[]))):
                self.assertEqual(asyncio.run(worker.save_routes(100,routes,roles))["counts"],(1,2))
                saved = Store(path).settings(100)
                self.assertEqual(saved["channels"],routes)
                self.assertEqual(saved["family_roles"],[101,103])
                self.assertEqual(saved["access"]["caller"],[102])
                self.assertEqual({row["member"] for row in store.directory(100,callers=True)},{92,93})
                self.assertEqual([row["member"] for row in store.directory(100)],[92])
                with patch.object(worker,"sync_directory",AsyncMock(side_effect=TimeoutError)):
                    result = asyncio.run(worker.save_routes(100,routes,roles))
                    self.assertIsNone(result["counts"])
                    self.assertIn("вовремя", result["warnings"][0])
                self.assertEqual(len(store.directory(100,callers=True)),2)
                with self.assertRaisesRegex(ValueError,"недоступны"):
                    asyncio.run(worker.save_routes(100,routes,roles | {"lead":[999]}))
                self.assertEqual(store.settings(100)["access"]["lead"],[103])

    def test_old_channel_keys_and_specific_route_errors(self):
        with TemporaryDirectory() as folder:
            store = Store(Path(folder)/"data.sqlite")
            store.update_settings(100, public_channel_id="110", channels={"management_channel_id":112})
            selected = store.settings(100)["channels"]
            self.assertEqual((selected["public"],selected["control"]),(110,112))
            store.update_settings(300, channels={"public":"310","control":"312","voice":"0"})
            self.assertEqual(store.settings(300)["channels"], {"public":310,"control":312,"voice":0})
            store.update_settings(200, channels={"public":0}, public_channel_id=210)
            self.assertEqual(store.settings(200)["channels"]["public"],0)
            bot = Gateway(store,[guild_payload(100,"Семья")])
            guild = bot.guilds[0]
            self.assertEqual(asyncio.run(configured_text_channel(bot,guild,110,"public")).id,110)
            with self.assertRaisesRegex(ChannelProblem,"Не выбран канал управления сборами"):
                asyncio.run(configured_text_channel(bot,guild,0,"control"))
            with self.assertRaisesRegex(ChannelProblem,"текстовым"):
                asyncio.run(configured_text_channel(bot,guild,111,"public"))
