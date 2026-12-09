"""Run the isolated SQLite load scenario with no credentials or network."""
import json
import sys
import tempfile
import threading
import time
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from majestic.store import Store


def run(path):
    tracemalloc.start()
    started = time.perf_counter()
    store = Store(path)
    now = int(time.time())
    players = list(range(100, 250))
    events = []
    for guild in (11, 22):
        store.update_settings(guild, zone="Europe/Moscow" if guild == 11 else "UTC")
        store.save_rank_priorities(guild, True, [77] if guild == 11 else [88])
        store.update_directory(guild, [(member, str(member), "Коллер", "", True) for member in players])
        for _ in range(25):
            event = store.create(guild=guild, channel=guild+1, organizer=100, role=0, title="Сбор",
                                 description="", starts=now+600, place="", kind="Тест",
                                 mandatory=False, emergency=False, members=[(member, str(member)) for member in players])
            store.set_registration(event, 100, capacity=15)
            events.append((guild, event))

    latencies = []
    def wave(pool, items, action):
        barrier = threading.Barrier(30, timeout=30)
        def invoke(item):
            barrier.wait()
            before = time.perf_counter()
            action(*item)
            return (time.perf_counter()-before) * 1000
        latencies.extend(pool.map(invoke, items))

    with ThreadPoolExecutor(max_workers=30) as pool:
        for index, (guild, event) in enumerate(events):
            batch = [players[(index*11+offset)%len(players)] for offset in range(30)]
            ranked = 77 if guild == 11 else 88
            wave(pool, [(event, member, str(member), [ranked] if member % 2 else []) for member in batch],
                 store.signup)
            rows = store.lineup(event)
            initial = {row["member"] for row in rows if not row["reserved"]}
            def mark(number, member):
                if member in initial:
                    store.checkin(number, member, now=now+600)
                else:
                    store.ready(number, member)
            wave(pool, [(event, member) for member in batch], mark)
            rows = store.lineup(event)
            assert len(rows) == len({row["member"] for row in rows}) == 30
            assert initial == {row["member"] for row in rows if not row["reserved"]}
            assert sum(row["present"] for row in rows) == 15
            assert sum(row["ready"] for row in rows) == 15
            assert store.transition(event, "completed")

    reopened = Store(path)
    assert sum(row["present"] for row in reopened.report(11)) == 375
    assert sum(row["present"] for row in reopened.report(22)) == 375
    assert reopened.settings(11)["zone"] == "Europe/Moscow" and reopened.settings(22)["zone"] == "UTC"
    with reopened.db() as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    queries = {}
    for method in ("directory", "report", "analytics"):
        before = time.perf_counter()
        for _ in range(5):
            getattr(reopened, method)(11)
        queries[method] = round((time.perf_counter()-before)*200, 2)
    _, heap_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {"players": len(players), "events": 50, "guilds": 2, "parallel_actions": 30,
            "operations": len(latencies), "elapsed_s": round(time.perf_counter()-started, 2),
            "median_ms": round(median(latencies), 2), "p95_ms": round(sorted(latencies)[int(len(latencies)*0.95)-1], 2),
            "max_ms": round(max(latencies), 2), "python_heap_peak_mib": round(heap_peak/2**20, 2), "mean_query_ms": queries}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="cramer-load-") as folder:
        print(json.dumps(run(Path(folder)/"test.sqlite"), indent=2))
