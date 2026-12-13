"""The accept/reject decision (B2), following docs/team-b/acceptance_policy.md.

Main metric: ``total`` = passed task runs on the train split over R repeats, compared as
integers. Errors and timeouts count as failures for parent and candidate alike.

What counts against a candidate (agreed with B1): outcome ``failed`` and outcome ``timeout``.
Any outcome ``error`` is rerun once (by the loop) and, if it remains, the candidate is recorded
as crashed and NOT judged: errors include provider problems (rate limit, outage, auth) that carry
the [hermes] prefix, so they say nothing about the policy.

Order of checks: partial runs are refused; incomplete run or any remaining error -> crashed; any
regression -> rejected; then the improvement threshold. Ties and small gains are rejected.
Secondary metrics never rescue a rejected candidate. Held-out results are never used here.

Standard library only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from evolve.efficiency import (CORRECTNESS, EFFICIENCY, METRICS, EfficiencyComparison,
                               comparable_execution, paired_efficiency)
from evolve.results import EvaluationResult, ResultsError


class IncomparableResults(ValueError):
    """Parent and candidate cannot be compared fairly, or the parent itself is unusable."""


@dataclass(frozen=True)
class AcceptanceParams:
    min_gain_tasks: float = 1.0  # T: tasks per repeat the candidate must gain
    exempt_tasks: frozenset[str] = frozenset()  # fixed before evolution; never edited after
    objective: str = CORRECTNESS
    primary_metric: str = "total_execution_tokens"
    minimum_reduction_percent: float = 10.0
    evaluation_repeats: int = 3
    mandatory_tasks: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if self.objective not in (CORRECTNESS, EFFICIENCY) or self.primary_metric not in METRICS:
            raise ValueError("unknown optimization objective or primary metric")
        if (not 0 <= self.minimum_reduction_percent < 100
                or type(self.evaluation_repeats) is not int or self.evaluation_repeats < 3):
            raise ValueError("efficiency requires at least three repeats and a reduction threshold in [0, 100)")


@dataclass(frozen=True)
class Decision:
    accepted: bool
    evaluation_status: str  # "completed" or "crashed"
    decision_reason: str
    parent_total: int
    candidate_total: int
    delta: int
    required_gain: int
    regressions: tuple[str, ...]
    errors: int  # task runs with outcome error left after the rerun
    timeouts: int  # task runs with outcome timeout (these count as failures)
    score: float | None  # all-task train pass rate; None when crashed
    efficiency: EfficiencyComparison | None = None


def majority(repeats: int) -> int:
    """Passes needed for a task to have PASS status (for 3 repeats: 2)."""
    return repeats // 2 + 1


def required_gain(min_gain_tasks: float, repeats: int) -> int:
    """Extra passed task runs needed, as an integer (at least 1)."""
    return max(1, math.ceil(round(min_gain_tasks * repeats, 9)))


def threshold_from_baseline_spread(std_tasks: float | None) -> float:
    """T = max(1, 2 * s), where s is the baseline's std of tasks passed per repeat."""
    if std_tasks is None or std_tasks < 0:
        return 1.0
    return max(1.0, 2.0 * std_tasks)


def find_regressions(
    parent: EvaluationResult,
    candidate: EvaluationResult,
    exempt: frozenset[str] = frozenset(),
) -> tuple[str, ...]:
    """Tasks with PASS status for the parent that do not have it for the candidate."""
    repeats = parent.repeats()
    needed = majority(repeats)
    before, after = parent.passes_by_task(), candidate.passes_by_task()
    lost = [
        task_id
        for task_id, passes in before.items()
        if task_id not in exempt and passes >= needed and after.get(task_id, 0) < needed
    ]
    return tuple(sorted(lost))


def _check_parent(parent: EvaluationResult) -> None:
    if not parent.complete:
        raise IncomparableResults("the parent evaluation is incomplete")
    if parent.error_runs:
        raise IncomparableResults("the parent evaluation still has error outcomes")


def _check_comparable(parent: EvaluationResult, candidate: EvaluationResult) -> None:
    _check_parent(parent)
    try:
        parent_repeats = parent.repeats()
        candidate_repeats = candidate.repeats()
    except ResultsError as error:
        raise IncomparableResults(str(error)) from error
    if parent_repeats != candidate_repeats:
        raise IncomparableResults(
            f"parent has {parent_repeats} repeats, candidate has {candidate_repeats}"
        )
    if parent.task_ids != candidate.task_ids:
        raise IncomparableResults("parent and candidate ran different tasks")


def _crashed(parent: EvaluationResult, candidate: EvaluationResult, reason: str) -> Decision:
    return Decision(
        accepted=False,
        evaluation_status="crashed",
        decision_reason=reason,
        parent_total=parent.total_passes,
        candidate_total=candidate.total_passes,
        delta=candidate.total_passes - parent.total_passes,
        required_gain=0,
        regressions=(),
        errors=len(candidate.error_runs),
        timeouts=len(candidate.timeout_runs),
        score=None,
    )


def decide(
    parent: EvaluationResult,
    candidate: EvaluationResult,
    params: AcceptanceParams = AcceptanceParams(),
) -> Decision:
    """Decide whether the candidate replaces the parent."""
    if parent.split != "train" or candidate.split != "train":
        raise IncomparableResults("only train results may be used to decide")
    if parent.partial or candidate.partial:
        raise IncomparableResults("a partial (--task-id) run cannot be used to decide")
    if not candidate.complete:
        # A run with no summary.json (killed midway, exit code 2) is no evidence, even if it
        # left no reports at all: record the candidate as crashed instead of judging it.
        _check_parent(parent)
        return _crashed(parent, candidate, "crashed_incomplete_run")
    _check_comparable(parent, candidate)
    if candidate.error_runs:
        return _crashed(parent, candidate, "crashed_infrastructure")

    repeats = parent.repeats()
    need = required_gain(params.min_gain_tasks, repeats)
    delta = candidate.total_passes - parent.total_passes
    lost = find_regressions(parent, candidate, params.exempt_tasks)
    efficiency = None

    if params.objective == EFFICIENCY:
        reason, efficiency = _efficiency_decision(parent, candidate, params, delta, need, lost)
    else:
        reason = _correctness_decision(delta, need, lost)

    return Decision(
        accepted=reason in ("accepted_improved", "accepted_efficiency"),
        evaluation_status="completed",
        decision_reason=reason,
        parent_total=parent.total_passes,
        candidate_total=candidate.total_passes,
        delta=delta,
        required_gain=need,
        regressions=lost,
        errors=0,
        timeouts=len(candidate.timeout_runs),
        score=candidate.pass_rate,
        efficiency=efficiency,
    )


def _correctness_decision(delta: int, need: int, lost: tuple[str, ...]) -> str:
    if lost:
        return "rejected_regression: " + ", ".join(lost)
    if delta >= need:
        return "accepted_improved"
    return "rejected_tie" if delta == 0 else "rejected_insufficient_gain"


def _efficiency_decision(parent, candidate, params, delta, need, lost):
    if (parent.repeats() < params.evaluation_repeats
            or not comparable_execution(parent, candidate)):
        return "rejected_incomparable_efficiency", None
    if not params.mandatory_tasks.issubset(candidate.task_ids):
        return "rejected_missing_mandatory_task", None
    if any(not run.passed for run in candidate.runs if run.task_id in params.mandatory_tasks):
        return "rejected_mandatory_failure", None
    if lost or delta != 0:
        return _correctness_decision(delta, need, lost), None
    before = {run.key: run.passed for run in parent.runs}
    if any(before[run.key] and not run.passed for run in candidate.runs):
        return "rejected_paired_regression", None
    comparison = paired_efficiency(parent, candidate, params.primary_metric)
    if comparison is None:
        return "rejected_efficiency_usage_unavailable", None
    if comparison.reduction_percent <= params.minimum_reduction_percent:
        return "rejected_insufficient_efficiency", comparison
    if not comparison.consistently_exceeds(params.minimum_reduction_percent):
        return "rejected_inconsistent_efficiency", comparison
    return "accepted_efficiency", comparison
