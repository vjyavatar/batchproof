import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from batchproof_harness import main as harness_main
from batchproof_schedule import (
    DAILY_TOKEN_USAGE,
    default_schedule,
    disable_daily_schedule,
    enable_daily_schedule,
    load_schedule,
    run_scheduled,
)


ROOT = Path(__file__).resolve().parent
DASHBOARD = ROOT / "docs" / "applications" / "dashboard"
HAS_DASHBOARD = (DASHBOARD / "index.html").is_file()


def _fixture(tmp: Path):
    db_path = tmp / "outcomes.sqlite3"
    goals = [{"run": "daily", "id": f"o{i}", "state": "sent"} for i in range(1, 5)]
    with closing(sqlite3.connect(db_path)) as db:
        db.execute("CREATE TABLE outcomes(run TEXT, id TEXT, state TEXT)")
        db.executemany(
            "INSERT INTO outcomes VALUES (?,?,?)",
            [("daily", "o1", "sent"), ("daily", "o2", "sent"), ("daily", "o3", "sent"), ("daily", "o4", "pending")],
        )
        db.commit()
    manifest = tmp / "goals.json"
    manifest.write_text(json.dumps(goals), encoding="utf8")
    return manifest, db_path


class OptionalDailyScheduleTests(unittest.TestCase):
    def test_schedule_is_off_by_default_and_writes_nothing_on_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "schedule.json"
            status = load_schedule(path)
            self.assertFalse(status["enabled"])
            self.assertEqual(status["interval"], "daily")
            self.assertEqual(status["max_cycles"], 2)
            self.assertFalse(path.exists())
            self.assertEqual(default_schedule()["enabled"], False)

    def test_enable_and_disable_are_explicit_and_keep_cycle_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "schedule.json"
            enabled = enable_daily_schedule(path, max_cycles=9)
            self.assertTrue(enabled["enabled"])
            self.assertEqual(enabled["max_cycles"], 5)
            self.assertTrue(path.exists())
            disabled = disable_daily_schedule(path)
            self.assertFalse(disabled["enabled"])
            self.assertFalse(load_schedule(path)["enabled"])

    def test_scheduled_run_skips_when_disabled_and_does_not_touch_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            manifest, db_path = _fixture(tmp_path)
            before = db_path.read_bytes()
            result = run_scheduled(
                schedule_file=tmp_path / "schedule.json",
                manifest=manifest,
                db_path=db_path,
                trace_dir=tmp_path / "traces",
            )
            self.assertFalse(result["ran"])
            self.assertEqual(result["reason"], "daily_schedule_disabled")
            self.assertEqual(db_path.read_bytes(), before)
            self.assertFalse((tmp_path / "traces").exists())

    def test_scheduled_run_executes_read_only_when_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            manifest, db_path = _fixture(tmp_path)
            before = db_path.read_bytes()
            enable_daily_schedule(tmp_path / "schedule.json")
            result = run_scheduled(
                schedule_file=tmp_path / "schedule.json",
                manifest=manifest,
                db_path=db_path,
                trace_dir=tmp_path / "traces",
                request_id="daily-test",
            )
            self.assertTrue(result["ran"])
            self.assertEqual(result["trace"]["request_id"], "daily-test")
            self.assertEqual(len(result["trace"]["agents_executed"]), 7)
            self.assertTrue(result["trace"]["guardrails"]["all_passed"])
            self.assertEqual(db_path.read_bytes(), before)
            self.assertEqual(result["trace"]["inference_economics"]["estimated_cost_usd"], 0.0)

    def test_harness_cli_status_enable_skip_and_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            manifest, db_path = _fixture(tmp_path)
            schedule = tmp_path / "schedule.json"
            rc = harness_main(["--schedule-status", "--schedule-file", str(schedule)])
            self.assertEqual(rc, 0)
            self.assertFalse(schedule.exists())
            rc = harness_main(["--run-scheduled", "--schedule-file", str(schedule), "--manifest", str(manifest), "--db", str(db_path), "--trace-dir", str(tmp_path / "traces")])
            self.assertEqual(rc, 0)
            self.assertFalse((tmp_path / "traces").exists())
            rc = harness_main(["--enable-daily-schedule", "--schedule-file", str(schedule)])
            self.assertEqual(rc, 0)
            self.assertTrue(json.loads(schedule.read_text(encoding="utf8"))["enabled"])
            rc = harness_main(["--run-scheduled", "--schedule-file", str(schedule), "--manifest", str(manifest), "--db", str(db_path), "--trace-dir", str(tmp_path / "traces")])
            self.assertEqual(rc, 0)
            self.assertTrue(any((tmp_path / "traces").glob("batchproof-*.json")))
            rc = harness_main(["--disable-daily-schedule", "--schedule-file", str(schedule)])
            self.assertEqual(rc, 0)
            self.assertFalse(json.loads(schedule.read_text(encoding="utf8"))["enabled"])

    def test_on_demand_harness_demo_still_runs_without_enabling_schedule(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc = harness_main(["--demo", "--trace-dir", tmp])
            self.assertEqual(rc, 0)


class DailyTokenUsageDashboardTests(unittest.TestCase):
    def test_measured_daily_figures_are_character_estimates(self):
        bp = DAILY_TOKEN_USAGE["batchproof"]
        obg = DAILY_TOKEN_USAGE["openbusinessguard"]
        self.assertEqual(bp["gateway_calls"], 4)
        self.assertEqual(bp["cache_hits"], 1)
        self.assertEqual(bp["cache_misses"], 3)
        self.assertEqual(bp["estimated_input_tokens"], 91)
        self.assertEqual(bp["estimated_output_tokens"], 31)
        self.assertEqual(bp["estimated_cost_usd"], 0)
        self.assertEqual(obg["gateway_calls"], 4)
        self.assertEqual(obg["cache_hits"], 2)
        self.assertEqual(obg["estimated_input_tokens"], 94)
        self.assertEqual(obg["estimated_output_tokens"], 42)
        self.assertEqual(obg["estimated_cost_usd"], 0)
        self.assertEqual(DAILY_TOKEN_USAGE["combined_estimated_tokens"], 258)
        self.assertEqual(DAILY_TOKEN_USAGE["orders"], 1000)
        self.assertIn("max(1, (len(text)+3)//4)", DAILY_TOKEN_USAGE["token_method"])
        self.assertEqual(DAILY_TOKEN_USAGE["route"], "deterministic")
        self.assertFalse(DAILY_TOKEN_USAGE["model_reported_usage"])
        self.assertTrue(DAILY_TOKEN_USAGE["schedule_optional"])

    @unittest.skipUnless(HAS_DASHBOARD, "dashboard docs are not copied into the installed-package suite")
    def test_dashboard_shows_daily_usage_and_keeps_recorded_20_order_traces(self):
        html = (DASHBOARD / "index.html").read_text(encoding="utf8")
        template = (DASHBOARD / "template.html").read_text(encoding="utf8")
        data = json.loads((DASHBOARD / "dashboard_data.json").read_text(encoding="utf8"))
        for page in (html, template):
            self.assertIn("Daily token usage", page)
            self.assertIn("optional", page.lower())
            self.assertIn("character estimate", page.lower())
            self.assertIn("258", page)
            self.assertIn("91", page)
            self.assertIn("31", page)
            self.assertIn("94", page)
            self.assertIn("42", page)
        usage = data["daily_token_usage"]
        self.assertEqual(usage["combined_estimated_tokens"], 258)
        self.assertEqual(usage["batchproof"]["estimated_input_tokens"], 91)
        self.assertEqual(data["traces"]["batchproof"]["inference_economics"]["input_tokens"], 87)
        self.assertEqual(data["traces"]["batchproof"]["request_summary"]["manifest_items"], 20)
        self.assertEqual(data["traces"]["openbusinessguard"]["inference_economics"]["input_tokens"], 65)


if __name__ == "__main__":
    unittest.main()
