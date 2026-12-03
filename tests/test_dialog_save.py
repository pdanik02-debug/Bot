import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from majestic.store import Store


class DialogSaveTests(unittest.TestCase):
    def test_choice_repopulation_and_verified_save_do_not_leave_draft(self):
        os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
        from PySide6.QtWidgets import QApplication
        from majestic.ui import GarpiWindow
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            store = Store(path/"test.sqlite")
            store.update_settings(1, channels={"public":"10","control":"11"})
            window = GarpiWindow(store,path,smoke=True)
            window.timer.stop()
            inventory = [{"id":1,"name":"А","channels":[(i,str(i),False,[]) for i in (10,11,12)],
                          "roles":[],"voice":[]}]
            window.receive_inventory(inventory)
            window.worker = SimpleNamespace()
            window.status = "Подключён"
            self.assertTrue(window.ready_to_publish(1,"public"))
            window.channels["public"].setCurrentIndex(window.channels["public"].findData(12))
            window.receive_inventory(inventory)
            self.assertEqual(window.channels["public"].currentData(),12)
            continued = []
            def network(make, done, error, **kwargs):
                class Worker:
                    async def save_routes(self, guild, channels, roles):
                        store.update_settings(guild, channels=channels)
                        return {"channels": channels, "counts":None,"warnings":["Тайм-аут состава"]}
                import asyncio
                done(asyncio.run(make(Worker())))
            with patch.object(window,"network",new=network):
                window.save_channels(continuation=lambda: continued.append(True))
            self.assertTrue(window.ready_to_publish(1,"public"))
            window.job_finished()
            self.assertEqual(continued,[True])
            self.assertEqual(Store(store.path).settings(1)["channels"]["public"],12)
            window.worker = None
            window.hide()

    def test_long_form_has_fixed_footer_and_remembers_size(self):
        os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLineEdit, QScrollArea
        from majestic.ui import GarpiWindow
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            window = GarpiWindow(Store(path/"test.sqlite"),path,smoke=True)
            window.timer.stop()
            dialog, form = window.form_dialog("Создание сбора",key="event-editor",size=(1000,850))
            for _ in range(40):
                form.addRow("Назначение поля",QLineEdit())
            window.buttons(dialog,form)
            dialog.show()
            app.processEvents()
            area = dialog.findChild(QScrollArea,"dialog-scroll")
            bar = dialog.findChild(QDialogButtonBox)
            self.assertIs(bar.parentWidget(),dialog)
            self.assertTrue(bar.isVisible())
            self.assertEqual(area.horizontalScrollBarPolicy(),Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.assertGreater(area.verticalScrollBar().maximum(),0)
            self.assertLessEqual(dialog.height(),window.screen().availableGeometry().height())
            dialog.resize(610,430)
            dialog.reject()
            second, _ = window.form_dialog("Редактирование сбора",key="event-editor",size=(1000,850))
            second.show()
            app.processEvents()
            self.assertEqual(second.width(),610)
            second.reject()
            window.hide()
