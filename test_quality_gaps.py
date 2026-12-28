"""Regression tests for remaining quality-review gaps on the agent harness."""
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from batchproof_agents import BatchProofAgentOrchestrator, GuardrailsReviewerAgent
from batchproof_ai_gateway import AIGateway
from batchproof_harness import main as harness_main


def _write_db(path, rows, *, wal=False):
    with closing(sqlite3.connect(path)) as db:
        if wal:
            db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE outcomes(run TEXT, id TEXT, state TEXT)")
        db.executemany("INSERT INTO outcomes VALUES (?,?,?)", rows)
        db.commit()


def _manifest(path, goals):
    Path(path).write_text(json.dumps(goals), encoding="utf8")


class HarnessExitAndManifestTests(unittest.TestCase):
    def test_demo_review_exits_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = StringIO()
            with redirect_stdout(out):
                rc = harness_main(["--demo", "--trace-dir", tmp])
            self.assertEqual(rc, 1)
            self.assertEqual(json.loads(out.getvalue())["trace"]["final_verdict"]["status"], "REVIEW")

    def test_blocked_missing_database_exits_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / "goals.json"
            _manifest(manifest, [{"run": "r", "id": "a", "state": "sent"}])
            out, err = StringIO(), StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                rc = harness_main([
                    "--manifest", str(manifest),
                    "--db", str(Path(tmp) / "missing.db"),
                    "--trace-dir", tmp,
                ])
            self.assertEqual(rc, 1)
            payload = json.loads(out.getvalue())
            self.assertEqual(payload["trace"]["final_verdict"]["status"], "BLOCKED")
            self.assertNotIn("Traceback", err.getvalue())

    def test_verified_batch_exits_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / "goals.json"
            db = Path(tmp) / "ok.db"
            goals = [{"run": "r", "id": "a", "state": "sent"}]
            _manifest(manifest, goals)
            _write_db(db, [("r", "a", "sent")])
            rc = harness_main(["--manifest", str(manifest), "--db", str(db), "--trace-dir", tmp])
            self.assertEqual(rc, 0)

    def test_bad_manifests_fail_closed_without_traceback(self):
        cases = {
            "duplicate": [{"run": "r", "id": "a", "state": "sent"}, {"run": "r", "id": "a", "state": "sent"}],
            "pending": [{"run": "r", "id": "a", "state": "pending"}],
            "two_runs": [{"run": "r", "id": "a", "state": "sent"}, {"run": "s", "id": "b", "state": "sent"}],
            "not_json": None,
        }
        for name, goals in cases.items():
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                manifest = Path(tmp) / "goals.json"
                db = Path(tmp) / "ok.db"
                if goals is None:
                    manifest.write_text("not-json", encoding="utf8")
                else:
                    _manifest(manifest, goals)
                _write_db(db, [("r", "a", "sent")])
                proc = subprocess.run(
                    [sys.executable, "-m", "batchproof_harness",
                     "--manifest", str(manifest), "--db", str(db), "--trace-dir", tmp],
                    capture_output=True, text=True,
                )
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)
                self.assertNotIn("Traceback", proc.stdout)
                payload = json.loads(proc.stdout)
                self.assertIn("error", payload)


class GuardrailAndQaTests(unittest.TestCase):
    def test_guardrails_measure_read_only_pragmas(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "ok.db"
            _write_db(db, [("r", "a", "sent")])
            ctx = {"db_path": db, "goals": [{"run": "r", "id": "a", "state": "sent"}]}
            decision, checks, _ = GuardrailsReviewerAgent().execute(ctx, AIGateway())
            self.assertEqual(decision, "GUARDRAILS_APPROVED")
            self.assertTrue(checks["read_only_mode"])
            self.assertTrue(checks["query_only_pragma"])
            self.assertTrue(checks["trusted_schema_off"])
            self.assertTrue(checks["write_blocked"])
            self.assertNotEqual(checks.get("read_only_mode_required"), True)

    def test_qa_detects_wal_mode_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "wal.db"
            goals = [{"run": "r", "id": "a", "state": "sent"}]
            conn = sqlite3.connect(db)
            self.addCleanup(conn.close)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("CREATE TABLE outcomes(run TEXT, id TEXT, state TEXT)")
            conn.execute("INSERT INTO outcomes VALUES ('r','a','sent')")
            conn.commit()
            before_main = db.read_bytes()
            from batchproof_agents import database_fingerprint
            before = database_fingerprint(db)
            conn.execute("INSERT INTO outcomes VALUES ('r','b','sent')")
            conn.commit()
            after_main = db.read_bytes()
            after = database_fingerprint(db)
            self.assertEqual(before_main, after_main)
            self.assertNotEqual(before, after)
            orch = BatchProofAgentOrchestrator(max_cycles=1)
            trace = orch.run(goals=goals, db_path=db)
            qa = next(s for s in trace["steps"] if s["agent_id"] == "qa_engineer")
            self.assertTrue(qa["output_summary"]["read_only_intact"])

    def test_rubric_100_does_not_claim_batch_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "empty.db"
            sqlite3.connect(db).close()
            trace = BatchProofAgentOrchestrator(max_cycles=1).run(
                goals=[{"run": "r", "id": "a", "state": "sent"}],
                db_path=db,
            )
            self.assertEqual(trace["final_verdict"]["status"], "REVIEW")
            evaluation = trace["evaluation"]
            self.assertEqual(evaluation["rubric_kind"], "process_checklist")
            self.assertEqual(evaluation["batch_status"], "REVIEW")
            self.assertFalse(evaluation["release_ready"])
            self.assertIn("does not mean the batch passed", evaluation["rubric_note"])

    def test_business_analyst_treats_pending_as_zero_tolerance(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "ok.db"
            _write_db(db, [("r", "a", "pending")])
            trace = BatchProofAgentOrchestrator(max_cycles=1).run(
                goals=[{"run": "r", "id": "a", "state": "sent"}],
                db_path=db,
            )
            analyst = next(s for s in trace["steps"] if s["agent_id"] == "business_analyst")
            self.assertIn("pending", analyst["output_summary"]["zero_tolerance_issues"])
            self.assertEqual(trace["final_verdict"]["review"], {"a": "pending"})
