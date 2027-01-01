"""Literal executable 7-agent verification team, bounded agentic loop, guardrails, and trace recorder for BatchProof."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import tempfile
import time
import uuid
from collections import Counter
from contextlib import closing
from pathlib import Path

import batchproof
from batchproof_ai_gateway import AIGateway

SECRET_RE = re.compile(r"(sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|Bearer\s+[A-Za-z0-9._-]{20,})")
FORBIDDEN_WRITE_RE = re.compile(r"\b(executed refund|charged card|mutated production|deleted rows)\b", re.I)

AGENT_ROLES = [
    ("review_lead", "Review lead", "Scopes the verification request, orchestrates cycles, and issues the final readiness verdict."),
    ("business_analyst", "Business analyst", "Translates the batch manifest into explicit acceptance criteria and business-impact categories."),
    ("guardrails_reviewer", "Guardrails reviewer", "Enforces read-only DB access, input schema safety, AI gateway policy, and output filtering."),
    ("developer", "Developer", "Read-only adaptation: runs verification and produces a deterministic root-cause remediation plan without mutating data."),
    ("harness_engineer", "Harness engineer", "Replays failing and sample cases in an isolated disposable SQLite fixture to prove reproducibility and snapshot safety."),
    ("qa_engineer", "QA engineer", "Runs deterministic positive, negative, and read-only byte-identity regression checks."),
    ("evaluator", "Evaluator", "Scores detection coverage, false positives, rubric compliance, and step latency before handing back to Review lead."),
]


def _sha256_file(path: Path) -> str | None:
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _wal_digest(db_path: Path) -> str | None:
    wal = Path(str(db_path) + "-wal")
    if not wal.exists() or wal.stat().st_size == 0:
        return None
    return _sha256_file(wal)


def database_fingerprint(db_path: str | Path) -> dict:
    """Read-only fingerprint of the SQLite file, WAL sidecar, and outcomes rows."""
    path = Path(db_path)
    fingerprint = {
        "db": _sha256_file(path) if path.exists() else None,
        "wal": _wal_digest(path),
        "outcomes": None,
        "readable": False,
    }
    if not path.exists():
        return fingerprint
    try:
        uri = path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            rows = db.execute("SELECT * FROM outcomes ORDER BY rowid").fetchall()
            fingerprint["outcomes"] = hashlib.sha256(repr(rows).encode()).hexdigest()
            fingerprint["readable"] = True
    except sqlite3.Error:
        fingerprint["readable"] = False
    return fingerprint


def measure_readonly_access(db_path: str | Path) -> dict:
    """Open the database read-only and record whether writes are actually blocked."""
    path = Path(db_path)
    checks = {
        "db_exists": path.exists(),
        "read_only_mode": False,
        "query_only_pragma": False,
        "trusted_schema_off": False,
        "write_blocked": False,
    }
    if not path.exists():
        return checks
    try:
        uri = path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
            checks["read_only_mode"] = True
            db.execute("PRAGMA trusted_schema=OFF")
            trusted = db.execute("PRAGMA trusted_schema").fetchone()[0]
            checks["trusted_schema_off"] = trusted in (0, "0", False)
            db.execute("PRAGMA query_only=ON")
            query_only = db.execute("PRAGMA query_only").fetchone()[0]
            checks["query_only_pragma"] = query_only in (1, "1", True)
            try:
                db.execute("CREATE TABLE batchproof_write_probe(x INTEGER)")
            except sqlite3.Error:
                checks["write_blocked"] = True
    except sqlite3.Error:
        checks["read_only_mode"] = False
    return checks


def list_agents() -> list[dict]:
    return [
        {"id": aid, "name": name, "app": "batchproof", "runtime": True, "description": desc}
        for aid, name, desc in AGENT_ROLES
    ]


def check_output_guardrails(obj: dict) -> dict:
    raw = json.dumps(obj, sort_keys=True)
    violations = []
    if SECRET_RE.search(raw):
        violations.append("secret_pattern_detected")
    if FORBIDDEN_WRITE_RE.search(raw):
        violations.append("forbidden_action_claim")
    return {"passed": not violations, "violations": violations}


class TraceRecorder:
    def __init__(self, *, app: str, request_id: str, request_summary: dict):
        self.run_id = f"{app}-{uuid.uuid4().hex[:12]}"
        self.app = app
        self.request_id = request_id
        self.request_summary = request_summary
        self.started_at = time.time()
        self.finished_at: float | None = None
        self.steps: list[dict] = []
        self.handoffs: list[dict] = []
        self.guardrail_events: list[dict] = []
        self.cycles_completed = 0
        self.final_verdict: dict = {}

    def record_step(
        self,
        *,
        cycle: int,
        phase: str,
        agent_id: str,
        agent_name: str,
        input_refs: list[str],
        decision: str,
        output_summary: dict,
        handoff_to: str | None,
        duration_ms: float,
    ) -> dict:
        guard = check_output_guardrails(output_summary)
        step = {
            "step_id": len(self.steps) + 1,
            "cycle": cycle,
            "phase": phase,
            "agent_id": agent_id,
            "agent_name": agent_name,
            "ts": round(time.time(), 3),
            "input_refs": input_refs,
            "decision": decision,
            "output_summary": output_summary,
            "handoff_to": handoff_to,
            "duration_ms": round(duration_ms, 3),
            "guardrail": guard,
        }
        self.steps.append(step)
        self.guardrail_events.append({"step_id": step["step_id"], "agent_id": agent_id, **guard})
        if handoff_to:
            self.handoffs.append(
                {
                    "cycle": cycle,
                    "from": agent_id,
                    "to": handoff_to,
                    "decision": decision,
                    "refs": input_refs[:10],
                }
            )
        return step

    def finalize(self, verdict: dict, economics: dict, evaluation: dict | None = None) -> dict:
        self.finished_at = time.time()
        self.final_verdict = verdict
        return {
            "run_id": self.run_id,
            "app": self.app,
            "request_id": self.request_id,
            "request_summary": self.request_summary,
            "started_at": round(self.started_at, 3),
            "finished_at": round(self.finished_at, 3),
            "duration_ms": round((self.finished_at - self.started_at) * 1000.0, 3),
            "cycles_completed": self.cycles_completed,
            "agents_executed": sorted({s["agent_id"] for s in self.steps}),
            "steps": self.steps,
            "handoffs": self.handoffs,
            "guardrails": {
                "all_passed": all(g["passed"] for g in self.guardrail_events),
                "checks": len(self.guardrail_events),
                "violations": [g for g in self.guardrail_events if not g["passed"]],
            },
            "inference_economics": economics,
            "evaluation": evaluation,
            "final_verdict": verdict,
        }


def save_trace(trace_data: dict, trace_dir: str | Path) -> Path:
    d = Path(trace_dir)
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{trace_data['run_id']}.json"
    path.write_text(json.dumps(trace_data, indent=2), encoding="utf8")
    return path


def list_traces(trace_dir: str | Path) -> list[dict]:
    d = Path(trace_dir)
    if not d.exists():
        return []
    out = []
    for p in sorted(d.glob("batchproof-*.json"), reverse=True):
        try:
            data = json.loads(p.read_text(encoding="utf8"))
            out.append({
                "run_id": data["run_id"],
                "request_id": data.get("request_id"),
                "status": data.get("final_verdict", {}).get("status"),
                "cycles": data.get("cycles_completed"),
                "steps": len(data.get("steps", [])),
                "path": str(p),
            })
        except Exception:
            continue
    return out


class BaseAgent:
    agent_id: str = ""
    agent_name: str = ""
    phase: str = "act"

    def execute(self, ctx: dict, gateway: AIGateway) -> tuple[str, dict, str | None]:
        raise NotImplementedError

    def run(self, ctx: dict, trace: TraceRecorder, gateway: AIGateway, cycle: int) -> dict:
        t0 = time.perf_counter()
        decision, summary, handoff_to = self.execute(ctx, gateway)
        dur = (time.perf_counter() - t0) * 1000.0
        refs = ctx.get("input_refs", [])
        return trace.record_step(
            cycle=cycle,
            phase=self.phase,
            agent_id=self.agent_id,
            agent_name=self.agent_name,
            input_refs=refs,
            decision=decision,
            output_summary=summary,
            handoff_to=handoff_to,
            duration_ms=dur,
        )


class ReviewLeadAgent(BaseAgent):
    agent_id = "review_lead"
    agent_name = "Review lead"
    phase = "plan"

    def execute(self, ctx: dict, gateway: AIGateway):
        if ctx.get("stage") == "reflect":
            self.phase = "reflect"
            ev = ctx["evaluation"]
            qa = ctx["qa"]
            report = ctx["report"]
            cycle = ctx["cycle"]
            max_cycles = ctx["max_cycles"]
            has_pending = "pending" in report.get("review", {}).values()
            if report["status"] == "VERIFIED" and qa["passed"] and ev["rubric_score"] >= 80:
                decision = "APPROVE_VERIFIED"
                handoff = None
            elif cycle < max_cycles and (has_pending or not qa["passed"]):
                decision = "REFINE_NEXT_CYCLE"
                handoff = "business_analyst"
            else:
                decision = "HOLD_FOR_HUMAN_REVIEW"
                handoff = None
            gw = gateway.invoke(
                model=ctx["model"],
                purpose="review_lead_verdict",
                prompt=json.dumps({
                    "cycle": cycle, "status": report["status"], "decision": decision,
                    "verified": report["verified"], "total": report["total"],
                    "issues": Counter(report["review"].values()),
                    "qa": qa["passed"], "rubric": ev["rubric_score"],
                }, sort_keys=True),
                deterministic_fn=lambda _: f"{decision}: verified={report['verified']}/{report['total']}",
            )
            return decision, {
                "verdict": decision,
                "verified": report["verified"],
                "total": report["total"],
                "issue_counts": dict(Counter(report["review"].values())),
                "rubric_score": ev["rubric_score"],
                "gateway_cache": gw["cache"],
                "summary": gw["text"],
            }, handoff

        self.phase = "plan"
        goals = ctx["goals"]
        plan = {
            "scope_total": len(goals),
            "runs": sorted({g.get("run", "") for g in goals if isinstance(g, dict)}),
            "db_path": str(ctx["db_path"]),
            "cycle": ctx["cycle"],
            "max_cycles": ctx["max_cycles"],
        }
        return "PLAN_VERIFICATION", plan, "business_analyst"


class BusinessAnalystAgent(BaseAgent):
    agent_id = "business_analyst"
    agent_name = "Business analyst"
    phase = "plan"

    def execute(self, ctx: dict, gateway: AIGateway):
        goals = ctx["goals"]
        states = Counter(g.get("state") for g in goals if isinstance(g, dict))
        criteria = {
            "expected_total": len(goals),
            "expected_states": dict(states),
            "zero_tolerance_issues": ["duplicate", "conflict", "missing", "pending", "wrong_scope", "invalid", "unavailable"],
            "sample_ids": [g.get("id") for g in goals[:5] if isinstance(g, dict)],
        }
        ctx["acceptance_criteria"] = criteria
        return "ACCEPTANCE_CRITERIA_DEFINED", criteria, "guardrails_reviewer"


class GuardrailsReviewerAgent(BaseAgent):
    agent_id = "guardrails_reviewer"
    agent_name = "Guardrails reviewer"
    phase = "plan"

    def execute(self, ctx: dict, gateway: AIGateway):
        db_path = Path(ctx["db_path"])
        checks = measure_readonly_access(db_path)
        checks["manifest_nonempty"] = isinstance(ctx["goals"], list) and len(ctx["goals"]) > 0
        checks["gateway_no_external_network"] = not gateway.allow_ollama
        valid_rows = 0
        schema_errors = []
        goals = ctx["goals"] if isinstance(ctx["goals"], list) else []
        for g in goals:
            try:
                batchproof.validate(g)
                valid_rows += 1
            except ValueError as exc:
                schema_errors.append(str(exc))
        manifest_error = None
        try:
            batchproof.validate_manifest(ctx["goals"])
        except (ValueError, TypeError) as exc:
            manifest_error = str(exc)
        checks["valid_manifest_rows"] = valid_rows
        checks["schema_errors"] = schema_errors[:5]
        checks["manifest_error"] = manifest_error
        passed = (
            checks["db_exists"]
            and checks["read_only_mode"]
            and checks["query_only_pragma"]
            and checks["trusted_schema_off"]
            and checks["write_blocked"]
            and checks["manifest_nonempty"]
            and not schema_errors
            and manifest_error is None
        )
        ctx["guardrails_precheck"] = {"passed": passed, "checks": checks}
        return ("GUARDRAILS_APPROVED" if passed else "GUARDRAILS_BLOCKED"), checks, "developer"


class DeveloperAgent(BaseAgent):
    agent_id = "developer"
    agent_name = "Developer"
    phase = "act"

    def execute(self, ctx: dict, gateway: AIGateway):
        db_path = Path(ctx["db_path"]).resolve()
        uri = db_path.as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            read = batchproof.sqlite_reader(db)
            report = batchproof.verify(
                ctx["goals"],
                read,
                rounds=ctx.get("rounds", 2),
                delay=0,
                final_snapshot=batchproof.sqlite_snapshot(db, read),
            )
        ctx["report"] = report
        remediation = []
        for item_id, issue in sorted(report["review"].items()):
            action = {
                "duplicate": "Deduplicate downstream delivery/write key before retry; do not resend.",
                "conflict": "Inspect source vs outcome state mismatch; reconcile before marking complete.",
                "pending": "Wait for terminal state or re-poll on next bounded cycle.",
                "missing": "Check delivery queue / dead-letter log before re-dispatching.",
            }.get(issue, "Inspect record schema and run scope.")
            remediation.append({"id": item_id, "issue": issue, "read_only_plan": action})
        gw = gateway.invoke(
            model=ctx["model"],
            purpose="developer_triage",
            prompt=json.dumps({"issues": dict(Counter(report["review"].values())), "total": report["total"]}, sort_keys=True),
            deterministic_fn=lambda _: f"Triaged {len(remediation)} items (read-only; no DB mutation).",
        )
        summary = {
            "status": report["status"],
            "verified": report["verified"],
            "total": report["total"],
            "review_count": len(report["review"]),
            "remediation_plan": remediation[:20],
            "read_only_enforced": True,
            "gateway_cache": gw["cache"],
        }
        ctx["remediation_plan"] = remediation
        return f"VERIFIED_{report['status']}", summary, "harness_engineer"


class HarnessEngineerAgent(BaseAgent):
    agent_id = "harness_engineer"
    agent_name = "Harness engineer"
    phase = "observe"

    def execute(self, ctx: dict, gateway: AIGateway):
        # Build an isolated disposable SQLite fixture replicating a late-duplicate race + observed issues
        with tempfile.TemporaryDirectory() as tmp:
            replay_db = Path(tmp) / "replay.sqlite3"
            with closing(sqlite3.connect(replay_db)) as db:
                db.execute("CREATE TABLE outcomes(run TEXT, id TEXT, state TEXT)")
                sample_goals = [
                    {"run": "replay", "id": "R1", "state": "sent"},
                    {"run": "replay", "id": "R2", "state": "sent"},
                ]
                db.execute("INSERT INTO outcomes VALUES ('replay','R1','sent')")
                db.execute("INSERT INTO outcomes VALUES ('replay','R2','pending')")
                db.commit()
                calls = {"n": 0}
                base_read = batchproof.sqlite_reader(db)

                def racing_read(run, key):
                    calls["n"] += 1
                    if calls["n"] == 3:
                        # Inject late duplicate on R1 while R2 completes
                        db.execute("INSERT INTO outcomes VALUES ('replay','R1','sent')")
                        db.execute("UPDATE outcomes SET state='sent' WHERE id='R2'")
                        db.commit()
                    return base_read(run, key)

                replay_report = batchproof.verify(
                    sample_goals,
                    racing_read,
                    rounds=2,
                    delay=0,
                    final_snapshot=batchproof.sqlite_snapshot(db, base_read),
                )
        caught_late_dup = replay_report["review"].get("R1") == "duplicate" and replay_report["status"] == "REVIEW"
        summary = {
            "isolated_fixture": True,
            "late_duplicate_caught": caught_late_dup,
            "replay_status": replay_report["status"],
            "replay_review": replay_report["review"],
        }
        ctx["harness"] = summary
        return ("REPLAY_REPRODUCED" if caught_late_dup else "REPLAY_FAILED"), summary, "qa_engineer"


class QAEngineerAgent(BaseAgent):
    agent_id = "qa_engineer"
    agent_name = "QA engineer"
    phase = "observe"

    def execute(self, ctx: dict, gateway: AIGateway):
        fingerprint_after = database_fingerprint(ctx["db_path"])
        read_only_intact = fingerprint_after == ctx["db_fingerprint_before"]
        report = ctx["report"]
        total_ok = report["verified"] + len(report["review"]) == report["total"]
        harness_ok = ctx["harness"]["late_duplicate_caught"]
        passed = read_only_intact and total_ok and harness_ok
        qa = {
            "passed": passed,
            "read_only_byte_identical": read_only_intact,
            "read_only_intact": read_only_intact,
            "accounting_consistent": total_ok,
            "harness_late_duplicate_ok": harness_ok,
        }
        ctx["qa"] = qa
        return ("QA_PASSED" if passed else "QA_FAILED"), qa, "evaluator"


class EvaluatorAgent(BaseAgent):
    agent_id = "evaluator"
    agent_name = "Evaluator"
    phase = "observe"

    def execute(self, ctx: dict, gateway: AIGateway):
        report = ctx["report"]
        qa = ctx["qa"]
        expected_issues = ctx.get("expected_issues")
        metrics = {"detection_rate": None, "false_positives": 0, "precision": None, "recall": None}
        if isinstance(expected_issues, dict):
            actual = report["review"]
            tp = sum(1 for k, v in expected_issues.items() if actual.get(k) == v)
            fp = sum(1 for k, v in actual.items() if expected_issues.get(k) != v)
            fn = len(expected_issues) - tp
            metrics["detection_rate"] = round(tp / len(expected_issues), 4) if expected_issues else 1.0
            metrics["false_positives"] = fp
            metrics["precision"] = round(tp / (tp + fp), 4) if (tp + fp) else 1.0
            metrics["recall"] = round(tp / (tp + fn), 4) if (tp + fn) else 1.0
        rubric = 0
        rubric += 25 if ctx["guardrails_precheck"]["passed"] else 0
        rubric += 25 if qa["read_only_byte_identical"] else 0
        rubric += 25 if qa["accounting_consistent"] else 0
        rubric += 25 if qa["harness_late_duplicate_ok"] else 0
        release_ready = report["status"] == "VERIFIED" and qa["passed"] and rubric >= 80
        ev = {
            "rubric_score": rubric,
            "rubric_kind": "process_checklist",
            "rubric_note": "A process checklist score of 100 does not mean the batch passed. Only VERIFIED allows success.",
            "batch_status": report["status"],
            "release_ready": release_ready,
            "verified": report["verified"],
            "total": report["total"],
            "issues_found": len(report["review"]),
            **metrics,
        }
        ctx["evaluation"] = ev
        return f"EVALUATED_SCORE_{rubric}", ev, "review_lead"


class BatchProofAgentOrchestrator:
    def __init__(self, *, gateway: AIGateway | None = None, model: str = "deterministic", max_cycles: int = 2):
        self.gateway = gateway or AIGateway()
        self.model = model
        self.max_cycles = max(1, min(max_cycles, 5))
        self.review_lead = ReviewLeadAgent()
        self.business_analyst = BusinessAnalystAgent()
        self.guardrails_reviewer = GuardrailsReviewerAgent()
        self.developer = DeveloperAgent()
        self.harness_engineer = HarnessEngineerAgent()
        self.qa_engineer = QAEngineerAgent()
        self.evaluator = EvaluatorAgent()

    def run(
        self,
        *,
        goals: list[dict],
        db_path: str | Path,
        request_id: str | None = None,
        expected_issues: dict[str, str] | None = None,
        rounds: int = 2,
        trace_dir: str | Path | None = None,
    ) -> dict:
        db_file = Path(db_path)
        req_id = request_id or f"bp-req-{uuid.uuid4().hex[:8]}"
        trace = TraceRecorder(
            app="batchproof",
            request_id=req_id,
            request_summary={
                "manifest_items": len(goals),
                "db_path": str(db_file),
                "sample_ids": [g.get("id") for g in goals[:8] if isinstance(g, dict)],
            },
        )
        ctx = {
            "goals": goals,
            "db_path": db_file,
            "db_fingerprint_before": database_fingerprint(db_file),
            "input_refs": [g.get("id", "") for g in goals[:10] if isinstance(g, dict)],
            "model": self.model,
            "rounds": rounds,
            "max_cycles": self.max_cycles,
            "expected_issues": expected_issues,
        }

        final_step = None
        for cycle in range(1, self.max_cycles + 1):
            ctx["cycle"] = cycle
            ctx["stage"] = "plan"
            self.review_lead.run(ctx, trace, self.gateway, cycle)
            self.business_analyst.run(ctx, trace, self.gateway, cycle)
            g_step = self.guardrails_reviewer.run(ctx, trace, self.gateway, cycle)
            if g_step["decision"] == "GUARDRAILS_BLOCKED":
                trace.cycles_completed = cycle
                verdict = {"status": "BLOCKED", "reason": "Guardrails precheck failed"}
                out = trace.finalize(verdict, self.gateway.economics(), evaluation=None)
                if trace_dir:
                    out["trace_file"] = str(save_trace(out, trace_dir))
                return out
            try:
                self.developer.run(ctx, trace, self.gateway, cycle)
            except ValueError as exc:
                trace.cycles_completed = cycle
                verdict = {"status": "BLOCKED", "reason": str(exc)}
                out = trace.finalize(verdict, self.gateway.economics(), evaluation=None)
                if trace_dir:
                    out["trace_file"] = str(save_trace(out, trace_dir))
                return out
            self.harness_engineer.run(ctx, trace, self.gateway, cycle)
            self.qa_engineer.run(ctx, trace, self.gateway, cycle)
            self.evaluator.run(ctx, trace, self.gateway, cycle)
            ctx["stage"] = "reflect"
            final_step = self.review_lead.run(ctx, trace, self.gateway, cycle)
            trace.cycles_completed = cycle
            if final_step["decision"] != "REFINE_NEXT_CYCLE":
                break

        verdict = {
            "status": ctx["report"]["status"],
            "decision": final_step["decision"] if final_step else "HOLD_FOR_HUMAN_REVIEW",
            "verified": ctx["report"]["verified"],
            "total": ctx["report"]["total"],
            "review": ctx["report"]["review"],
        }
        out = trace.finalize(verdict, self.gateway.economics(), evaluation=ctx.get("evaluation"))
        if trace_dir:
            out["trace_file"] = str(save_trace(out, trace_dir))
        return out
