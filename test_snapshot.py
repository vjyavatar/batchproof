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


class VerificationMetrics(unittest.TestCase):
    def test_retry_counts_exclude_snapshot_and_do_not_leak(self):
        goals = [dict(run="private-run", id=k, state="sensitive-state")
                 for k in ("customer-1", "customer-2")]
        rows = {row["id"]: [row] for row in goals}
        calls = []

        def read(run, key):
            calls.append(key)
            if len(calls) == 2:
                raise TimeoutError("private upstream diagnostic")
            return rows[key]

        report = verify(goals, read, delay=0, final_snapshot=lambda *_: rows)
        self.assertEqual(calls, ["customer-1", "customer-2", "customer-2"])
        self.assertEqual(report["metrics"], {
            "poll_rounds": 2, "poll_reads": 3, "retry_reads": 1,
            "final_snapshot": "verified", "snapshot_checked": 2,
        })
        self.assertEqual(report["status"], "VERIFIED")
        self.assertNotIn("private upstream diagnostic", str(report))

    def test_snapshot_outcomes_and_short_circuit(self):
        goal = dict(run="s", id="x", state="sent")
        for name, observed, callback, checked in [
            ("disabled", [goal], None, 0),
            ("skipped", [], self.fail, 0),
            ("unavailable", [goal], lambda *_: {}, 0),
            ("unavailable", [goal], lambda *_: 1 / 0, 0),
            ("review", [goal], lambda *_: {"x": [goal, goal]}, 1),
        ]:
            with self.subTest(outcome=name):
                report = verify([goal], lambda *_: observed, rounds=2, delay=0,
                                final_snapshot=callback)
                metrics = report["metrics"]
                self.assertEqual(metrics["final_snapshot"], name)
                self.assertEqual(metrics["snapshot_checked"], checked)
                self.assertEqual(metrics["retry_reads"], int(name == "skipped"))
                self.assertEqual(metrics["poll_rounds"], 2 if name == "skipped" else 1)
                self.assertEqual(report["status"], "VERIFIED" if name == "disabled" else "REVIEW")
