"""Independent sealed-split gate for promoting an optimized policy to deployment."""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from bench.compare import MUST_MATCH, HELDOUT_ENV
from bench.tasks.catalog import list_tasks_for_split
from evolve.acceptance import AcceptanceParams
from evolve.efficiency import EFFICIENCY, comparable_execution, paired_efficiency
from evolve.objective_config import load_objective
from evolve.results import EvaluationResult, load_run_dir

MATCH_FIELDS = (*MUST_MATCH, "seed", "repeat", "workers", "platform", "python",
                "execution_backend", "execution_image", "execution_mode",
                "isolation_enforced", "promotion_eligible")
MIN_REPEATS = 3


class PromotionEvidenceError(ValueError):
    """A candidate and incumbent lack a fair, complete promotion comparison."""


def decide_promotion(baseline: EvaluationResult, candidate: EvaluationResult,
                     baseline_meta: dict[str, Any], candidate_meta: dict[str, Any],
                     expected_tasks: tuple[str, ...], params: AcceptanceParams = AcceptanceParams()) -> dict[str, Any]:
    """Approve only a full held-out gain with no loss on previously passing tasks."""
    for label, result, meta in (("incumbent", baseline, baseline_meta),
                                ("candidate", candidate, candidate_meta)):
        if (meta.get("execution_mode") != "isolated_docker"
                or meta.get("isolation_enforced") is not True
                or meta.get("promotion_eligible") is not True):
            raise PromotionEvidenceError(f"{label} evidence is not explicitly eligible isolated evaluation")
        if not result.complete or result.partial:
            raise PromotionEvidenceError(f"{label} evidence is incomplete or partial")
        if result.split != "heldout" or meta.get("split") != "heldout":
            raise PromotionEvidenceError(f"{label} evidence must use the heldout split")
        if meta.get("mock") is not False:
            raise PromotionEvidenceError(f"{label} evidence must come from a live model run")
        if tuple(sorted(result.task_ids)) != tuple(sorted(expected_tasks)):
            raise PromotionEvidenceError(f"{label} did not cover the complete sealed task set")
        if meta.get("partial") is not False:
            raise PromotionEvidenceError(f"{label} summary must explicitly record a full run")

    for field in MATCH_FIELDS:
        if field not in baseline_meta or field not in candidate_meta:
            raise PromotionEvidenceError(f"evaluation setting is missing: {field}")
        if baseline_meta.get(field) != candidate_meta.get(field):
            raise PromotionEvidenceError(f"evaluation settings differ: {field}")
    repeats = baseline.repeats()
    if repeats < MIN_REPEATS or candidate.repeats() != repeats:
        raise PromotionEvidenceError(f"promotion requires at least {MIN_REPEATS} matching repeats")
    expected_runs = {(task, repeat) for task in expected_tasks for repeat in range(1, repeats + 1)}
    if ({run.key for run in baseline.runs} != expected_runs
            or {run.key for run in candidate.runs} != expected_runs):
        raise PromotionEvidenceError("promotion reports do not cover the same task/repeat matrix")
    infra = {"incumbent": len(baseline.infra_runs), "candidate": len(candidate.infra_runs)}
    if (baseline_meta.get("error_or_timeout") != infra["incumbent"]
            or candidate_meta.get("error_or_timeout") != infra["candidate"]):
        raise PromotionEvidenceError("summary infrastructure counts do not match task reports")
    if baseline_meta.get("candidate_hash") == candidate_meta.get("candidate_hash"):
        raise PromotionEvidenceError("incumbent and candidate policy hashes are identical")

    needed = repeats // 2 + 1
    before, after = baseline.passes_by_task(), candidate.passes_by_task()
    regressions = sorted(task for task, passed in before.items()
                         if passed >= needed and after.get(task, 0) < needed)
    delta = candidate.total_passes - baseline.total_passes
    approved = not any(infra.values()) and not regressions and delta > 0
    efficiency = None
    if any(infra.values()):
        reason = "rejected_infrastructure"
    elif regressions:
        reason = "rejected_regression"
    elif delta == 0 and params.objective == EFFICIENCY:
        efficiency = _promotion_efficiency(baseline, candidate, params)
        approved = bool(efficiency and efficiency.reduction_percent > params.minimum_reduction_percent
                        and efficiency.consistently_exceeds(params.minimum_reduction_percent))
        reason = "approved_efficiency" if approved else "rejected_no_verified_efficiency_gain"
    elif delta <= 0:
        reason = "rejected_no_strict_gain"
    else:
        reason = "approved_improved"
    return {
        "approved": approved,
        "decision": reason,
        "split": "heldout",
        "repeats": repeats,
        "minimum_repeats": MIN_REPEATS,
        "baseline_passes": baseline.total_passes,
        "candidate_passes": candidate.total_passes,
        "delta_passes": delta,
        "previously_passing_regressions": regressions,
        "error_or_timeout": infra,
        "baseline_candidate_hash": baseline_meta.get("candidate_hash"),
        "candidate_hash": candidate_meta.get("candidate_hash"),
        "task_ids": list(expected_tasks),
        **({"efficiency": asdict(efficiency)} if efficiency else {}),
    }


def _promotion_efficiency(baseline, candidate, params):
    if baseline.repeats() < params.evaluation_repeats or not comparable_execution(baseline, candidate):
        return None
    # The sealed suite is independent of development. Every case is mandatory for
    # efficiency-only promotion, including any that the incumbent did not pass.
    if not all(run.passed for run in candidate.runs):
        return None
    return paired_efficiency(baseline, candidate, params.primary_metric)


def _load_evidence(path: Path) -> tuple[EvaluationResult, dict[str, Any]]:
    summary_path = path / "summary.json"
    if not summary_path.is_file():
        raise PromotionEvidenceError(f"{summary_path}: summary.json missing")
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    if not isinstance(summary, dict) or not summary.get("finished_at"):
        raise PromotionEvidenceError(f"{summary_path}: run is not complete")
    return load_run_dir(path), summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("incumbent", type=Path, help="complete incumbent held-out run")
    parser.add_argument("candidate", type=Path, help="complete candidate held-out run")
    parser.add_argument("--out", type=Path, help="write the promotion decision JSON here")
    parser.add_argument("--objective-config", type=Path, help="frozen AVO objective YAML")
    args = parser.parse_args(argv)
    if os.environ.get(HELDOUT_ENV) != "1":
        parser.error(f"sealed promotion requires {HELDOUT_ENV}=1")
    try:
        tasks = tuple(task.task_id for task in list_tasks_for_split("heldout"))
        before, before_meta = _load_evidence(args.incumbent)
        after, after_meta = _load_evidence(args.candidate)
        decision = decide_promotion(before, after, before_meta, after_meta, tasks,
                                    load_objective(args.objective_config))
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    out = args.out or args.candidate / "promotion.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(decision, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(decision, indent=2))
    return 0 if decision["approved"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
