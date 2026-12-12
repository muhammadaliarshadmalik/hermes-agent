import pytest

from bench.promotion import PromotionEvidenceError, decide_promotion
from evolve.results import EvaluationResult, TaskRun


TASKS = ("heldout-a", "heldout-b")


def _result(passes, *, complete=True):
    runs = tuple(
        TaskRun(task, repeat, "passed" if passed else "failed", passed, 0, 1, 1.0,
                None if passed else "objective check failed")
        for task, outcomes in zip(TASKS, passes)
        for repeat, passed in enumerate(outcomes, start=1)
    )
    return EvaluationResult(runs, "heldout", complete)


def _meta(candidate_hash):
    return {
        "split": "heldout", "mock": False, "model": "model", "provider": "provider",
        "temperature_requested": None, "timeout_seconds": 90, "max_steps": 10,
        "pinned_commit": "commit", "task_ids": list(TASKS), "seed": 1, "repeat": 3,
        "workers": 3, "platform": "windows", "python": "3.14",
        "execution_backend": "docker", "execution_image": "nousresearch/hermes-sandbox:desktop",
        "execution_mode": "isolated_docker", "isolation_enforced": True, "promotion_eligible": True,
        "candidate_hash": candidate_hash, "error_or_timeout": 0, "partial": False,
    }


def test_independent_gate_approves_strict_gain_without_task_regression():
    decision = decide_promotion(
        _result(((True, True, False), (False, False, False))),
        _result(((True, True, True), (True, True, False))),
        _meta("incumbent"), _meta("candidate"), TASKS,
    )

    assert decision["approved"] is True
    assert decision["delta_passes"] == 3
    assert decision["previously_passing_regressions"] == []


@pytest.mark.parametrize(
    ("baseline_passes", "candidate_passes", "expected"),
    [
        (((True, True, True), (False, False, False)), ((True, False, False), (True, True, True)),
         "rejected_regression"),
        (((True, False, False), (False, False, False)), ((True, False, False), (False, False, False)),
         "rejected_no_strict_gain"),
    ],
)
def test_independent_gate_rejects_regression_or_non_improvement(
    baseline_passes, candidate_passes, expected,
):
    decision = decide_promotion(
        _result(baseline_passes), _result(candidate_passes),
        _meta("incumbent"), _meta("candidate"), TASKS,
    )

    assert decision["approved"] is False
    assert decision["decision"] == expected


def test_independent_gate_refuses_incomplete_or_mismatched_evidence():
    with pytest.raises(PromotionEvidenceError, match="incomplete or partial"):
        decide_promotion(
            _result(((True, True, True), (False, False, False)), complete=False),
            _result(((True, True, True), (True, False, False))),
            _meta("incumbent"), _meta("candidate"), TASKS,
        )
    candidate_meta = _meta("candidate")
    candidate_meta["model"] = "other"
    with pytest.raises(PromotionEvidenceError, match="settings differ: model"):
        decide_promotion(
            _result(((True, True, True), (False, False, False))),
            _result(((True, True, True), (True, False, False))),
            _meta("incumbent"), candidate_meta, TASKS,
        )


def test_independent_gate_refuses_mock_and_infrastructure_outcomes():
    candidate_meta = _meta("candidate")
    candidate_meta["mock"] = True
    with pytest.raises(PromotionEvidenceError, match="live model"):
        decide_promotion(
            _result(((True, True, True), (False, False, False))),
            _result(((True, True, True), (True, False, False))),
            _meta("incumbent"), candidate_meta, TASKS,
        )

    failed_runs = list(_result(((True, True, True), (False, False, False))).runs)
    failed_runs[0] = TaskRun("heldout-a", 1, "timeout", False, 0, 1, 91.0, "timeout")
    failed = EvaluationResult(tuple(failed_runs), "heldout", complete=True)
    incumbent_meta = _meta("incumbent")
    incumbent_meta["error_or_timeout"] = 1
    decision = decide_promotion(
        failed, _result(((True, True, True), (True, False, False))),
        incumbent_meta, _meta("candidate"), TASKS,
    )
    assert decision["approved"] is False
    assert decision["decision"] == "rejected_infrastructure"


def test_independent_gate_rejects_exploratory_or_missing_provenance_even_with_strong_scores():
    baseline = _meta("incumbent")
    exploratory = _meta("candidate")
    exploratory.update({"execution_mode": "exploratory_local", "execution_backend": "local",
                        "execution_image": None, "isolation_enforced": False,
                        "promotion_eligible": False})
    with pytest.raises(PromotionEvidenceError, match="not explicitly eligible isolated"):
        decide_promotion(
            _result(((False, False, False), (False, False, False))),
            _result(((True, True, True), (True, True, True))),
            baseline, exploratory, TASKS,
        )

    missing = _meta("candidate")
    del missing["promotion_eligible"]
    with pytest.raises(PromotionEvidenceError, match="not explicitly eligible isolated"):
        decide_promotion(
            _result(((False, False, False), (False, False, False))),
            _result(((True, True, True), (True, True, True))),
            baseline, missing, TASKS,
        )
