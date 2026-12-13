import threading
import unittest
from unittest.mock import Mock, patch

from majestic.latency import diagnose, summary
from majestic.remote_desktop import RemoteStore


class Tests(unittest.TestCase):
    def test_independent_metrics_and_safe_export(self):
        peer = Mock()
        peer.probe.return_value = ({"gateway_ms": 38, "token": "secret"},
                                   {"total": 101, "server": 2, "dns": 1, "tcp": 3, "tls": 8, "ttfb": 99})
        with patch("majestic.latency.network_sample",return_value={"network_tcp":15,"icmp_attempt":True}):
            report=diagnose(peer,"host",443,count=15)
        self.assertEqual(peer.probe.call_count,15)
        self.assertEqual(report["icmp_loss_pct"],100)
        self.assertIsNone(report["measurements"]["icmp"])
        self.assertEqual(report["measurements"]["network_tcp"]["p95"],15)
        self.assertEqual(report["measurements"]["total"]["median"],101)
        self.assertEqual(report["measurements"]["gateway"]["max"],38)
        self.assertNotIn("secret",str(report))
        self.assertEqual(summary(list(range(1,21)))["p95"],19)

    def test_render_queues_once_without_waiting_and_stale_result_is_ignored(self):
        started=threading.Event()
        release=threading.Event()
        def call(*args):
            started.set()
            release.wait(3)
            return ["network"]
        connection=Mock()
        connection.call.side_effect=call
        fallback=Mock()
        fallback.directory.return_value=[]
        store=RemoteStore(connection,fallback)
        try:
            store.online=store.rendering=True
            self.assertEqual(store.directory(1),[])
            self.assertTrue(started.wait(1))
            self.assertEqual(store.directory(1),[])
            self.assertEqual(connection.call.call_count,1)
            store.invalidate()
            release.set()
            self.assertFalse(store.drain())
            self.assertFalse(store.cache)
        finally:
            release.set()
            store.executor.shutdown()
