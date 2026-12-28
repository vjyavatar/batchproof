"""Synthetic ecommerce batches for BatchProof completion checks.

This module translates OpenBusinessGuard ecommerce cases into batch-completion
questions: did every expected fulfilment, refund, chargeback, return, revised
order, or capture finish exactly once in the expected state? It does not copy
OpenBusinessGuard's business-rule engine, move money, or claim live merchant
certification.
"""
from __future__ import annotations

import argparse
import json
import random
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from batchproof import sqlite_reader, sqlite_snapshot, verify

NOT_APPLICABLE = {
    "payment_total_mismatch": (
        "Summing several captures against an order total is payment reconciliation. "
        "BatchProof instead checks that each expected capture ID finished once."
    ),
    "partial_fulfilment_overdue": (
        "A fulfilment deadline is a business SLA. BatchProof reports pending, missing, "
        "or quantity conflict on the expected fulfilment items."
    ),
    "return_refund_overdue": (
        "A refund deadline after warehouse receipt is a business SLA. BatchProof reports "
        "whether the expected refund item is missing, pending, duplicated, or conflicting."
    ),
    "revised_order_underpaid": (
        "Comparing captured net funds with a revised order total is money reconciliation."
    ),
    "revised_order_overpaid": (
        "Comparing captured net funds with a revised order total is money reconciliation."
    ),
    "settlement_bank_mismatch": (
        "Bank deposit matching is settlement reconciliation, not batch item completion."
    ),
    "missing_order_coverage": (
        "Proving an order is absent needs complete order-source coverage. "
        "BatchProof reports a missing expected order ID as missing, not as proof of absence."
    ),
    "live_merchant_validation": "Needs live merchant credentials.",
    "automated_bank_feeds": "Needs bank credentials and statement connectors.",
    "live_operations_connectors": "Needs provider credentials for each operations profile.",
    "multi_merchant_isolation": "Needs a tenancy and access-control design change.",
}


def _goal(run, item_id, state, units=0, amount=0):
    return {"run": run, "id": item_id, "state": state, "units": units, "amount": amount}


def _row(goal, **changes):
    row = dict(goal)
    row.update(changes)
    return row


def _scenario(name, kind, goals, rows, expected, *, table=True):
    return {
        "name": name,
        "kind": kind,
        "goals": goals,
        "rows": rows,
        "expected": expected,
        "table": table,
    }


def build_scenarios(seed: int = 7) -> list[dict]:
    rng = random.Random(seed)
    n = rng.randint(1000, 9999)
    scenarios = []

    run = f"ful-miss-{n}"
    goals = [_goal(run, "line-1", "shipped", 2), _goal(run, "line-2", "shipped", 1)]
    scenarios.append(_scenario("fulfilment_missing", "fault", goals, [goals[0]], {"line-2": "missing"}))

    run = f"ful-pend-{n}"
    goals = [_goal(run, "line-1", "shipped", 2)]
    scenarios.append(_scenario("fulfilment_pending", "fault", goals, [_row(goals[0], state="pending")], {"line-1": "pending"}))

    run = f"ful-part-{n}"
    goals = [_goal(run, "line-1", "shipped", 5)]
    scenarios.append(_scenario("fulfilment_partial_qty", "fault", goals, [_row(goals[0], units=2)], {"line-1": "conflict"}))

    run = f"ful-ex-{n}"
    goals = [_goal(run, "line-1", "shipped", 5)]
    scenarios.append(_scenario("fulfilment_qty_excess", "fault", goals, [_row(goals[0], units=7)], {"line-1": "conflict"}))

    run = f"split-miss-{n}"
    goals = [_goal(run, "ship-a", "shipped", 3), _goal(run, "ship-b", "shipped", 3)]
    scenarios.append(_scenario("split_fulfilment_missing_leg", "fault", goals, [goals[0]], {"ship-b": "missing"}))

    run = f"split-qty-{n}"
    goals = [_goal(run, "ship-a", "shipped", 3), _goal(run, "ship-b", "shipped", 3)]
    scenarios.append(_scenario(
        "split_fulfilment_qty_conflict", "fault", goals,
        [goals[0], _row(goals[1], units=1)], {"ship-b": "conflict"},
    ))

    run = f"rf-miss-{n}"
    goals = [_goal(run, "refund-1", "refunded", amount=2500)]
    scenarios.append(_scenario("refund_missing", "fault", goals, [], {"refund-1": "missing"}))

    run = f"rf-pend-{n}"
    goals = [_goal(run, "refund-1", "refunded", amount=2500)]
    scenarios.append(_scenario("refund_pending", "fault", goals, [_row(goals[0], state="pending")], {"refund-1": "pending"}))

    run = f"rf-dup-{n}"
    goals = [_goal(run, "refund-1", "refunded", amount=2500)]
    scenarios.append(_scenario("refund_duplicate", "fault", goals, [goals[0], goals[0]], {"refund-1": "duplicate"}))

    run = f"ret-pend-{n}"
    goals = [_goal(run, "return-refund-1", "refunded", amount=2500)]
    scenarios.append(_scenario(
        "return_refund_pending", "fault", goals,
        [_row(goals[0], state="pending")], {"return-refund-1": "pending"},
    ))

    run = f"cb-miss-{n}"
    goals = [_goal(run, "cb-ledger-1", "posted", amount=5000)]
    scenarios.append(_scenario("chargeback_ledger_missing", "fault", goals, [], {"cb-ledger-1": "missing"}))

    run = f"cb-amt-{n}"
    goals = [_goal(run, "cb-ledger-1", "posted", amount=5000)]
    scenarios.append(_scenario(
        "chargeback_amount_conflict", "fault", goals,
        [_row(goals[0], amount=4500)], {"cb-ledger-1": "conflict"},
    ))

    run = f"cb-rev-{n}"
    goals = [_goal(run, "cb-reversal-1", "reversed", amount=5000)]
    scenarios.append(_scenario("chargeback_reversal_missing", "fault", goals, [], {"cb-reversal-1": "missing"}))

    run = f"rf-rev-{n}"
    goals = [_goal(run, "refund-reversal-1", "reversed", amount=0)]
    scenarios.append(_scenario("refund_reversal_missing", "fault", goals, [], {"refund-reversal-1": "missing"}))

    run = f"rev-conf-{n}"
    goals = [_goal(run, "order-1", "revised", amount=12000)]
    scenarios.append(_scenario(
        "revised_order_conflict", "fault", goals,
        [_row(goals[0], amount=10000)], {"order-1": "conflict"},
    ))

    run = f"rev-miss-{n}"
    goals = [_goal(run, "order-1", "revised", amount=12000)]
    scenarios.append(_scenario("revised_order_missing", "fault", goals, [], {"order-1": "missing"}))

    run = f"rf-amt-{n}"
    goals = [_goal(run, "refund-1", "refunded", amount=2500)]
    scenarios.append(_scenario(
        "refund_amount_conflict", "fault", goals,
        [_row(goals[0], amount=2000)], {"refund-1": "conflict"},
    ))

    run = f"cb-open-{n}"
    goals = [_goal(run, "cb-ledger-1", "posted", amount=5000)]
    scenarios.append(_scenario(
        "chargeback_unfinalized", "fault", goals,
        [_row(goals[0], state="pending", amount=0)], {"cb-ledger-1": "pending"},
    ))

    run = f"cb-rev-pend-{n}"
    goals = [_goal(run, "cb-reversal-1", "reversed", amount=5000)]
    scenarios.append(_scenario(
        "chargeback_reversal_pending", "fault", goals,
        [_row(goals[0], state="pending")], {"cb-reversal-1": "pending"},
    ))

    run = f"ord-miss-{n}"
    goals = [_goal(run, "order-1", "created", amount=12000)]
    scenarios.append(_scenario("order_missing", "fault", goals, [], {"order-1": "missing"}))

    run = f"cap-miss-{n}"
    goals = [_goal(run, "cap-1", "captured", amount=400), _goal(run, "cap-2", "captured", amount=600)]
    scenarios.append(_scenario("payment_capture_missing", "fault", goals, [goals[0]], {"cap-2": "missing"}))

    run = f"cap-dup-{n}"
    goals = [_goal(run, "cap-1", "captured", amount=1000)]
    scenarios.append(_scenario("payment_capture_duplicate", "fault", goals, [goals[0], goals[0]], {"cap-1": "duplicate"}))

    run = f"ful-ok-{n}"
    goals = [_goal(run, "line-1", "shipped", 5), _goal(run, "line-2", "shipped", 1)]
    scenarios.append(_scenario("clean_fulfilment", "clean", goals, goals, {}))

    run = f"split-ok-{n}"
    goals = [_goal(run, "ship-a", "shipped", 3), _goal(run, "ship-b", "shipped", 3)]
    scenarios.append(_scenario("clean_split_fulfilment", "clean", goals, goals, {}))

    run = f"rf-ok-{n}"
    goals = [_goal(run, "refund-1", "refunded", amount=2500)]
    scenarios.append(_scenario("clean_refund", "clean", goals, goals, {}))

    run = f"ret-ok-{n}"
    goals = [_goal(run, "return-refund-1", "refunded", amount=2500)]
    scenarios.append(_scenario("clean_return_refunded", "clean", goals, goals, {}))

    run = f"cb-ok-{n}"
    goals = [_goal(run, "cb-ledger-1", "posted", amount=5000)]
    scenarios.append(_scenario("clean_chargeback_posted", "clean", goals, goals, {}))

    run = f"cb-rev-ok-{n}"
    goals = [_goal(run, "cb-reversal-1", "reversed", amount=5000)]
    scenarios.append(_scenario("clean_chargeback_reversed", "clean", goals, goals, {}))

    run = f"rev-ok-{n}"
    goals = [_goal(run, "order-1", "revised", amount=12000)]
    scenarios.append(_scenario("clean_revised_order", "clean", goals, goals, {}))

    run = f"cap-ok-{n}"
    goals = [_goal(run, "cap-1", "captured", amount=400), _goal(run, "cap-2", "captured", amount=600)]
    scenarios.append(_scenario("clean_split_captures", "clean", goals, goals, {}))

    run = f"ord-ok-{n}"
    goals = [_goal(run, "order-1", "created", amount=12000)]
    scenarios.append(_scenario("clean_order_recorded", "clean", goals, goals, {}))

    run = f"inc-{n}"
    goals = [_goal(run, "line-1", "shipped", 1)]
    scenarios.append(_scenario("incomplete_outcomes_table", "incomplete", goals, [], {}, table=False))

    run = f"inc-db-{n}"
    goals = [_goal(run, "line-1", "shipped", 1)]
    scenarios.append(_scenario(
        "incomplete_missing_database", "incomplete", goals, [], {}, table=False,
    ))
    scenarios[-1]["missing_db"] = True

    return scenarios


SCENARIOS = build_scenarios(7)


def _verify_case(case: dict, db_path: Path) -> dict:
    if case.get("missing_db"):
        def missing_read(*_):
            raise sqlite3.OperationalError("missing database")
        return verify(case["goals"], missing_read, delay=0, rounds=1)
    with closing(sqlite3.connect(db_path)) as db:
        if case["table"]:
            db.execute(
                "CREATE TABLE outcomes(run TEXT, id TEXT, state TEXT, units INTEGER, amount INTEGER)"
            )
            db.executemany(
                "INSERT INTO outcomes VALUES (:run,:id,:state,:units,:amount)",
                case["rows"],
            )
            db.commit()
    uri = db_path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        read = sqlite_reader(db)
        return verify(case["goals"], read, delay=0, rounds=1, final_snapshot=sqlite_snapshot(db, read))


def run_simulation(*, cases: int = 200, seed: int = 7) -> dict:
    if type(cases) is not int or cases < 1:
        raise ValueError("cases must be a positive integer")
    catalog = build_scenarios(seed)
    rng = random.Random(seed)
    planned = [catalog[i % len(catalog)] for i in range(cases)]
    rng.shuffle(planned)

    caught, missed, clean, false_alarms = [], [], [], []
    caught_counts, clean_counts, fault_counts = {}, {}, {}
    incomplete_blocked = 0
    incomplete_passed = 0
    incomplete_cases = 0
    fault_cases = 0
    clean_cases = 0

    with tempfile.TemporaryDirectory() as tmp:
        for index, template in enumerate(planned):
            case = dict(template)
            case["goals"] = [dict(g, run=f"{g['run']}-{index}") for g in template["goals"]]
            case["rows"] = [dict(r, run=f"{r['run']}-{index}") for r in template["rows"]]
            db_path = Path(tmp) / f"case-{index}.sqlite3"
            report = _verify_case(case, db_path)
            if case["kind"] == "fault":
                fault_cases += 1
                fault_counts[case["name"]] = fault_counts.get(case["name"], 0) + 1
                if report["status"] == "REVIEW" and report["review"] == case["expected"]:
                    caught_counts[case["name"]] = caught_counts.get(case["name"], 0) + 1
                    if case["name"] not in caught:
                        caught.append(case["name"])
                else:
                    missed.append({
                        "scenario": case["name"],
                        "expected": case["expected"],
                        "observed": report["review"],
                        "status": report["status"],
                    })
            elif case["kind"] == "clean":
                clean_cases += 1
                clean_counts[case["name"]] = clean_counts.get(case["name"], 0) + 1
                if report["status"] == "VERIFIED" and not report["review"]:
                    if case["name"] not in clean:
                        clean.append(case["name"])
                else:
                    false_alarms.append({
                        "scenario": case["name"],
                        "observed": report["review"],
                        "status": report["status"],
                    })
            else:
                incomplete_cases += 1
                if report["status"] == "VERIFIED":
                    incomplete_passed += 1
                    false_alarms.append({
                        "scenario": case["name"],
                        "observed": report["review"],
                        "status": report["status"],
                    })
                else:
                    incomplete_blocked += 1

    return {
        "environment": "synthetic-ecommerce-batch-sim",
        "live_merchant": False,
        "cases": cases,
        "seed": seed,
        "fault_cases": fault_cases,
        "clean_cases": clean_cases,
        "incomplete_cases": incomplete_cases,
        "fault_counts": fault_counts,
        "caught": caught,
        "caught_counts": caught_counts,
        "missed": missed,
        "clean": clean,
        "clean_counts": clean_counts,
        "false_alarms": false_alarms,
        "incomplete_evidence_blocked": incomplete_blocked,
        "incomplete_evidence_passed": incomplete_passed,
        "money_moved": False,
        "not_applicable": NOT_APPLICABLE,
        "limitations": [
            "Synthetic records only; not live merchant certification.",
            "Missing evidence is not proof of absence; incomplete cases stay REVIEW.",
            "No charge, refund, payout, fulfilment, or order mutation is performed.",
            "Only VERIFIED allows success.",
        ],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run synthetic ecommerce batch-completion checks")
    parser.add_argument("--cases", type=int, default=200)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = run_simulation(cases=args.cases, seed=args.seed)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(
            f"Synthetic ecommerce batch simulation: {report['cases']} cases, "
            f"{report['fault_cases']} faults, {report['clean_cases']} clean, "
            f"{len(report['missed'])} missed, {len(report['false_alarms'])} false alarms, "
            f"{report['incomplete_evidence_blocked']} incomplete held back"
        )
        print("Caught:", ", ".join(report["caught"]) or "none")
        print("Clean:", ", ".join(report["clean"]) or "none")
        if report["missed"]:
            print("Missed:", json.dumps(report["missed"], indent=2))
        if report["false_alarms"]:
            print("False alarms:", json.dumps(report["false_alarms"], indent=2))
    return 0 if not report["missed"] and not report["false_alarms"] and report["incomplete_evidence_passed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
