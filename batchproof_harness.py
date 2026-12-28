"""BatchProof Agent Harness CLI: run the 7 literal agents, evaluate them, and persist structured traces."""
from __future__ import annotations

import argparse
import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

import batchproof
from batchproof_agents import BatchProofAgentOrchestrator, list_agents, list_traces
from batchproof_eval import run_evaluations
from batchproof_schedule import (
    disable_daily_schedule,
    enable_daily_schedule,
    load_schedule,
    run_scheduled,
)


def _demo_fixture(tmp: Path) -> tuple[list[dict], Path, dict[str, str]]:
    goals = [{"run": "demo", "id": str(i), "state": "sent"} for i in range(1, 21)]
    db_path = tmp / "demo.sqlite3"
    with closing(sqlite3.connect(db_path)) as db:
        db.execute("CREATE TABLE outcomes(run TEXT, id TEXT, state TEXT)")
        rows = (
            [("demo", str(i), "sent") for i in range(1, 17)]
            + [("demo", "17", "sent"), ("demo", "17", "sent")]
            + [("demo", "18", "failed")]
            + [("demo", "19", "pending")]
        )
        db.executemany("INSERT INTO outcomes VALUES (?,?,?)", rows)
        db.commit()
    return goals, db_path, {"17": "duplicate", "18": "conflict", "19": "pending", "20": "missing"}


def _status_exit(status: str | None) -> int:
    if status == "VERIFIED":
        return 0
    if status in {"REVIEW", "BLOCKED"}:
        return 1
    return 2


def _load_manifest(path: str) -> list[dict]:
    goals = batchproof.loads(Path(path).read_text(encoding="utf8"))
    batchproof.validate_manifest(goals)
    return goals


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest", help="Path to JSON goals manifest")
    p.add_argument("--db", help="Path to SQLite outcomes database")
    p.add_argument("--demo", action="store_true", help="Run on a synthetic demo fixture")
    p.add_argument("--eval", action="store_true", help="Also run the evaluation suite")
    p.add_argument("--list-agents", action="store_true", help="List all literal runtime agents")
    p.add_argument("--list-traces", action="store_true", help="List saved trace files")
    p.add_argument("--trace-dir", default="traces", help="Directory to write/read JSON traces")
    p.add_argument("--request-id", default=None, help="Request ID for trace correlation")
    p.add_argument("--max-cycles", type=int, default=2)
    p.add_argument("--schedule-file", default=".batchproof-schedule.json", help="Optional daily-schedule config path")
    p.add_argument("--schedule-status", action="store_true", help="Show whether the optional daily schedule is on")
    p.add_argument("--enable-daily-schedule", action="store_true", help="Turn the optional daily schedule on")
    p.add_argument("--disable-daily-schedule", action="store_true", help="Turn the optional daily schedule off")
    p.add_argument("--run-scheduled", action="store_true", help="Run once if the optional daily schedule is enabled")
    args = p.parse_args(argv)

    if args.list_agents:
        print(json.dumps({"agents": list_agents()}, indent=2))
        return 0
    if args.list_traces:
        print(json.dumps({"traces": list_traces(args.trace_dir)}, indent=2))
        return 0
    if args.schedule_status:
        print(json.dumps({"schedule": load_schedule(args.schedule_file)}, indent=2))
        return 0
    if args.enable_daily_schedule:
        print(json.dumps({"schedule": enable_daily_schedule(args.schedule_file, max_cycles=args.max_cycles)}, indent=2))
        return 0
    if args.disable_daily_schedule:
        print(json.dumps({"schedule": disable_daily_schedule(args.schedule_file)}, indent=2))
        return 0
    if args.run_scheduled:
        try:
            if args.demo:
                with tempfile.TemporaryDirectory() as tmp:
                    result = run_scheduled(
                        schedule_file=args.schedule_file,
                        demo=True,
                        trace_dir=args.trace_dir,
                        request_id=args.request_id,
                        demo_fixture=_demo_fixture(Path(tmp)),
                    )
            else:
                if args.manifest or args.db:
                    if not args.manifest or not args.db:
                        p.error("--manifest and --db must be supplied together with nonempty paths")
                    _load_manifest(args.manifest)
                result = run_scheduled(
                    schedule_file=args.schedule_file,
                    manifest=args.manifest,
                    db_path=args.db,
                    trace_dir=args.trace_dir,
                    request_id=args.request_id,
                )
        except (ValueError, OSError) as exc:
            print(json.dumps({"error": str(exc)}, indent=2))
            return 2
        print(json.dumps(result, indent=2))
        if not result.get("ran"):
            return 0
        return _status_exit(result.get("trace", {}).get("final_verdict", {}).get("status"))

    output = {}
    if args.demo and (args.manifest is not None or args.db is not None):
        p.error("--demo cannot be combined with --manifest or --db")
    if args.manifest is not None or args.db is not None:
        if not args.manifest or not args.db:
            p.error("--manifest and --db must be supplied together with nonempty paths")

    try:
        if args.demo or (not args.manifest and not args.db and not args.eval):
            with tempfile.TemporaryDirectory() as tmp:
                goals, db_path, expected = _demo_fixture(Path(tmp))
                orch = BatchProofAgentOrchestrator(max_cycles=args.max_cycles)
                output["trace"] = orch.run(
                    goals=goals,
                    db_path=db_path,
                    request_id=args.request_id or "bp-demo-run",
                    expected_issues=expected,
                    trace_dir=args.trace_dir,
                )
        elif args.manifest and args.db:
            goals = _load_manifest(args.manifest)
            orch = BatchProofAgentOrchestrator(max_cycles=args.max_cycles)
            output["trace"] = orch.run(
                goals=goals,
                db_path=args.db,
                request_id=args.request_id,
                trace_dir=args.trace_dir,
            )
    except (ValueError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, indent=2))
        return 2

    if args.eval:
        output["evaluation"] = run_evaluations()

    print(json.dumps(output, indent=2))
    if "trace" in output:
        return _status_exit(output["trace"].get("final_verdict", {}).get("status"))
    if args.eval:
        evaluation = output["evaluation"]
        return 0 if evaluation["cases_passed"] == evaluation["cases_run"] else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
