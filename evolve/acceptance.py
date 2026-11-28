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

from evolve.results import EvaluationResult, ResultsError


class IncomparableResults(ValueError):
    """Parent and candidate cannot be compared fairly, or the parent itself is unusable."""


@dataclass(frozen=True)
class AcceptanceParams:
    min_gain_tasks: float = 1.0  # T: tasks per repeat the candidate must gain
    exempt_tasks: frozenset[str] = frozenset()  # fixed before evolution; never edited after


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
    params: AcceptanceParams = AcceptanceParams(),  # noqa: B008 - frozen dataclass default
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

    if lost:
        reason = "rejected_regression: " + ", ".join(lost)
    elif delta >= need:
        reason = "accepted_improved"
    elif delta == 0:
        reason = "rejected_tie"
    else:
        reason = "rejected_insufficient_gain"

    return Decision(
        accepted=reason == "accepted_improved",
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
    )