"""Runnable evaluation suite for BatchProof agents: detection, false positives, rubric, and latency."""
from __future__ import annotations

import sqlite3
import statistics
import tempfile
import time
from contextlib import closing
from pathlib import Path

from batchproof_agents import BatchProofAgentOrchestrator


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round((pct / 100.0) * (len(s) - 1)))))
    return round(s[idx], 3)


def run_evaluations(extra_cases: list[dict] | None = None) -> dict:
    cases = [
        {
            "name": "clean_batch_10",
            "goals": [{"run": "eval1", "id": f"ord-{i}", "state": "sent"} for i in range(1, 11)],
            "rows": [("eval1", f"ord-{i}", "sent") for i in range(1, 11)],
            "expected_issues": {},
        },
        {
            "name": "mixed_4_faults_20",
            "goals": [{"run": "eval2", "id": f"ord-{i}", "state": "sent"} for i in range(1, 21)],
            "rows": (
                [("eval2", f"ord-{i}", "sent") for i in range(1, 17)]
                + [("eval2", "ord-17", "sent"), ("eval2", "ord-17", "sent")]
                + [("eval2", "ord-18", "failed")]
                + [("eval2", "ord-19", "pending")]
            ),
            "expected_issues": {"ord-17": "duplicate", "ord-18": "conflict", "ord-19": "pending", "ord-20": "missing"},
        },
    ]
    if extra_cases:
        cases.extend(extra_cases)

    results = []
    latencies = []
    total_tp = total_fp = total_fn = 0

    for c in cases:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / f"{c['name']}.sqlite3"
            with closing(sqlite3.connect(db_path)) as db:
                db.execute("CREATE TABLE outcomes(run TEXT, id TEXT, state TEXT)")
                db.executemany("INSERT INTO outcomes VALUES (?,?,?)", c["rows"])
                db.commit()
            t0 = time.perf_counter()
            orch = BatchProofAgentOrchestrator(max_cycles=2)
            trace = orch.run(
                goals=c["goals"],
                db_path=db_path,
                request_id=f"eval-{c['name']}",
                expected_issues=c["expected_issues"],
                rounds=2,
            )
            ms = round((time.perf_counter() - t0) * 1000.0, 3)
            latencies.append(ms)
            actual = trace["final_verdict"]["review"]
            exp = c["expected_issues"]
            tp = sum(1 for k, v in exp.items() if actual.get(k) == v)
            fp = sum(1 for k, v in actual.items() if exp.get(k) != v)
            fn = len(exp) - tp
            total_tp += tp
            total_fp += fp
            total_fn += fn
            results.append({
                "case": c["name"],
                "passed": tp == len(exp) and fp == 0 and trace["guardrails"]["all_passed"],
                "tp": tp,
                "fp": fp,
                "fn": fn,
                "rubric_score": trace["evaluation"]["rubric_score"],
                "latency_ms": ms,
                "cycles": trace["cycles_completed"],
            })

    precision = round(total_tp / (total_tp + total_fp), 4) if (total_tp + total_fp) else 1.0
    recall = round(total_tp / (total_tp + total_fn), 4) if (total_tp + total_fn) else 1.0
    return {
        "app": "batchproof",
        "cases_run": len(results),
        "cases_passed": sum(1 for r in results if r["passed"]),
        "tp": total_tp,
        "fp": total_fp,
        "fn": total_fn,
        "precision": precision,
        "recall": recall,
        "latency_ms": {
            "mean": round(statistics.mean(latencies), 3) if latencies else 0.0,
            "p50": _percentile(latencies, 50),
            "p95": _percentile(latencies, 95),
        },
        "results": results,
    }
