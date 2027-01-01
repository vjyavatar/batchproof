"""Offline cross-project evaluations using temporary databases and synthetic data."""
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from mcp.server.fastmcp.exceptions import ToolError

from batchproof import verify
from batchproof_obg import check
from hosted.server import mcp
from obg import __version__ as obg_version, operations, settlement
from obg.engine import Config, Engine, RULES
from obg.ops_examples import cases, observation
from obg.scenarios import catalog


NOW = 1_700_000_000
# Keep expectations independent of the runtime rule registry.
# The hosted 0.8.1 contract predates aggregate payment discrepancies.
TOTAL_RULES = set() if obg_version == "0.8.1" else {"payment_total_mismatch"}
DUPLICATE_RULES = {"duplicate_payment"} | TOTAL_RULES
COMMERCE = TOTAL_RULES | {
    "amount_mismatch", "duplicate_payment", "cancelled_paid", "fulfilment_delay",
    "missing_order", "missing_prepaid_payment", "refund_integrity", "refund_without_payment",
}


class CommerceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "shop.db"
        self.engine = Engine(self.path, Config(missing_after=10, fulfil_after=30))

    def active(self, when=NOW):
        return {i["rule"] for i in self.engine.scan(when)["incidents"]
                if i["state"] != "resolved"}

    def test_catalog_has_executable_examples(self):
        expected = COMMERCE | set(settlement.SETTLEMENT_RULES) | {x[0] for x in cases(NOW)}
        self.assertEqual(set(RULES), expected)
        self.assertCountEqual((row["rule"] for row in catalog()), expected)
        self.assertGreaterEqual(len(expected), 100)

    def test_operations_detection_unknown_then_recovery(self):
        fixtures = cases(NOW)
        expected = {key for key, *_ in fixtures}
        self.assertEqual(len(fixtures), len(expected))
        self.assertEqual(expected, set(operations.OPERATIONS_RULES))
        for seq, complete in enumerate([True, False, True]):
            when = NOW + seq
            samples = [
                observation(key, kind, bad if seq == 0 else bad | corrections,
                            when, f"case-{seq}-{key}", complete=complete)
                for key, kind, bad, corrections in fixtures
            ]
            operations.ingest_many(self.engine, samples, when)
            active = self.active(when)
            self.assertEqual(active, expected if seq < 2 else set(),
                             f"stage {seq}: incomplete evidence cannot clear a finding")
        print(f"Validated {len(expected)} operational rules through all three stages.")

    def event(self, kind, ref, obj, amount=None, when=NOW-60):
        source = "payments" if kind.startswith("payment.") else "orders"
        record = dict(id=f"{obj}-{kind}", source=source, kind=kind, ref=ref,
                      object_id=obj, occurred=when)
        if amount is not None:
            record.update(amount=amount, currency="USD")
        self.engine.ingest(record, when)
        return record

    def test_commerce_refunds_and_coverage(self):
        for ref in ("short", "double", "late", "cancel", "excess", "prepaid"):
            self.event("order.created", ref, "order-"+ref, 1200)
            if ref != "prepaid":
                self.event("payment.succeeded", ref, "pay-"+ref, 900 if ref == "short" else 1200)
            if ref not in ("prepaid", "late", "cancel"):
                self.event("order.fulfilled", ref, "order-"+ref)
        self.event("payment.succeeded", "double", "second", 1200)
        self.event("order.cancelled", "cancel", "order-cancel")
        self.event("order.payment_required", "prepaid", "order-prepaid")
        self.event("payment.refunded", "excess", "pay-excess", 1400)
        self.event("payment.refunded", "unknown", "orphan", 500)
        self.event("payment.succeeded", "absent", "paid-alone", 1200)
        self.assertEqual(self.active(), {"amount_mismatch", "cancelled_paid",
                                         "duplicate_payment", "refund_integrity"} | TOTAL_RULES)
        for source in ("payments", "orders"):
            self.engine.ingest(dict(id="coverage-"+source, kind="source.coverage",
                                    source=source, object_id=source, ref=source, occurred=NOW), NOW)
        self.assertEqual(self.active(), COMMERCE)

    def test_settlement_single_changes_and_negative_control(self):
        variants = {
            "clean": {},
            "fee_mismatch": {"sale": {"expected_fee": 100}},
            "fx_mismatch": {"sale": {"expected_gross": 10500}},
            "entry_mismatch": {"sale": {"net": 9600}},
            "payout_mismatch": {"payout": {"amount": 9500}, "credit": {"amount": 9500}},
            "bank_mismatch": {"credit": {"amount": 9400}},
            "bank_trace_mismatch": {"credit": {"payout_trace": "wrong"}},
            "bank_missing": {"bank": {"deposits": []}},
            "payout_failed": {"payout": {"status": "failed"}},
            "payout_overdue": {"payout": {"status": "in_transit"}},
        }
        tested = set()
        for name, change in variants.items():
            with self.subTest(name=name):
                db = Engine(self.path.with_name(name+".db"))
                sale = dict(id="sale", kind="sale", gross=10000, fee=300, net=9700,
                            expected_fee=300, fee_policy="contract", source_currency="EUR",
                            source_amount=9200, expected_gross=10000, fx_reference="benchmark")
                payout = dict(amount=9700, status="paid", created=NOW-1000, arrival=NOW-500,
                              grace_seconds=60, trace="receipt")
                credit = dict(id="credit", amount=9700, posted=NOW-300, payout_trace="receipt")
                bank = dict(complete=True, bank_alias="bank", covered_from=NOW-1200,
                            covered_through=NOW, deposits=[credit])
                for field, record in zip(("sale", "payout", "credit", "bank"),
                                         (sale, payout, credit, bank)):
                    record.update(change.get(field, {}))
                for stream, data in [("payout", payout), ("ledger", dict(complete=True,
                                     entries=[sale])), ("bank", bank)]:
                    settlement.ingest(db, dict(id=stream, stream=stream, data=data, observed=NOW,
                                      provider="stripe", account="shop", payout="sample",
                                      currency="USD"), NOW)
                report = db.scan(NOW)
                actual = {item["rule"] for item in report["incidents"]}
                self.assertEqual(actual, set() if name == "clean" else {"settlement_"+name})
                if name == "clean":
                    self.assertTrue(report["settlements"][0]["verified"])
                tested.update(actual)
        self.assertEqual(tested, set(settlement.SETTLEMENT_RULES))

    def test_split_capture_total_is_independent_of_duplicate_review(self):
        self.event("order.created", "split", "order", 1200)
        self.event("payment.succeeded", "split", "first", 900)
        self.event("payment.succeeded", "split", "second", 300)
        # Equal totals alone do not prove that a split was authorized.
        self.assertEqual(self.active(), {"duplicate_payment"})
        self.event("payment.succeeded", "split", "extra", 50, NOW+1)
        self.assertEqual(self.active(NOW+1), DUPLICATE_RULES)
        if TOTAL_RULES:
            row = next(r for r in self.engine.scan(NOW+1)["incidents"]
                       if r["rule"] == "payment_total_mismatch")
            self.assertEqual((row["amount"], row["currency"]), (50, "USD"))

    def test_late_payment_replay_vs_changed_evidence(self):
        order = self.event("order.created", "mug", "order", 1200)
        payment = self.event("payment.succeeded", "mug", "first", 1200)
        self.assertFalse(self.engine.ingest(payment, NOW))
        self.engine.ingest(dict(payment, id="other-delivery"), NOW)
        self.assertEqual(self.active(), set())
        self.event("payment.succeeded", "mug", "second", 1200, NOW+1)
        self.assertEqual(self.active(NOW+1), DUPLICATE_RULES)
        key = "duplicate_payment:mug"
        self.assertTrue(self.engine.review(key, NOW+2))
        prior = next(i for i in self.engine.scan(NOW+3)["incidents"] if i["id"] == key)
        self.assertEqual(prior["state"], "reviewed")
        self.event("payment.succeeded", "mug", "third", 1200, NOW+4)
        incident = next(i for i in self.engine.scan(NOW+4)["incidents"] if i["id"] == key)
        self.assertEqual(incident["state"], "open", "New payment evidence needs fresh review")
        # Persistence of a requested subset cannot establish payment uniqueness.
        before = self.path.read_bytes()
        self.assertEqual(check([order, payment], self.path, rounds=1)["verified"], 2)
        self.assertEqual(check([dict(payment, amount=900)], self.path, rounds=1)["status"], "REVIEW")
        self.assertEqual(self.path.read_bytes(), before)

    def test_final_snapshot_catches_late_duplicate_and_changed_amount(self):
        targets = [dict(run="checkout", id=k, state="posted", amount=1200) for k in "ABC"]
        first = {row["id"]: [row] for row in targets}
        observed = []

        def latest(run, ids):
            observed.append((run, set(ids)))
            return {"A": [targets[0], targets[0].copy()],
                    "B": [dict(targets[1], amount=900)],
                    "C": [targets[2]]}

        report = verify(targets, lambda run, key: first[key], final_snapshot=latest)
        self.assertEqual(observed, [("checkout", {"A", "B", "C"})])
        self.assertEqual(report["status"], "REVIEW")
        self.assertEqual(report["review"], {"A": "duplicate", "B": "conflict"})
        self.assertEqual(report["verified"], 1)


class SandboxTests(unittest.IsolatedAsyncioTestCase):
    async def test_synthetic_tools(self):
        async def call(tool, **kwargs):
            value = await mcp.call_tool(tool, kwargs)
            return value if isinstance(value, dict) else json.loads(value[0].text)

        tools = await mcp.list_tools()
        self.assertCountEqual([t.name for t in tools], ["batchproof_demo", "openbusinessguard_demo",
                                                       "check_batch_indices"])
        for tool in tools:
            self.assertTrue(tool.annotations.readOnlyHint)
            self.assertFalse(tool.annotations.destructiveHint)
            self.assertFalse(tool.annotations.openWorldHint)
        with patch.object(socket.socket, "connect", side_effect=AssertionError("network access")) as net:
            for case, n in [("mixed", 96), ("updated", 97), ("clean", 100)]:
                result = await call("batchproof_demo", scenario=case)
                self.assertIs(result["synthetic"], True)
                self.assertEqual(result["verified"], n)
            for case in ("amount_mismatch", "refund_integrity", "duplicate_payment", "matched"):
                result = await call("openbusinessguard_demo", scenario=case)
                self.assertIs(result["synthetic"], True)
                self.assertEqual(result["provider_actions"], 0)
                expected = [] if case == "matched" else [case]
                if case == "duplicate_payment":
                    expected = DUPLICATE_RULES
                self.assertCountEqual([r["rule"] for r in result["findings"]], expected)
            with self.assertRaises(ToolError):
                await call("openbusinessguard_demo", scenario="live")
            with self.assertRaises(ToolError):
                await call("check_batch_indices", expected_count=1, completed=["order-A"])
            net.assert_not_called()
