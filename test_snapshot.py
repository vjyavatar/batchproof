import sqlite3
import unittest
from contextlib import closing
from batchproof import verify, sqlite_reader, sqlite_snapshot


class FinalSnapshot(unittest.TestCase):
    goals = [dict(run="r", id=i, state="sent") for i in "ab"]

    def test_late_duplicate(self):
        with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
            db.execute("create table outcomes(run text, id text, state text)")
            db.execute("insert into outcomes values('r','a','sent')")
            reader = sqlite_reader(db)
            def read(run, key):
                rows = reader(run, key)
                if key == "b" and not rows:
                    db.executemany("insert into outcomes values('r',?,'sent')", [('a',),('b',)])
                return rows
            report = verify(self.goals, read, delay=0, final_snapshot=sqlite_snapshot(db, reader))
            self.assertEqual(report["review"], {"a":"duplicate"})
            self.assertFalse(db.in_transaction)

    def test_snapshot_failure_never_passes(self):
        for fn in [lambda *_: {}, lambda *_: 1/0, lambda *_: None]:
            result = verify(self.goals, lambda _, k: [dict(run="r",id=k,state="sent")],
                            final_snapshot=fn)
            self.assertEqual(result["verified"], 0)
            self.assertEqual(result["status"], "REVIEW")

    def test_conflict_cannot_be_overridden(self):
        calls=[]
        r=verify(self.goals, lambda _,k: [dict(run="r",id=k,state="failed")],
                 final_snapshot=lambda *_: calls.append(True))
        self.assertFalse(calls)
        self.assertEqual(r["review"],dict.fromkeys("ab","conflict"))
