"""Check actual visible action regions in the event card, including nested scrolling."""
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QScrollArea, QTableWidget
from scripts.capture_41_rc12 import fixtures, GarpiWindow, Store, configure_fonts, STYLE


def check(folder):
    app = QApplication([])
    configure_fonts(app)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        store = Store(root/"test.sqlite")
        fixtures(store)
        window = GarpiWindow(store, root, smoke=True)
        window.timer.stop()
        window.resize(1420, 900)
        window.show()
        window.receive_inventory([{"id":11,"name":"TEST","owner_access":True,"available":True,
            "channels":[(61,"сборы",True,[])],"voice":[(64,"Переговорная")],
            "roles":[(30,"CRAMER")],"assignable_roles":[30],"member_joined":{}}])
        window.open_rc12_route("Управление данными","Статистика")
        event = store.event_cards(11)[0]["id"]
        results = []

        def inspect():
            dialog = app.activeModalWidget()
            if dialog is None:
                app.exit(1)
                return
            try:
                area = dialog.findChild(QScrollArea,"dialog-scroll")
                table = dialog.findChild(QTableWidget)
                buttons = [table.cellWidget(i,table.columnCount()-1) for i in range(table.rowCount())]
                visible = [b for b in buttons if not b.visibleRegion().isEmpty()]
                clipped = [b for b in visible if not b.visibleRegion().contains(b.rect().bottomRight())]
                saved = dialog.grab().save(str(folder/"event.png"))
                reached = 0
                for i, button in enumerate(buttons):
                    table.scrollToItem(table.item(i,1),table.ScrollHint.PositionAtCenter)
                    app.processEvents()
                    area.ensureWidgetVisible(button,0,0)
                    app.processEvents()
                    reached += button.visibleRegion().contains(button.rect().center())
                print(f"::notice::Dialog {dialog.width()}x{dialog.height()}, visible={len(visible)}, "
                      f"clipped={len(clipped)}, reachable={reached}/{len(buttons)}",flush=True)
                QTest.keyClick(dialog,Qt.Key.Key_Escape)
                results.append((dialog.height() < 600 or len(visible) >= 2) and saved and not clipped and reached==len(buttons)==8 and not dialog.isVisible())
            finally:
                if dialog.isVisible():
                    dialog.reject()

        QTimer.singleShot(180,inspect)
        window.event_dialog(event)
        window.hide()
        if results != [True]:
            raise RuntimeError("Event card failed visibility or navigation checks")


if __name__=="__main__":
    check(Path(sys.argv[1]))
