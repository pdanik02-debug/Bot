"""Measure offscreen navigation with an isolated populated database."""
import gc
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QWidget

from majestic.store import Store
from majestic.rc12_navigation import SECTIONS
from majestic.ui import GarpiWindow, PAGES


def resident_mib():
    status = Path("/proc/self/status")
    if status.exists():
        return round(next(int(line.split()[1]) for line in status.read_text().splitlines()
                          if line.startswith("VmRSS:"))/1024, 1)
    return None


def run(root):
    app = QApplication([])
    store = Store(root/"ui.sqlite")
    members = [(i, f"Игрок {i}") for i in range(100, 200)]
    store.update_directory(100, [(member, name, "Коллер", "", member % 10 == 0) for member, name in members])
    for i in range(50):
        number = store.create(guild=100, channel=110, organizer=100, role=0, title=f"Тест {i+1}",
                              description="", starts=int(time.time())+3600, place="", kind="Сбор",
                              mandatory=False, emergency=False, members=members)
        if i % 2 == 0:
            store.signup(number, 100, members[0][1], [])
            store.transition(number, "completed")
    window = GarpiWindow(store, root, smoke=True)
    window.timer.stop()
    window.receive_inventory([dict(id=100,name="Тестовый сервер",owner_access=True,available=True,channels=[],voice=[],roles=[])])
    window.resize(1280, 820)
    window.show()
    samples, timings = [], []
    routes = [(s,t,p) for s,tabs in SECTIONS.items() for t,p in tabs.items()]
    for turn in range(12):
        for section, tab, page in routes:
            before = time.perf_counter()
            window.open_rc12_route(section, tab)
            app.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            assert window.stack.currentIndex() == PAGES.index(page), (section,tab)
            timings.append((time.perf_counter()-before)*1000)
        gc.collect()
        if turn in (2, 5, 11):
            samples.append({"round": turn+1, "rss_mib": resident_mib(),
                            "widgets": len(window.findChildren(QWidget))})
    window.hide()
    assert samples[0]["widgets"] == samples[-1]["widgets"]
    return {"routes": len(routes), "navigation_actions": len(timings), "median_ms": round(statistics.median(timings), 2),
            "max_ms": round(max(timings), 2), "samples": samples}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="cramer-qt-audit-") as folder:
        os.environ["XDG_CONFIG_HOME"] = folder
        print(json.dumps(run(Path(folder)), indent=2))
