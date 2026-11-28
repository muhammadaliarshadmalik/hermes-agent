"""Tests for evolve.acceptance (B2): the accept/reject decision.

The worked examples A to H come from docs/team-b/acceptance_policy.md: N = 10 train tasks,
R = 3 repeats, T = 1 (so the required gain is 3 task runs). Parent: 26 of 30 task runs passed.

Run from the repo root:
    python -m uv run pytest tests/evolve/test_acceptance.py -v
"""

import pytest

from evolve.acceptance import (
    AcceptanceParams,
    IncomparableResults,
    decide,
    find_regressions,
    majority,
    required_gain,
    threshold_from_baseline_spread,
)
from evolve.results import EvaluationResult, TaskRun

TASKS = [f"task_{i:02d}" for i in range(1, 11)]


def result_from_passes(passes, repeats=3, infra=None, split="train", complete=True):
    """passes: {task_id: number of repeats passed}; infra: {(task_id, repeat): outcome}."""
    infra = infra or {}
    runs = []
    for task_id in sorted(passes):
        for repeat in range(1, repeats + 1):
            default = "passed" if repeat <= passes[task_id] else "failed"
            outcome = infra.get((task_id, repeat), default)
            runs.append(
                TaskRun(
                    task_id, repeat, outcome, outcome == "passed", 100, 3, 1.0,
                    None if outcome == "passed" else "reason",
                )
            )
    return EvaluationResult(tuple(runs), split=split, complete=complete)


def parent_passes():
    """Tasks 1 to 8 pass 3 of 3, task 9 passes 2 of 3, task 10 passes 0 of 3: 26 of 30."""
    return {**{t: 3 for t in TASKS[:8]}, "task_09": 2, "task_10": 0}


@pytest.fixture
def parent():
    result = result_from_passes(parent_passes())
    assert result.total_passes == 26
    return result


# --- helpers -----------------------------------------------------------------


@pytest.mark.parametrize(("repeats", "needed"), [(1, 1), (2, 2), (3, 2), (4, 3), (5, 3), (7, 4)])
def test_majority(repeats, needed):
    assert majority(repeats) == needed


@pytest.mark.parametrize(
    ("gain", "repeats", "expected"),
    [(1.0, 3, 3), (1.0, 1, 1), (1.5, 3, 5), (0.1, 3, 1), (1.1, 3, 4), (2.0, 4, 8), (0.0, 3, 1)],
)
def test_required_gain_is_an_integer_of_at_least_one(gain, repeats, expected):
    assert required_gain(gain, repeats) == expected


@pytest.mark.parametrize(
    ("spread", "expected"),
    [(None, 1.0), (0.0, 1.0), (0.4, 1.0), (0.5, 1.0), (0.75, 1.5), (2.0, 4.0), (-1, 1.0)],
)
def test_threshold_from_baseline_spread(spread, expected):
    assert threshold_from_baseline_spread(spread) == expected


# --- worked examples from the acceptance note --------------------------------


def test_example_a_accept(parent):
    candidate = result_from_passes({**parent_passes(), "task_10": 3})
    decision = decide(parent, candidate)
    assert decision.accepted and decision.evaluation_status == "completed"
    assert decision.decision_reason == "accepted_improved"
    assert (decision.parent_total, decision.candidate_total, decision.delta) == (26, 29, 3)
    assert decision.required_gain == 3
    assert decision.regressions == ()
    assert decision.score == pytest.approx(29 / 30)


def test_example_b_regression_even_with_a_gain(parent):
    candidate = result_from_passes({**parent_passes(), "task_10": 3, "task_04": 1})
    decision = decide(parent, candidate)
    assert not decision.accepted
    assert decision.decision_reason == "rejected_regression: task_04"
    assert decision.regressions == ("task_04",)
    assert decision.delta == 1


def test_example_c_insufficient_gain(parent):
    candidate = result_from_passes({**parent_passes(), "task_10": 1})
    decision = decide(parent, candidate)
    assert decision.decision_reason == "rejected_insufficient_gain" and decision.delta == 1


def test_example_d_tie(parent):
    decision = decide(parent, result_from_passes(parent_passes()))
    assert decision.decision_reason == "rejected_tie" and decision.delta == 0
    assert not decision.accepted


def test_example_e_any_remaining_error_means_crashed_not_judged(parent):
    infra = {("task_01", 1): "error"}  # a single error is enough
    decision = decide(parent, result_from_passes({**parent_passes(), "task_10": 3}, infra=infra))
    assert decision.evaluation_status == "crashed"
    assert decision.decision_reason == "crashed_infrastructure"
    assert not decision.accepted and decision.score is None
    assert (decision.errors, decision.timeouts) == (1, 0)


def test_example_g_losing_pass_status_is_a_regression(parent):
    candidate = result_from_passes({**parent_passes(), "task_10": 3, "task_09": 1})
    decision = decide(parent, candidate)
    assert decision.decision_reason == "rejected_regression: task_09"
    assert decision.delta == 2


def test_example_h_accept_with_a_larger_gain(parent):
    candidate = result_from_passes({**parent_passes(), "task_10": 3, "task_09": 3})
    decision = decide(parent, candidate)
    assert decision.accepted and decision.delta == 4


# --- boundaries --------------------------------------------------------------


def test_the_gain_boundary_is_exact(parent):
    just_enough = result_from_passes({**parent_passes(), "task_10": 3})
    one_short = result_from_passes({**parent_passes(), "task_10": 2})
    assert decide(parent, just_enough).accepted
    assert decide(parent, one_short).decision_reason == "rejected_insufficient_gain"


def test_a_lower_total_is_insufficient_gain_not_a_tie(parent):
    candidate = result_from_passes({**parent_passes(), "task_08": 2, "task_07": 2})
    decision = decide(parent, candidate)
    assert decision.delta == -2
    assert decision.decision_reason == "rejected_insufficient_gain"


def test_a_task_dropping_from_three_to_two_keeps_pass_status(parent):
    candidate = result_from_passes({**parent_passes(), "task_01": 2, "task_10": 3, "task_09": 3})
    decision = decide(parent, candidate)
    assert decision.regressions == ()
    assert decision.delta == 3 and decision.accepted


def test_a_task_that_only_passed_a_minority_for_the_parent_is_not_protected(parent):
    base = result_from_passes({**parent_passes(), "task_10": 1})  # 1 of 3 is not PASS
    candidate = result_from_passes({**parent_passes(), "task_10": 0, "task_08": 3})
    assert find_regressions(base, candidate) == ()


def test_timeouts_count_as_failures_and_do_not_crash_the_candidate(parent):
    slow = {(f"task_0{i}", r): "timeout" for i in (1, 2) for r in (1, 2, 3)}  # 6 timeouts
    candidate = result_from_passes({**parent_passes(), "task_10": 3}, infra=slow)
    decision = decide(parent, candidate)
    assert decision.evaluation_status == "completed"
    assert decision.timeouts == 6 and decision.errors == 0
    assert decision.candidate_total == 29 - 6
    assert decision.decision_reason.startswith("rejected_regression")  # task_01 and task_02 lost


def test_a_timeout_can_never_rescue_or_hide_a_regression(parent):
    candidate = result_from_passes(parent_passes(), infra={("task_03", 2): "timeout"})
    decision = decide(parent, candidate)
    assert decision.regressions == ()  # 2 of 3 passes still has PASS status
    assert decision.delta == -1 and decision.decision_reason == "rejected_insufficient_gain"


def test_errors_count_as_failures_in_the_total_but_the_candidate_is_not_judged(parent):
    infra = {("task_01", 1): "error"}
    decision = decide(parent, result_from_passes({**parent_passes(), "task_10": 3}, infra=infra))
    assert decision.candidate_total == 28 and decision.errors == 1
    assert decision.evaluation_status == "crashed" and decision.required_gain == 0


def test_errors_and_timeouts_together_still_crash_the_candidate(parent):
    infra = {("task_01", 1): "error", ("task_02", 1): "timeout"}
    decision = decide(parent, result_from_passes(parent_passes(), infra=infra))
    assert (decision.errors, decision.timeouts) == (1, 1)
    assert decision.decision_reason == "crashed_infrastructure"


def test_threshold_follows_the_params(parent):
    candidate = result_from_passes({**parent_passes(), "task_10": 3})  # gain 3
    assert decide(parent, candidate, AcceptanceParams(min_gain_tasks=1.0)).accepted
    harder = decide(parent, candidate, AcceptanceParams(min_gain_tasks=1.5))
    assert not harder.accepted and harder.required_gain == 5


def test_exempt_tasks_are_not_protected(parent):
    candidate = result_from_passes({**parent_passes(), "task_10": 3, "task_04": 1})
    exempt = AcceptanceParams(exempt_tasks=frozenset({"task_04"}))
    assert decide(parent, candidate, exempt).regressions == ()
    assert decide(parent, candidate, exempt).accepted is False  # gain is only 1


def test_regressions_are_listed_in_sorted_order(parent):
    candidate = result_from_passes({**parent_passes(), "task_07": 0, "task_02": 1, "task_10": 3})
    assert decide(parent, candidate).regressions == ("task_02", "task_07")


def test_regression_is_checked_before_the_gain(parent):
    candidate = result_from_passes({**parent_passes(), "task_10": 3, "task_09": 3, "task_01": 0})
    assert decide(parent, candidate).decision_reason == "rejected_regression: task_01"


def test_works_with_other_repeat_counts():
    base = result_from_passes({"a": 1, "b": 0}, repeats=1)
    better = result_from_passes({"a": 1, "b": 1}, repeats=1)
    assert decide(base, better).accepted
    four = result_from_passes({"a": 4, "b": 1}, repeats=4)
    assert find_regressions(four, result_from_passes({"a": 2, "b": 1}, repeats=4)) == ("a",)
    assert find_regressions(four, result_from_passes({"a": 3, "b": 1}, repeats=4)) == ()


# --- results that cannot be compared -----------------------------------------


def test_an_incomplete_candidate_run_is_crashed(parent):
    candidate = result_from_passes(parent_passes(), complete=False)
    decision = decide(parent, candidate)
    assert decision.evaluation_status == "crashed"
    assert decision.decision_reason == "crashed_incomplete_run"
    assert decision.score is None


def test_an_incomplete_candidate_with_no_reports_at_all_is_crashed_not_an_error(parent):
    decision = decide(parent, EvaluationResult((), complete=False))
    assert decision.evaluation_status == "crashed"
    assert decision.decision_reason == "crashed_incomplete_run"
    assert decision.candidate_total == 0 and decision.errors == 0 and decision.score is None


def test_an_incomplete_held_out_candidate_is_still_refused(parent):
    with pytest.raises(IncomparableResults):
        decide(parent, EvaluationResult((), split="heldout", complete=False))


def test_an_incomplete_parent_is_an_error(parent):
    bad_parent = result_from_passes(parent_passes(), complete=False)
    with pytest.raises(IncomparableResults):
        decide(bad_parent, result_from_passes(parent_passes()))
    with pytest.raises(IncomparableResults):
        decide(bad_parent, result_from_passes(parent_passes(), complete=False))


def test_a_parent_with_error_outcomes_is_an_error():
    shaky = result_from_passes(parent_passes(), infra={("task_01", 1): "error"})
    with pytest.raises(IncomparableResults):
        decide(shaky, result_from_passes(parent_passes()))


def test_a_parent_with_timeouts_is_fine_because_timeouts_are_ordinary_failures():
    slow_parent = result_from_passes(parent_passes(), infra={("task_10", 1): "timeout"})
    assert decide(slow_parent, result_from_passes(parent_passes())).evaluation_status == "completed"


def test_partial_runs_are_never_evidence(parent):
    partial = EvaluationResult(parent.runs, partial=True)
    with pytest.raises(IncomparableResults):
        decide(parent, partial)
    with pytest.raises(IncomparableResults):
        decide(partial, result_from_passes(parent_passes()))


def test_held_out_results_are_never_used(parent):
    held = result_from_passes(parent_passes(), split="heldout")
    with pytest.raises(IncomparableResults):
        decide(parent, held)
    with pytest.raises(IncomparableResults):
        decide(held, result_from_passes(parent_passes()))


def test_different_repeat_counts_or_task_sets_are_refused(parent):
    with pytest.raises(IncomparableResults):
        decide(parent, result_from_passes(parent_passes(), repeats=2))
    with pytest.raises(IncomparableResults):
        decide(parent, result_from_passes({**parent_passes(), "task_11": 3}))
    fewer = {k: v for k, v in parent_passes().items() if k != "task_10"}
    with pytest.raises(IncomparableResults):
        decide(parent, result_from_passes(fewer))


def test_uneven_repeats_inside_a_result_are_refused(parent):
    runs = list(result_from_passes(parent_passes()).runs)
    uneven = EvaluationResult(tuple(runs[:-1]))
    with pytest.raises(IncomparableResults):
        decide(parent, uneven)


def test_decisions_never_change_their_inputs(parent):
    candidate = result_from_passes({**parent_passes(), "task_10": 3})
    before = (parent.runs, candidate.runs)
    decide(parent, candidate)
    assert (parent.runs, candidate.runs) == before