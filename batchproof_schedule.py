"""Optional daily schedule for BatchProof runtime agents. Off unless the user enables it."""
from __future__ import annotations

import json
from pathlib import Path

import batchproof
from batchproof_agents import BatchProofAgentOrchestrator

DEFAULT_MAX_CYCLES = 2
HARD_CAP_CYCLES = 5

# Measured on 1,000 tau-bench retail orders. Token counts are character estimates
# on the deterministic route: max(1, (len(text)+3)//4). Not model-reported usage.
DAILY_TOKEN_USAGE = {
    "orders": 1000,
    "dataset": "sierra-research/tau-bench retail orders",
    "route": "deterministic",
    "token_method": "character estimates, max(1, (len(text)+3)//4)",
    "model_reported_usage": False,
    "schedule_optional": True,
    "schedule_default": "off",
    "batchproof": {
        "gateway_calls": 4,
        "cache_hits": 1,
        "cache_misses": 3,
        "estimated_input_tokens": 91,
        "estimated_output_tokens": 31,
        "estimated_cost_usd": 0,
    },
    "openbusinessguard": {
        "gateway_calls": 4,
        "cache_hits": 2,
        "cache_misses": 2,
        "estimated_input_tokens": 94,
        "estimated_output_tokens": 42,
        "estimated_cost_usd": 0,
    },
    "combined_estimated_tokens": 258,
    "combined_estimated_cost_usd": 0,
}


def default_schedule() -> dict:
    return {
        "enabled": False,
        "interval": "daily",
        "max_cycles": DEFAULT_MAX_CYCLES,
        "read_only": True,
        "network_calls": False,
    }


def _clamp_cycles(max_cycles: int) -> int:
    return max(1, min(int(max_cycles), HARD_CAP_CYCLES))


def load_schedule(path: str | Path | None) -> dict:
    cfg = default_schedule()
    if path is None:
        return cfg
    file = Path(path)
    if not file.exists():
        return cfg
    raw = json.loads(file.read_text(encoding="utf8"))
    if not isinstance(raw, dict):
        return cfg
    cfg["enabled"] = raw.get("enabled") is True
    cfg["interval"] = "daily"
    cfg["max_cycles"] = _clamp_cycles(raw.get("max_cycles", DEFAULT_MAX_CYCLES))
    return cfg


def save_schedule(path: str | Path, cfg: dict) -> dict:
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    stored = {
        "enabled": cfg.get("enabled") is True,
        "interval": "daily",
        "max_cycles": _clamp_cycles(cfg.get("max_cycles", DEFAULT_MAX_CYCLES)),
        "read_only": True,
        "network_calls": False,
    }
    file.write_text(json.dumps(stored, indent=2) + "\n", encoding="utf8")
    return stored


def enable_daily_schedule(path: str | Path, *, max_cycles: int = DEFAULT_MAX_CYCLES) -> dict:
    cfg = default_schedule()
    cfg["enabled"] = True
    cfg["max_cycles"] = _clamp_cycles(max_cycles)
    return save_schedule(path, cfg)


def disable_daily_schedule(path: str | Path) -> dict:
    cfg = load_schedule(path)
    cfg["enabled"] = False
    return save_schedule(path, cfg)


def run_scheduled(
    *,
    schedule_file: str | Path,
    manifest: str | Path | None = None,
    db_path: str | Path | None = None,
    demo: bool = False,
    trace_dir: str | Path | None = None,
    request_id: str | None = None,
    demo_fixture=None,
) -> dict:
    cfg = load_schedule(schedule_file)
    if not cfg["enabled"]:
        return {
            "ran": False,
            "reason": "daily_schedule_disabled",
            "schedule": cfg,
        }
    if demo:
        if demo_fixture is None:
            raise ValueError("demo fixture is required for a scheduled demo run")
        goals, db_file, expected = demo_fixture
    elif manifest and db_path:
        goals = batchproof.loads(Path(manifest).read_text(encoding="utf8"))
        batchproof.validate_manifest(goals)
        db_file = Path(db_path)
        expected = None
    else:
        raise ValueError("scheduled run needs --demo or both --manifest and --db")

    orch = BatchProofAgentOrchestrator(max_cycles=cfg["max_cycles"])
    trace = orch.run(
        goals=goals,
        db_path=db_file,
        request_id=request_id or "bp-daily-run",
        expected_issues=expected,
        trace_dir=trace_dir,
    )
    return {
        "ran": True,
        "schedule": cfg,
        "trace": trace,
        "daily_token_usage": DAILY_TOKEN_USAGE,
    }
