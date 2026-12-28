import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from batchproof import demo, loads, verify, local_planner

A = dict(id="a", run="r", state="sent", count=1)
B = dict(A, id="b")


class BatchTests(unittest.TestCase):
    def test_demo(self):
        r = demo()
        self.assertEqual(r["verified"], 96)
        self.assertEqual(r["review"], {"97": "duplicate", "98": "conflict",
                                       "99": "pending", "100": "missing"})

    def test_input(self):
        for data in ([], [A, A], [None], [dict(A, state="pending")],
                     [dict(A, id=" ")], [A, dict(B, run="old")], [dict(A, count=1.2)]):
            with self.assertRaises(ValueError):
                verify(data, self.fail)
        with self.assertRaises(ValueError):
            loads('{"run":"x","run":"y"}')

    def test_bad_reads(self):
        for rows, issue in [(None, "invalid"), ([{}], "invalid"), ([A, A], "duplicate"),
                            ([B], "wrong_scope"), ([dict(A, run="old")], "wrong_scope"),
                            ([dict(A, count=True)], "conflict"), ([dict(A, count=2)], "conflict"),
                            ([dict(A, state="pending", count=2)], "pending")]:
            result = verify([A], lambda *_: rows, delay=0)
            if issue == "pending":
                self.assertEqual(result["status"], "REVIEW")
                self.assertEqual(result["history"]["a"][-1], "pending")
                self.assertGreater(len(result["history"]["a"]), 1)
            else:
                self.assertEqual(result["history"]["a"], [issue])

    def test_only_unresolved(self):
        read = MagicMock(side_effect=[[A], TimeoutError("private"), [], [B]])
        r = verify([A, B], read, delay=0)
        self.assertEqual(r["status"], "VERIFIED")
        self.assertEqual(r["history"]["b"], ["unavailable", "missing", "verified"])
        self.assertEqual(read.call_count, 4)
        self.assertNotIn("private", str(r))

    def test_cannot_skip(self):
        for order in ([], ["a", "a"], ["b"], ["a", "c"], None):
            r = verify([A, B], lambda *_: [], planner=lambda _: order, delay=0)
            self.assertEqual(r["planner_fallbacks"], 2)
            self.assertEqual(r["verified"], 0)
            self.assertEqual(len(r["history"]["b"]), 3)

    @patch("urllib.request.build_opener")
    def test_model_protocol(self, build):
        opener = build.return_value
        opener.open.return_value.__enter__.return_value.read.return_value = json.dumps(
            {"response": '{"order":[1,0]}'})
        read = MagicMock(side_effect=[[], [], [B], [A]])
        r = verify([A, B], read, planner=local_planner("test"), delay=0)
        self.assertEqual(r["status"], "VERIFIED")
        self.assertEqual(read.call_args_list[2].args, ("r", "b"))

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest, db = Path(tmp)/"goals.json", Path(tmp)/"data.db"
            cmd = [sys.executable, "-m", "batchproof", str(manifest), "--db", str(db)]
            def run():
                return subprocess.run(cmd, capture_output=True).returncode
            manifest.write_text(json.dumps([A]))
            self.assertEqual(run(), 2)
            self.assertFalse(db.exists())
            conn = sqlite3.connect(db)
            conn.execute("create table outcomes(id text,run text,state text,count integer)")
            self.assertEqual(run(), 1)
            conn.execute("insert into outcomes values ('a','r','sent',1)")
            conn.commit()
            self.assertEqual(run(), 0)
            conn.close()
