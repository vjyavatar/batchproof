import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from batchproof_tools import bind


class ToolTests(unittest.TestCase):
    def test_bound_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"goals"
            db = Path(tmp)/"test.db"
            path.write_text('[{"run":"secret","id":"private","state":"sent"}]')
            run = bind(path, db)
            path.write_text("[]")
            self.assertEqual(json.loads(run())["status"], "REVIEW")
            self.assertFalse(db.exists())
            with self.assertRaises(TypeError):
                run("other")
            with sqlite3.connect(db) as conn:
                conn.execute("CREATE TABLE outcomes(run TEXT,id TEXT,state TEXT)")
                self.assertEqual(json.loads(run())["issues"], {"missing": 1})
                conn.execute("INSERT INTO outcomes VALUES ('secret','private','sent')")
            self.assertEqual(json.loads(run()), dict(status="VERIFIED", total=1,
                                                      verified=1, issues={}))
