import json
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from batchproof_agents import BatchProofAgentOrchestrator, list_agents, list_traces
from batchproof_ai_gateway import AIGateway, GatewayAuthError, GatewayRateLimitError, GatewayRouteError
from batchproof_eval import run_evaluations
from batchproof_harness import main as harness_main


class BatchProofAgentConceptTests(unittest.TestCase):
    def test_seven_literal_agents_execute_and_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "outcomes.sqlite3"
            trace_dir = Path(tmp) / "traces"
            goals = [{"run": "r1", "id": f"o{i}", "state": "sent"} for i in range(1, 6)]
            with closing(sqlite3.connect(db_path)) as db:
                db.execute("CREATE TABLE outcomes(run TEXT, id TEXT, state TEXT)")
                db.executemany("INSERT INTO outcomes VALUES (?,?,?)", [
                    ("r1", "o1", "sent"), ("r1", "o2", "sent"), ("r1", "o3", "sent"),
                    ("r1", "o4", "sent"), ("r1", "o4", "sent"), ("r1", "o5", "pending"),
                ])
                db.commit()
            orch = BatchProofAgentOrchestrator(max_cycles=2)
            trace = orch.run(
                goals=goals,
                db_path=db_path,
                request_id="req-test-1",
                expected_issues={"o4": "duplicate", "o5": "pending"},
                trace_dir=trace_dir,
            )
            expected_ids = {a["id"] for a in list_agents()}
            self.assertEqual(len(expected_ids), 7)
            self.assertEqual(set(trace["agents_executed"]), expected_ids)
            self.assertEqual(trace["cycles_completed"], 2)  # pending triggers cycle 2 refinement
            self.assertTrue(trace["guardrails"]["all_passed"])
            self.assertGreaterEqual(len(trace["handoffs"]), 12)
            self.assertEqual(trace["final_verdict"]["review"], {"o4": "duplicate", "o5": "pending"})
            self.assertGreater(trace["inference_economics"]["cache_hits"], 0)  # cycle 2 hits cache
            self.assertEqual(len(list_traces(trace_dir)), 1)

    def test_reused_orchestrator_reports_current_verified_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "outcomes.sqlite3"
            with closing(sqlite3.connect(db_path)) as db:
                db.execute("CREATE TABLE outcomes(run TEXT, id TEXT, state TEXT)")
                db.executemany("INSERT INTO outcomes VALUES (?,?,?)", [
                    ("r1", "a", "sent"), ("r2", "a", "sent"), ("r2", "b", "sent")])
                db.commit()
            orch = BatchProofAgentOrchestrator()
            for run, ids in (("r1", "a"), ("r2", "ab")):
                trace = orch.run(
                    goals=[{"run": run, "id": i, "state": "sent"} for i in ids],
                    db_path=db_path, request_id=run, trace_dir=Path(tmp) / "traces")
                summary = trace["steps"][-1]["output_summary"]
                self.assertEqual(summary["summary"], f"APPROVE_VERIFIED: verified={len(ids)}/{len(ids)}")

    def test_ai_gateway_auth_route_rate_limit_and_cache(self):
        gw = AIGateway(api_key="secret", max_calls_per_minute=2)
        with self.assertRaises(GatewayAuthError):
            gw.invoke(prompt="hi", token="wrong")
        with self.assertRaises(GatewayRouteError):
            gw.invoke(model="gpt-4o", prompt="hi", token="secret")
        r1 = gw.invoke(prompt="p1", token="secret", deterministic_fn=lambda p: p.upper())
        r2 = gw.invoke(prompt="p1", token="secret", deterministic_fn=lambda p: p.upper())
        self.assertEqual(r1["cache"], "miss")
        self.assertEqual(r2["cache"], "hit")
        gw.invoke(prompt="p2", token="secret", deterministic_fn=lambda p: p.upper())
        with self.assertRaises(GatewayRateLimitError):
            gw.invoke(prompt="p3", token="secret", deterministic_fn=lambda p: p.upper())
        econ = gw.economics()
        self.assertEqual(econ["cache_hits"], 1)
        self.assertEqual(econ["cache_misses"], 2)
        self.assertEqual(econ["estimated_cost_usd"], 0.0)

    def test_harness_rejects_incomplete_or_ignored_inputs(self):
        for args in (["--db", "missing.db"], ["--manifest", "goals.json"],
                     ["--db", "missing.db", "--eval"],
                     ["--demo", "--manifest", "goals.json", "--db", "missing.db"]):
            with self.subTest(args=args), tempfile.TemporaryDirectory() as tmp:
                out, err = StringIO(), StringIO()
                with redirect_stdout(out), redirect_stderr(err), self.assertRaises(SystemExit) as exc:
                    harness_main([*args, "--trace-dir", tmp])
                self.assertEqual(exc.exception.code, 2)
                self.assertIn("--manifest", err.getvalue())
                self.assertIn("--db", err.getvalue())
                self.assertEqual(out.getvalue(), "")
                self.assertEqual(list_traces(tmp), [])

    def test_evaluations_and_harness(self):
        ev = run_evaluations()
        self.assertEqual(ev["cases_run"], ev["cases_passed"])
        self.assertEqual(ev["fp"], 0)
        self.assertEqual(ev["recall"], 1.0)
        with tempfile.TemporaryDirectory() as tmp:
            rc = harness_main(["--demo", "--eval", "--trace-dir", tmp])
            self.assertEqual(rc, 1)
            self.assertEqual(len(list_traces(tmp)), 1)
