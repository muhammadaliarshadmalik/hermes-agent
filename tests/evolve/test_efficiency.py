import logging
from dataclasses import replace
from types import SimpleNamespace

import pytest

from agent.usage_pricing import CanonicalUsage
from bench.promotion import MATCH_FIELDS, PromotionEvidenceError, decide_promotion
from bench.runner.usage import ExecutionUsage
from bench.tasks.catalog import apply_reference, prepare_workspace
from bench.tasks.validators import validate_task
from bench.tasks.workflow import WORKFLOW
from evolve.acceptance import AcceptanceParams, decide
from evolve.efficiency import CORRECTNESS, EFFICIENCY, break_even_tasks
from evolve.ledger import TokenLedger
from evolve.measurement import projected_amortization, summarize_execution, summarize_learning
from evolve.objective_config import load_objective
from evolve.procedural import check_promotion
from evolve.results import EvaluationResult, TaskRun


SETTINGS = {"provider": "codex-test", "model": "model-test", "execution_mode": "isolated_docker"}
PARAMS = AcceptanceParams(objective=EFFICIENCY)


def _evaluation(costs, outcomes=(True, True, True), split="train"):
    return EvaluationResult(tuple(
        TaskRun("case", i, "passed" if passed else "failed", passed, cost or 0, 2, 1.,
                None if passed else "validator failed",
                {**SETTINGS, "actual_model": SETTINGS["model"], "total_execution_tokens": cost,
                 "usage_source": "provider_reported" if cost is not None else "unavailable"})
        for i, (cost, passed) in enumerate(zip(costs, outcomes, strict=True), 1)
    ), split=split, settings=SETTINGS)


def test_objective_yaml_defaults_to_legacy_and_accepts_efficiency(tmp_path):
    assert load_objective(None).objective == CORRECTNESS
    config = tmp_path / "objective.yaml"
    config.write_text(f"optimization:\n  objective: {EFFICIENCY}\n"
                      "acceptance:\n  minimum_token_reduction_percent: 20\n", encoding="utf-8")
    assert load_objective(config) == replace(PARAMS, minimum_reduction_percent=20)
    config.write_text("acceptance:\n  require_no_mandatory_regressions: false\n", encoding="utf-8")
    with pytest.raises(ValueError, match="mandatory regression"):
        load_objective(config)


def test_perfect_correctness_accepts_repeated_efficiency_but_legacy_rejects_tie():
    baseline, candidate = _evaluation((120, 100, 90)), _evaluation((90, 70, 60))
    assert not decide(baseline, candidate).accepted
    decision = decide(baseline, candidate, PARAMS)
    assert decision.accepted
    assert decision.efficiency.reduction_percent == pytest.approx(100 * 90 / 310)
    assert decision.efficiency.sample_std_percent > 0


@pytest.mark.parametrize(("before", "after", "costs", "reason"), [
    ((True, True, True), (True, False, True), (1, 1, 1), "rejected_insufficient_gain"),
    ((True, False, True), (False, True, True), (1, 1, 1), "rejected_paired_regression"),
    ((True, True, True), (True, True, True), (95, 95, 95), "rejected_insufficient_efficiency"),
    ((True, True, True), (True, True, True), (1, 99, 99), "rejected_inconsistent_efficiency"),
    ((True, True, True), (True, True, True), (1, None, 1), "rejected_efficiency_usage_unavailable"),
])
def test_efficiency_does_not_rescue_regressions_noise_or_missing_usage(before, after, costs, reason):
    result = decide(_evaluation((100,) * 3, before), _evaluation(costs, after), PARAMS)
    assert not result.accepted
    assert result.decision_reason == reason


def test_mandatory_outcomes_and_comparability_precede_primary_metric():
    parent = _evaluation((100,) * 3, (False, True, True))
    candidate = _evaluation((50,) * 3, (False, True, True))
    mandatory = replace(PARAMS, mandatory_tasks=frozenset(["case"]))
    assert decide(parent, candidate, mandatory).decision_reason == "rejected_mandatory_failure"
    different = replace(candidate, settings={**SETTINGS, "max_steps": 8})
    assert decide(parent, different, PARAMS).decision_reason == "rejected_incomparable_efficiency"


def test_tool_and_model_calls_are_counted_independently_and_cache_is_included_once():
    observer = ExecutionUsage("one")
    logger = logging.getLogger("agent.conversation_loop")
    with observer.capture():
        logger.info("a response", extra={
            "response_session": "one", "response_model": "model-test",
            "response_usage": CanonicalUsage(input_tokens=800, output_tokens=75, cache_read_tokens=200),
            "response_usage_wire": SimpleNamespace(
                input_tokens=1000, output_tokens=75, input_tokens_details=SimpleNamespace(cached_tokens=200)
            ),
        })
        observer.tool_start("call1", "read_file", {"path": "file"})
        observer.tool_start("call2", "read_file", {"path": "file"})
    summary = observer.summary(3)
    assert (summary["model_calls"], summary["tool_calls"], summary["agent_steps"]) == (1, 2, 3)
    assert (summary["input_tokens"], summary["cached_input_tokens"], summary["total_execution_tokens"]) == (
        1000, 200, 1075,
    )
    assert summary["consecutive_duplicate_tool_calls"] == 1
    with observer.capture():
        logger.info("missing", extra={"response_session": "one", "response_usage": None})
    assert observer.summary(3)["total_execution_tokens"] is None


def test_costs_include_failures_and_proposal_retries(tmp_path):
    ledger = TokenLedger(tmp_path / "variation_usage.jsonl")
    ledger.add("a", "proposal", 60, 10)
    ledger.add("a", "proposal_retry", 20, None)
    learning = summarize_learning(tmp_path)
    assert learning["learning_tokens"] == {"total": None, "known_sum": 70, "unavailable": 1}
    rows = [{"task_id": "case", "repeat": i, "outcome": outcome, "total_execution_tokens": cost,
             "usage_source": "provider_reported", **SETTINGS, "actual_model": SETTINGS["model"]}
            for i, (outcome, cost) in enumerate((("failed", 70), ("passed", 30)), 1)]
    summary = summarize_execution(rows)
    assert summary["tokens_per_attempt"] == 50
    assert summary["tokens_per_success"] == 100
    cheaper = [{**row, "total_execution_tokens": row["total_execution_tokens"] - 10} for row in rows]
    assert projected_amortization(rows, cheaper, 21)["break_even_tasks"] == 3
    assert break_even_tasks(21, 60, 60) is None


def test_standalone_and_general_promotion_refuse_exploratory_efficiency():
    baseline, candidate = _evaluation((100,) * 3, split="heldout"), _evaluation((50,) * 3, split="heldout")
    assert not check_promotion(baseline, candidate)
    assert check_promotion(baseline, candidate, PARAMS)
    local = replace(candidate, settings={**SETTINGS, "execution_mode": "exploratory_local"})
    assert not check_promotion(baseline, local, PARAMS)
    with pytest.raises(PromotionEvidenceError, match="eligible isolated"):
        decide_promotion(baseline, local, {"execution_mode": "exploratory_local"}, {}, ("case",), PARAMS)

    settings = dict.fromkeys(MATCH_FIELDS)
    settings.update(execution_mode="isolated_docker", isolation_enforced=True, promotion_eligible=True,
                    split="heldout", partial=False, mock=False, error_or_timeout=0)
    before = {**settings, "candidate_hash": "before"}
    after = {**settings, "candidate_hash": "after"}
    assert not decide_promotion(baseline, candidate, before, after, ("case",))["approved"]
    assert decide_promotion(baseline, candidate, before, after, ("case",), PARAMS)["decision"] == (
        "approved_efficiency"
    )


def test_workflow_validator_discriminates_omitted_work_from_both_correct_executions(tmp_path):
    fixture = WORKFLOW[0]
    shortcut = prepare_workspace(fixture, tmp_path / "shortcut")
    (shortcut / "test_workflow.py").write_text("assert True\n", encoding="utf-8")
    assert not validate_task(fixture, shortcut).passed
    for label in ("efficient", "repeated_probe"):
        workspace = prepare_workspace(fixture, tmp_path / label)
        if label == "repeated_probe":
            for _ in range(3):
                (workspace / "CONTRACT.md").read_text(encoding="utf-8")
        apply_reference(fixture, workspace)
        assert validate_task(fixture, workspace).passed
