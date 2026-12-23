import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from batchproof_obg import check

try:
    from obg.engine import Engine
except ModuleNotFoundError as exc:
    if exc.name != "obg":
        raise
    Engine = None

EVENTS = json.loads((Path(__file__).parent / "examples/events.json").read_text())


class TestAdapter(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name)/"merchant.db"

    def test_missing_db(self):
        with self.assertRaises(sqlite3.Error):
            check(EVENTS, self.db)
        self.assertFalse(self.db.exists())

    def test_invalid(self):
        for patch in ({"currency": "usd"}, {"amount": True}, {"kind": "order.fulfilled"},
                      {"source": "orders"}, {"occurred": -1}, {"extra": 1}):
            with self.assertRaises(ValueError):
                check([dict(EVENTS[0], **patch)], self.db)

    @unittest.skipUnless(Engine, "requires OpenBusinessGuard")
    def test_real_ingestion(self):
        engine = Engine(self.db)
        self.assertTrue(engine.ingest(EVENTS[0], now=200))
        self.assertFalse(engine.ingest(EVENTS[0], now=201))
        self.assertEqual(check(EVENTS, self.db, rounds=1)["review"],
                         {"e2": "missing", "e3": "missing"})
        for event in reversed(EVENTS[1:]):
            engine.ingest(event, now=202)
        before = self.db.read_bytes()
        for patch in ({"amount": 1}, {"currency": "EUR"}, {"occurred": 99},
                      {"object_id": "other"}, {"ref": "o2"}, {"kind": "payment.refunded"}):
            report = check([dict(EVENTS[0], **patch)], self.db)
            self.assertEqual(report["review"], {"e1": "conflict"})
        result = subprocess.run([sys.executable, "-m", "batchproof_obg",
                                 str(Path(__file__).parent/"examples/events.json"),
                                 "--db", str(self.db)], capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout)["verified"], 3)
        self.assertEqual(self.db.read_bytes(), before)
