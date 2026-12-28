"""Ecommerce batch-completion scenarios and the synthetic store simulation."""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path

from batchproof import verify
from batchproof_ecommerce import SCENARIOS, main as ecommerce_main, run_simulation


class EcommerceBatchScenarioTests(unittest.TestCase):
    def _run(self, goals, rows):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "batch.db"
            with closing(sqlite3.connect(db_path)) as db:
                db.execute(
                    "CREATE TABLE outcomes(run TEXT, id TEXT, state TEXT, units INTEGER, amount INTEGER)"
                )
                db.executemany(
                    "INSERT INTO outcomes VALUES (:run,:id,:state,:units,:amount)",
                    rows,
                )
                db.commit()
                from batchproof import sqlite_reader, sqlite_snapshot
                read = sqlite_reader(db)
                return verify(goals, read, delay=0, final_snapshot=sqlite_snapshot(db, read))

    def test_catalog_covers_translated_ecommerce_batches(self):
        names = {case["name"] for case in SCENARIOS}
        for required in (
            "fulfilment_missing",
            "fulfilment_pending",
            "fulfilment_partial_qty",
            "fulfilment_qty_excess",
            "split_fulfilment_missing_leg",
            "split_fulfilment_qty_conflict",
            "refund_missing",
            "refund_pending",
            "refund_duplicate",
            "return_refund_pending",
            "chargeback_ledger_missing",
            "chargeback_amount_conflict",
            "chargeback_reversal_missing",
            "refund_reversal_missing",
            "revised_order_conflict",
            "revised_order_missing",
            "refund_amount_conflict",
            "chargeback_unfinalized",
            "chargeback_reversal_pending",
            "order_missing",
            "payment_capture_missing",
            "payment_capture_duplicate",
            "clean_fulfilment",
            "clean_split_fulfilment",
            "clean_refund",
            "clean_return_refunded",
            "clean_chargeback_posted",
            "clean_revised_order",
            "clean_split_captures",
            "clean_order_recorded",
            "incomplete_outcomes_table",
            "incomplete_missing_database",
        ):
            self.assertIn(required, names)

    def test_partial_fulfilment_quantity_is_conflict_not_verified(self):
        goals = [{"run": "ful-1", "id": "line-1", "state": "shipped", "units": 5, "amount": 0}]
        rows = [{"run": "ful-1", "id": "line-1", "state": "shipped", "units": 2, "amount": 0}]
        report = self._run(goals, rows)
        self.assertEqual(report["status"], "REVIEW")
        self.assertEqual(report["review"], {"line-1": "conflict"})

    def test_clean_fulfilment_batch_verifies(self):
        goals = [
            {"run": "ful-2", "id": "line-1", "state": "shipped", "units": 5, "amount": 0},
            {"run": "ful-2", "id": "line-2", "state": "shipped", "units": 1, "amount": 0},
        ]
        report = self._run(goals, goals)
        self.assertEqual(report["status"], "VERIFIED")
        self.assertEqual(report["verified"], 2)

    def test_missing_chargeback_ledger_row_is_missing(self):
        goals = [{"run": "cb-1", "id": "cb-ledger-1", "state": "posted", "units": 0, "amount": 5000}]
        report = self._run(goals, [])
        self.assertEqual(report["review"], {"cb-ledger-1": "missing"})

    def test_unfinalized_chargeback_is_pending_even_if_amount_differs(self):
        goals = [{"run": "cb-2", "id": "cb-ledger-1", "state": "posted", "units": 0, "amount": 5000}]
        rows = [{"run": "cb-2", "id": "cb-ledger-1", "state": "pending", "units": 0, "amount": 0}]
        report = self._run(goals, rows)
        self.assertEqual(report["status"], "REVIEW")
        self.assertEqual(report["review"], {"cb-ledger-1": "pending"})

    def test_clean_split_captures_stay_verified_on_rescan(self):
        goals = [
            {"run": "cap-ok", "id": "cap-1", "state": "captured", "units": 0, "amount": 400},
            {"run": "cap-ok", "id": "cap-2", "state": "captured", "units": 0, "amount": 600},
        ]
        first = self._run(goals, goals)
        second = self._run(goals, goals)
        self.assertEqual(first["status"], "VERIFIED")
        self.assertEqual(second["status"], "VERIFIED")
        self.assertEqual(second["review"], {})


class EcommerceSimulationTests(unittest.TestCase):
    def test_simulation_records_catches_misses_and_clean_controls(self):
        report = run_simulation(cases=120, seed=7)
        self.assertEqual(report["cases"], 120)
        self.assertGreater(report["fault_cases"], 0)
        self.assertGreater(report["clean_cases"], 0)
        self.assertGreater(report["incomplete_cases"], 0)
        self.assertEqual(report["missed"], [])
        self.assertEqual(report["false_alarms"], [])
        self.assertEqual(report["incomplete_evidence_passed"], 0)
        self.assertGreaterEqual(report["incomplete_evidence_blocked"], 1)
        self.assertFalse(report["money_moved"])
        self.assertFalse(report["live_merchant"])
        self.assertIn("fulfilment_partial_qty", report["caught"])
        self.assertIn("chargeback_ledger_missing", report["caught"])
        self.assertIn("clean_fulfilment", report["clean"])
        self.assertIn("clean_split_captures", report["clean"])
        self.assertIn("chargeback_unfinalized", report["caught"])
        self.assertIn("refund_amount_conflict", report["caught"])
        self.assertIn("payment_total_mismatch", report["not_applicable"])
        self.assertIn("revised_order_underpaid", report["not_applicable"])
        self.assertIn("settlement_bank_mismatch", report["not_applicable"])

    def test_cli_json_report(self):
        buf = StringIO()
        with redirect_stdout(buf):
            code = ecommerce_main(["--cases", "40", "--seed", "3", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["cases"], 40)
        self.assertEqual(payload["missed"], [])
        self.assertEqual(payload["false_alarms"], [])
