"""Explicitly opt-in, non-isolated exploratory policy comparisons."""
from __future__ import annotations

import hashlib
import json
import random
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bench.runner.executor import Bundle, hash_directory, load_bundle, run_task
from bench.scorer.report import aggregate
from bench.tasks.exploratory import EXPLORATORY_TASKS


def _suite_manifest() -> dict[str, Any]:
    tasks = []
    for task in EXPLORATORY_TASKS:
        tasks.append({
            "task_id": task.task_id,
            "prompt": task.prompt,
            "files": task.files,
            "prompt_sha256": hashlib.sha256(task.prompt.encode()).hexdigest(),
            "validator_sha256": hashlib.sha256(task.check.encode()).hexdigest(),
        })
    raw = json.dumps(tasks, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return {"suite_id": "synthetic-avo-exploratory-v1", "suite_sha256": hashlib.sha256(raw).hexdigest(),
            "tasks": tasks}


def _new_directory(path: Path) -> None:
    if path.exists():
        raise FileExistsError(f"exploratory output must be a fresh directory: {path}")
    path.mkdir(parents=True)


def run_comparison(*, incumbent_path: Path, optimized_path: Path, out_root: Path,
                   repeat: int, seed: int, timeout: float, max_steps: int, model: str,
                   provider: str | None = None, temperature: float | None = None,
                   smoke_policy: str | None = None) -> dict[str, Any]:
    """Run a matched exploratory comparison; opt-in is enforced by the CLI caller."""
    if repeat < 1 or timeout <= 0 or max_steps < 1:
        raise ValueError("repeat, timeout and max_steps must be positive")
    before = load_bundle(incumbent_path)
    after = load_bundle(optimized_path)
    if before.policy_sha256 == after.policy_sha256:
        raise ValueError("incumbent and optimized policy contents are identical")
    _new_directory(out_root)
    suite = _suite_manifest()
    (out_root / "task_manifest.json").write_text(json.dumps(suite, indent=2) + "\n", encoding="utf-8")
    order: list[dict[str, Any]] = []
    if smoke_policy:
        selected = before if smoke_policy == "incumbent" else after
        selected_path = incumbent_path if smoke_policy == "incumbent" else optimized_path
        task = EXPLORATORY_TASKS[1]  # deterministic graph task with synthetic input only
        smoke = _run_smoke(selected, selected_path, out_root / "smoke", task, seed=seed,
                           timeout=timeout, max_steps=max_steps, model=model, provider=provider,
                           temperature=temperature)
        return {"smoke": smoke, "selected_policy": selected.candidate_id, "out_root": str(out_root)}

    order_rng = random.Random(seed)
    summaries: dict[str, dict[str, Any]] = {}
    runs = {"incumbent": (before, incumbent_path), "optimized": (after, optimized_path)}
    # Run matched pairs with a seeded randomized order. A fresh workspace is made by
    # run_task for every arm; no policy can inherit the other arm's output.
    for rep in range(1, repeat + 1):
        for task in EXPLORATORY_TASKS:
            arms = ["incumbent", "optimized"]
            order_rng.shuffle(arms)
            for arm in arms:
                bundle, candidate_path = runs[arm]
                run_id = f"{bundle.candidate_id}-exploratory-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S')}"
                arm_dir = out_root / arm
                if not arm_dir.exists():
                    arm_dir.mkdir()
                    (arm_dir / "trajectories").mkdir()
                report = run_task(
                    task, bundle, run_id=run_id, out_dir=arm_dir, repeat=rep, seed=seed + rep - 1,
                    timeout=timeout, max_steps=max_steps, model=model, provider=provider, mock=False,
                    temperature=temperature, execution_mode="exploratory_local",
                )
                order.append({"policy": arm, "candidate_id": bundle.candidate_id,
                              "task_id": task.task_id, "repeat": rep, "outcome": report["outcome"]})
    (out_root / "execution_order.json").write_text(json.dumps(order, indent=2) + "\n", encoding="utf-8")
    for arm, (bundle, candidate_path) in runs.items():
        arm_dir = out_root / arm
        # Reports encode repeat in the filename; group them without adding repeat
        # metadata to the stable ScoreReport v1 schema.
        from evolve.results import parse_report_name
        grouped = {rep: [] for rep in range(1, repeat + 1)}
        for path in sorted((arm_dir / "reports").glob("*.json")):
            _, rep = parse_report_name(path.name)
            grouped[rep].append(json.loads(path.read_text(encoding="utf-8")))
        summaries[arm] = _write_summary(arm_dir, bundle, candidate_path, grouped, repeat, seed,
                                        timeout, max_steps, model, provider, temperature, suite)
    comparison = _comparison(summaries["incumbent"], summaries["optimized"], order)
    (out_root / "comparison.json").write_text(json.dumps(comparison, indent=2) + "\n", encoding="utf-8")
    return {"runs": summaries, "comparison": comparison, "out_root": str(out_root)}


def _run_smoke(bundle: Bundle, candidate_path: Path, out_dir: Path, task, *, seed: int,
               timeout: float, max_steps: int, model: str, provider: str | None,
               temperature: float | None) -> dict[str, Any]:
    _new_directory(out_dir)
    (out_dir / "trajectories").mkdir()
    run_id = f"{bundle.candidate_id}-exploratory-smoke-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S')}"
    report = run_task(task, bundle, run_id=run_id, out_dir=out_dir, repeat=None, seed=seed,
                      timeout=timeout, max_steps=max_steps, model=model, provider=provider, mock=False,
                      temperature=temperature, execution_mode="exploratory_local")
    audit_path = out_dir / "audits" / f"{task.task_id}.json"
    audit = json.loads(audit_path.read_text(encoding="utf-8")) if audit_path.exists() else {}
    summary = {
        "split": "exploratory", "execution_mode": "exploratory_local", "execution_backend": "local",
        "isolation_enforced": False, "promotion_eligible": False,
        "candidate_id": bundle.candidate_id, "candidate_bundle_hash": hash_directory(candidate_path),
        "policy_sha256": bundle.policy_sha256, "model": model, "provider": provider,
        "task_id": task.task_id, "outcome": report["outcome"], "failure_reason": report["failure_reason"],
        "audit": audit, "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def _write_summary(out_dir: Path, bundle: Bundle, candidate_path: Path,
                   grouped: dict[int, list[dict[str, Any]]], repeat: int, seed: int,
                   timeout: float, max_steps: int, model: str, provider: str | None,
                   temperature: float | None, suite: dict[str, Any]) -> dict[str, Any]:
    reports_by_repeat = [grouped[index] for index in range(1, repeat + 1)]
    reports = [report for batch in reports_by_repeat for report in batch]
    audit_files = sorted((out_dir / "audits").glob("*.json"))
    audits = [json.loads(path.read_text(encoding="utf-8")) for path in audit_files]
    summary = {
        "run_id": reports[0]["run_id"] if reports else "empty",
        "candidate_id": bundle.candidate_id,
        "candidate_bundle_hash": hash_directory(candidate_path),
        "policy_sha256": bundle.policy_sha256,
        "split": "exploratory", "execution_mode": "exploratory_local", "execution_backend": "local",
        "isolation_enforced": False, "promotion_eligible": False, "mock": False,
        "model": model, "provider": provider, "temperature_requested": temperature,
        "timeout_seconds": timeout, "max_steps": max_steps, "repeat": repeat, "seed": seed,
        "python": sys.version.split()[0], "platform": sys.platform,
        "task_suite_id": suite["suite_id"], "task_suite_sha256": suite["suite_sha256"],
        "task_ids": [task.task_id for task in EXPLORATORY_TASKS],
        "scheduled_trials": len(reports),
        "actual_model_executions": sum(int(audit.get("model_api_calls", 0) > 0) for audit in audits),
        "completed_exploratory": sum(report["outcome"] in ("passed", "failed") for report in reports),
        "task_failed": sum(audit.get("trial_classification") == "task_failed" for audit in audits),
        "infrastructure_failed": sum(audit.get("trial_classification") == "infrastructure_failed" for audit in audits),
        "detected_leakage_incidents": sum(audit.get("classification") == "invalid_leakage" for audit in audits),
        "inconclusive_audits": sum(audit.get("classification") == "inconclusive_audit" for audit in audits),
        "audit_complete": False,
        "error_or_timeout": sum(report["outcome"] in ("error", "timeout") for report in reports),
        "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "partial": False,
        "aggregate": aggregate(reports_by_repeat),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def _comparison(incumbent: dict[str, Any], optimized: dict[str, Any], order: list[dict[str, Any]]) -> dict[str, Any]:
    before = incumbent["aggregate"]["per_task"]
    after = optimized["aggregate"]["per_task"]
    tasks = {task_id: {"incumbent_passes": round(before[task_id]["pass_rate"] * incumbent["repeat"]),
                       "optimized_passes": round(after[task_id]["pass_rate"] * optimized["repeat"]),
                       "difference": after[task_id]["pass_rate"] - before[task_id]["pass_rate"]}
             for task_id in before.keys() & after.keys()}
    incumbent_rate = incumbent["aggregate"]["suite"]["pass_rate"]["mean"]
    optimized_rate = optimized["aggregate"]["suite"]["pass_rate"]["mean"]
    return {
        "execution_mode": "exploratory_local", "isolation_enforced": False, "promotion_eligible": False,
        "incumbent_success_rate": incumbent_rate, "optimized_success_rate": optimized_rate,
        "absolute_difference": optimized_rate - incumbent_rate,
        "tasks_improved": [task for task, row in tasks.items() if row["difference"] > 0],
        "tasks_regressed": [task for task, row in tasks.items() if row["difference"] < 0],
        "per_task": tasks, "execution_order": order,
        "repeat_pass_rates": {
            "incumbent": incumbent["aggregate"]["suite"]["pass_rate_per_repeat"],
            "optimized": optimized["aggregate"]["suite"]["pass_rate_per_repeat"],
        },
        "failure_reasons": {
            "incumbent": {task: row["failure_reasons"] for task, row in incumbent["aggregate"]["per_task"].items()},
            "optimized": {task: row["failure_reasons"] for task, row in optimized["aggregate"]["per_task"].items()},
        },
        "interpretation": "preliminary exploratory evidence only; audits are incomplete and promotion-ineligible",
    }
