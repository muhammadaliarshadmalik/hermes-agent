"""End-to-end tests for evolve.loop (B2, week 3): the whole loop on fakes.

Everything runs with ScriptedModelClient (no model) and MockEvaluator (no runner), so these
tests prove the plumbing and the decision rules, not real-world performance.

Run from the repo root:
    python -m uv run pytest tests/evolve/test_loop.py -v
"""

import json
from pathlib import Path

import pytest

from evolve.acceptance import AcceptanceParams
from evolve.candidate import (
    normalize_policy_text,
    policy_text,
    policy_text_hash,
    validate_candidate,
)
from evolve.fakes import MockEvaluator, ScriptedModelClient
from evolve.ledger import TokenLedger
from evolve.lineage.store import LineageStore
from evolve.loop import EvolutionLoop, LoopConfig, LoopError
from evolve.proposal import ProposalRules
from evolve.results import EvaluationResult, TaskRun
from evolve.variation import VariationAgent
from evolve.versioning import hash_directory, is_sealed, restore_snapshot, unseal_snapshot

TASKS = [f"task_{i:02d}" for i in range(1, 9)]
BASE_POLICY = "- Read the task.\n- Make minimal changes.\n- Run the tests.\n"
CLOCK = "2026-11-20T10:00:00Z"


def fixture(scripts):
    """scripts: {candidate_id: set of passing tasks, or {task: outcome}}; all others fail."""
    scripted = {}
    for candidate_id, spec in scripts.items():
        if isinstance(spec, dict):
            scripted[candidate_id] = {t: spec.get(t, "failed") for t in TASKS}
        else:
            scripted[candidate_id] = {t: ("passed" if t in spec else "failed") for t in TASKS}
    tasks = [{"task_id": t, "split": "train", "base_pass_prob": 0.5} for t in TASKS]
    tasks.append({"task_id": "task_99", "split": "heldout", "base_pass_prob": 0.5})
    return {"tasks": tasks, "scripted_outcomes": scripted}


def reply(policy, description="change"):
    return json.dumps({"policy": policy, "description": description})


class ListSink:
    def __init__(self):
        self.records = []

    def append(self, record):
        self.records.append(record)


class SplitSpy:
    """Wraps an evaluator and remembers which splits were requested."""

    def __init__(self, inner):
        self.inner = inner
        self.splits = []

    def evaluate(self, candidate_dir, split):
        self.splits.append(split)
        return self.inner.evaluate(candidate_dir, split)

    def rerun(self, candidate_dir, runs):
        return self.inner.rerun(candidate_dir, runs)


@pytest.fixture
def artifacts(tmp_path):
    root = tmp_path / "artifacts"
    folder = root / "candidate-000"
    folder.mkdir(parents=True)
    bundle = {
        "candidate_id": "candidate-000",
        "parent_id": None,
        "description": "baseline",
        "policy_file": "policy.md",
    }
    (folder / "bundle.json").write_text(json.dumps(bundle), encoding="utf-8")
    (folder / "policy.md").write_text(BASE_POLICY, encoding="utf-8", newline="")
    yield root
    for entry in root.iterdir():
        unseal_snapshot(entry)


def build(tmp_path, artifacts, scripts, replies, config=None, evaluator=None, sink=None):
    client = ScriptedModelClient(replies)
    ledger = TokenLedger()
    rules = (config or LoopConfig()).proposal_rules
    agent = VariationAgent(client, rules, ledger)
    evaluator = evaluator or MockEvaluator(fixture(scripts), repeats=3)
    sink = sink if sink is not None else ListSink()
    loop = EvolutionLoop(
        artifacts, tmp_path / "state", evaluator, agent, sink, ledger,
        config or LoopConfig(max_generations=2), clock=lambda: CLOCK,
    )
    return loop, sink, ledger, evaluator, client


def ids(summary):
    return [r["candidate_id"] for r in summary.records]


def reasons(summary):
    return [r["decision_reason"] for r in summary.records]


# --- accepting ---------------------------------------------------------------


def test_ceiling_stops_when_a_perfect_candidate_cannot_clear_the_gain(tmp_path, artifacts):
    scripts = {"candidate-000": set(TASKS[:-1])}
    config = LoopConfig(stop_at_ceiling=True, acceptance=AcceptanceParams(min_gain_tasks=1.1))
    loop, _, _, _, client = build(tmp_path, artifacts, scripts, [], config=config)

    summary = loop.run()

    assert summary.stop_reason == "development_ceiling"
    assert summary.current_parent_id == "candidate-000"
    assert summary.finalist_result.total_passes == 21
    assert client.calls == []


def test_two_accepted_generations_form_a_chain(tmp_path, artifacts):
    scripts = {
        "candidate-000": set(TASKS[:4]),
        "candidate-001": set(TASKS[:5]),
        "candidate-002": set(TASKS[:6]),
    }
    replies = [reply(BASE_POLICY + "- Rule A.\n"), reply(BASE_POLICY + "- Rule A.\n- Rule B.\n")]
    baseline_hash = hash_directory(artifacts / "candidate-000")
    loop, sink, ledger, _, _ = build(tmp_path, artifacts, scripts, replies)
    summary = loop.run()

    assert ids(summary) == ["candidate-000", "candidate-001", "candidate-002"]
    assert reasons(summary) == ["baseline", "accepted_improved", "accepted_improved"]
    assert [r["parent_id"] for r in summary.records] == [None, "candidate-000", "candidate-001"]
    assert summary.stop_reason == "max_generations"
    assert summary.current_parent_id == "candidate-002"
    assert sink.records == summary.records
    assert hash_directory(artifacts / "candidate-000") == baseline_hash  # baseline untouched

    for candidate_id in ("candidate-001", "candidate-002"):
        folder = artifacts / candidate_id
        validate_candidate(folder)
        assert is_sealed(folder)
        assert (tmp_path / "state" / "diffs" / f"{candidate_id}.patch").is_file()
    assert policy_text(artifacts / "candidate-002").endswith("- Rule B.\n")
    assert [r["learning_tokens"] for r in summary.records] == [0, 150, 150]
    assert ledger.total() == 300
    assert [r["created_at"] for r in summary.records] == [CLOCK] * 3


def test_every_record_is_accepted_by_the_real_store(tmp_path, artifacts):
    scripts = {"candidate-000": set(TASKS[:4]), "candidate-001": set(TASKS[:5])}
    store = LineageStore(tmp_path / "state" / "lineage.jsonl")
    replies = [reply(BASE_POLICY + "- A.\n"), reply(BASE_POLICY + "- A.\n- B.\n")]
    loop, _, _, _, _ = build(
        tmp_path, artifacts, scripts, replies,
        config=LoopConfig(max_generations=2, max_consecutive_rejections=5), sink=store,
    )
    summary = loop.run()
    reopened = LineageStore(tmp_path / "state" / "lineage.jsonl")
    assert [r["candidate_id"] for r in reopened.records()] == ids(summary)
    assert reopened.current_parent()["candidate_id"] == "candidate-001"
    assert reopened.stats()["rejected"] == 1


def test_the_next_prompt_uses_the_accepted_policy_and_the_history(tmp_path, artifacts):
    scripts = {"candidate-000": set(TASKS[:4]), "candidate-001": set(TASKS[:5])}
    first = reply(BASE_POLICY + "- Rule A.\n", "add rule A")
    replies = [first, reply(BASE_POLICY + "- Rule A.\n- B.\n")]
    loop, _, _, _, client = build(tmp_path, artifacts, scripts, replies)
    loop.run()
    second_prompt = client.calls[1][1]
    assert "- Rule A." in second_prompt
    assert "candidate-001: add rule A -> accepted_improved" in second_prompt


def test_restore_previous_accepted_parent_with_consistent_lineage(tmp_path, artifacts):
    scripts = {
        "candidate-000": set(TASKS[:4]),
        "candidate-001": set(TASKS[:5]),
        "candidate-002": set(TASKS[:6]),
    }
    first_policy = BASE_POLICY + "- Rule A.\n"
    replies = [reply(first_policy, "add rule A"), reply(first_policy + "- Rule B.\n")]
    lineage_path = tmp_path / "state" / "lineage.jsonl"
    loop, _, _, _, client = build(
        tmp_path, artifacts, scripts, replies, sink=LineageStore(lineage_path),
    )
    summary = loop.run()
    original_bytes = lineage_path.read_bytes()
    lineage = LineageStore(lineage_path)
    active = lineage.current_parent()
    assert summary.current_parent_id == active["candidate_id"] == "candidate-002"
    assert active["parent_id"] == "candidate-001"
    previous = lineage.get(active["parent_id"])
    assert previous["accepted"] and previous["parent_id"] == "candidate-000"
    assert first_policy in client.calls[1][1]
    assert "candidate-001: add rule A -> accepted_improved" in client.calls[1][1]

    rollback_path = tmp_path / "rollback" / "lineage.jsonl"
    rollback = LineageStore(rollback_path)
    # Fork the accepted history at the rollback target and keep the live history intact.
    for record in lineage.records():
        rollback.append(record)
        if record["candidate_id"] == previous["candidate_id"]:
            break
    target = rollback.current_parent()
    assert target == previous
    restored = restore_snapshot(
        artifacts / target["candidate_id"],
        rollback_path.parent / target["candidate_id"],
        target["artifact_hash"],
    )
    assert validate_candidate(restored)["parent_id"] == target["parent_id"]
    assert hash_directory(restored) == target["artifact_hash"]
    assert policy_text_hash(policy_text(restored)) == target["policy_hash"]
    assert LineageStore(rollback_path).current_parent() == previous
    assert lineage_path.read_bytes() == original_bytes
    assert hash_directory(artifacts / active["candidate_id"]) == active["artifact_hash"]


def test_held_out_is_never_requested(tmp_path, artifacts):
    scripts = {"candidate-000": set(TASKS[:4]), "candidate-001": set(TASKS[:5])}
    spy = SplitSpy(MockEvaluator(fixture(scripts), repeats=3))
    loop, _, _, _, _ = build(
        tmp_path, artifacts, scripts, [reply(BASE_POLICY + "- A.\n")],
        config=LoopConfig(max_generations=1), evaluator=spy,
    )
    loop.run()
    assert set(spy.splits) == {"train"} and len(spy.splits) == 2


# --- rejecting after evaluation ----------------------------------------------


def test_regressions_ties_and_small_gains_are_rejected_and_the_parent_stays(tmp_path, artifacts):
    scripts = {
        "candidate-000": set(TASKS[:4]),
        "candidate-001": set(TASKS[1:7]),  # loses task_01 but gains two tasks
        "candidate-002": set(TASKS[:4]),  # tie
        "candidate-003": set(TASKS[:5]),  # +1 task = +3 runs: accepted
    }
    replies = [reply(BASE_POLICY + f"- Rule {n}.\n") for n in "ABC"]
    config = LoopConfig(max_generations=3, max_consecutive_rejections=5)
    loop, _, _, _, _ = build(tmp_path, artifacts, scripts, replies, config=config)
    summary = loop.run()
    assert reasons(summary) == [
        "baseline", "rejected_regression: task_01", "rejected_tie", "accepted_improved",
    ]
    assert [r["parent_id"] for r in summary.records] == [None] + ["candidate-000"] * 3
    assert summary.current_parent_id == "candidate-003"
    rejected = summary.records[1]
    assert rejected["accepted"] is False and rejected["score"] == pytest.approx(18 / 24)


def test_stops_after_too_many_consecutive_rejections(tmp_path, artifacts):
    scripts = {f"candidate-00{i}": set(TASKS[:4]) for i in range(4)}
    replies = [reply(BASE_POLICY + f"- Rule {n}.\n") for n in "ABCD"]
    config = LoopConfig(max_generations=10, max_consecutive_rejections=3)
    loop, _, _, _, client = build(tmp_path, artifacts, scripts, replies, config=config)
    summary = loop.run()
    assert summary.stop_reason == "max_consecutive_rejections"
    assert len(client.calls) == 3 and summary.current_parent_id == "candidate-000"


def test_an_accepted_candidate_resets_the_rejection_streak(tmp_path, artifacts):
    scripts = {
        "candidate-000": set(TASKS[:4]),
        "candidate-001": set(TASKS[:4]),
        "candidate-002": set(TASKS[:5]),
        "candidate-003": set(TASKS[:5]),
        "candidate-004": set(TASKS[:5]),
    }
    replies = [reply(BASE_POLICY + f"- Rule {n}.\n") for n in "ABCD"]
    config = LoopConfig(max_generations=4, max_consecutive_rejections=2)
    loop, _, _, _, _ = build(tmp_path, artifacts, scripts, replies, config=config)
    summary = loop.run()
    assert reasons(summary)[1:] == [
        "rejected_tie", "accepted_improved", "rejected_tie", "rejected_tie",
    ]
    assert summary.stop_reason == "max_consecutive_rejections"


def test_the_learning_token_budget_stops_the_loop(tmp_path, artifacts):
    scripts = {"candidate-000": set(TASKS[:4]), "candidate-001": set(TASKS[:4])}
    config = LoopConfig(max_generations=5, max_consecutive_rejections=None, max_learning_tokens=150)
    loop, _, _, _, client = build(
        tmp_path, artifacts, scripts, [reply(BASE_POLICY + "- A.\n")], config=config
    )
    summary = loop.run()
    assert summary.stop_reason == "max_learning_tokens" and len(client.calls) == 1


# --- rejecting before evaluation ---------------------------------------------


def test_bad_proposals_are_recorded_but_never_evaluated(tmp_path, artifacts):
    scripts = {"candidate-000": set(TASKS[:4])}
    replies = [
        reply(BASE_POLICY + "- Look at the heldout tasks.\n"),  # forbidden term
        reply(BASE_POLICY),  # identical to the parent
        "this is not json",  # first attempt of the next generation
        "still not json",  # second attempt
        reply("\n".join(f"- line {i}" for i in range(20)) + "\n"),  # far too many changed lines
    ]
    config = LoopConfig(max_generations=4, max_consecutive_rejections=9)
    loop, _, ledger, evaluator, _ = build(tmp_path, artifacts, scripts, replies, config=config)
    summary = loop.run()

    assert ids(summary) == [
        "candidate-000", "candidate-001", "candidate-002", "candidate-003", "candidate-004",
    ]
    assert reasons(summary) == [
        "baseline", "rejected_scope_violation", "rejected_duplicate",
        "rejected_invalid_patch", "rejected_invalid_patch",
    ]
    for record in summary.records[1:]:
        assert record["evaluation_status"] == "not_evaluated" and record["accepted"] is False
        assert record["score"] is None and record["score_report_refs"] == []
        assert record["parent_id"] == "candidate-000"
    assert evaluator.evaluations == ["candidate-000"]  # only the baseline was ever evaluated
    assert sorted(p.name for p in artifacts.iterdir()) == ["candidate-000"]  # no folders created
    assert summary.records[3]["learning_tokens"] == 300  # two failed attempts both cost tokens
    assert ledger.total() == 150 + 150 + 300 + 150


def test_a_not_evaluated_record_keeps_the_policy_hash_for_later_checks(tmp_path, artifacts):
    scripts = {"candidate-000": set(TASKS[:4])}
    bad = BASE_POLICY + "- Look at heldout.\n"
    config = LoopConfig(max_generations=2, max_consecutive_rejections=9)
    loop, _, _, _, _ = build(tmp_path, artifacts, scripts, [reply(bad), reply(bad)], config=config)
    summary = loop.run()
    assert summary.records[1]["policy_hash"] == policy_text_hash(bad)
    # scope violations outrank duplicates
    assert summary.records[2]["decision_reason"] == "rejected_scope_violation"


def test_a_rejected_policy_is_not_tried_again(tmp_path, artifacts):
    scripts = {"candidate-000": set(TASKS[:4]), "candidate-001": set(TASKS[:4])}
    same = reply(BASE_POLICY + "- Rule A.\n")
    config = LoopConfig(max_generations=2, max_consecutive_rejections=9)
    loop, _, _, evaluator, _ = build(tmp_path, artifacts, scripts, [same, same], config=config)
    summary = loop.run()
    assert reasons(summary) == ["baseline", "rejected_tie", "rejected_duplicate"]
    assert evaluator.evaluations == ["candidate-000", "candidate-001"]


def test_a_scope_violation_found_after_creation_removes_the_folder(
    tmp_path, artifacts, monkeypatch
):
    from evolve.guard.scope import ScopeViolation

    monkeypatch.setattr(
        "evolve.loop.check_child_changes",
        lambda parent, child, rules: [ScopeViolation("tree_changed", "x", "extra file")],
    )
    scripts = {"candidate-000": set(TASKS[:4])}
    loop, _, _, evaluator, _ = build(
        tmp_path, artifacts, scripts, [reply(BASE_POLICY + "- A.\n")],
        config=LoopConfig(max_generations=1),
    )
    summary = loop.run()
    record = summary.records[1]
    assert record["decision_reason"] == "rejected_scope_violation"
    assert record["diff_ref"] == "diffs/candidate-001.patch"
    assert sorted(p.name for p in artifacts.iterdir()) == ["candidate-000"]
    assert evaluator.evaluations == ["candidate-000"]


# --- infrastructure problems -------------------------------------------------


def test_too_many_infrastructure_failures_are_recorded_as_crashed(tmp_path, artifacts):
    errors = {t: "error" for t in TASKS[:4]}
    scripts = {"candidate-000": set(TASKS[:4]), "candidate-001": errors}
    loop, _, _, _, _ = build(
        tmp_path, artifacts, scripts, [reply(BASE_POLICY + "- A.\n")],
        config=LoopConfig(max_generations=1),
    )
    summary = loop.run()
    record = summary.records[1]
    assert record["evaluation_status"] == "crashed" and record["score"] is None
    assert record["decision_reason"] == "crashed_infrastructure" and record["accepted"] is False
    assert record["score_report_refs"] == [] and record["artifact_hash"] is not None
    assert summary.current_parent_id == "candidate-000"


class FlakyEvaluator:
    """First evaluation of a candidate has errors; the rerun fixes them."""

    def __init__(self, passes_by_candidate, broken_first=True, incomplete_times=0):
        self.passes = passes_by_candidate
        self.broken_first = broken_first
        self.incomplete_left = incomplete_times
        self.rerun_calls = 0
        self.evaluate_calls = []

    def _runs(self, candidate_id, error_on=()):
        runs = []
        for task in TASKS:
            for repeat in (1, 2, 3):
                ok = task in self.passes[candidate_id]
                outcome = "error" if (task, repeat) in error_on else ("passed" if ok else "failed")
                runs.append(
                    TaskRun(task, repeat, outcome, outcome == "passed", 10, 1, 1.0,
                            None if outcome == "passed" else "reason")
                )
        return runs

    def evaluate(self, candidate_dir, split):
        candidate_id = Path(candidate_dir).name
        self.evaluate_calls.append(candidate_id)
        if candidate_id != "candidate-000" and self.incomplete_left > 0:
            self.incomplete_left -= 1
            return EvaluationResult((), complete=False, source="flaky://incomplete")
        broken = candidate_id != "candidate-000" and self.broken_first
        error_on = {(t, 1) for t in TASKS[:3]} if broken else ()
        runs = tuple(self._runs(candidate_id, error_on))
        return EvaluationResult(runs, source=f"flaky://{candidate_id}")

    def rerun(self, candidate_dir, runs):
        self.rerun_calls += 1
        fixed = self._runs(Path(candidate_dir).name)
        wanted = {r.key for r in runs}
        return [r for r in fixed if r.key in wanted]


def test_errors_are_rerun_once_and_the_rerun_outcome_is_used(tmp_path, artifacts):
    flaky = FlakyEvaluator({"candidate-000": set(TASKS[:4]), "candidate-001": set(TASKS[:5])})
    loop, _, _, _, _ = build(
        tmp_path, artifacts, {}, [reply(BASE_POLICY + "- A.\n")],
        config=LoopConfig(max_generations=1), evaluator=flaky,
    )
    summary = loop.run()
    assert flaky.rerun_calls == 1
    assert summary.records[1]["decision_reason"] == "accepted_improved"


class TimeoutEvaluator(FlakyEvaluator):
    """Candidates time out on three tasks (all repeats). The rerun hook must not be used."""

    def evaluate(self, candidate_dir, split):
        candidate_id = Path(candidate_dir).name
        self.evaluate_calls.append(candidate_id)
        runs = self._runs(candidate_id)
        if candidate_id != "candidate-000":
            slow = {(t, r) for t in TASKS[5:8] for r in (1, 2, 3)}
            runs = [
                TaskRun(t.task_id, t.repeat, "timeout", False, 10, 1, 1.0, "too slow")
                if t.key in slow else t
                for t in runs
            ]
        return EvaluationResult(tuple(runs), source=f"flaky://{candidate_id}")

    def rerun(self, candidate_dir, runs):
        raise AssertionError("timeouts must not be rerun")


def test_timeouts_are_not_rerun_and_count_as_failures(tmp_path, artifacts):
    evaluator = TimeoutEvaluator({"candidate-000": set(TASKS[:4]), "candidate-001": set(TASKS[:7])})
    loop, _, _, _, _ = build(
        tmp_path, artifacts, {}, [reply(BASE_POLICY + "- A.\n")],
        config=LoopConfig(max_generations=1), evaluator=evaluator,
    )
    record = loop.run().records[1]
    assert record["evaluation_status"] == "completed"  # timeouts do not crash a candidate
    assert record["decision_reason"] == "accepted_improved"
    # tasks 1 to 7 would pass, but tasks 6 and 7 time out: 5 tasks x 3 repeats = 15 of 24
    assert record["score"] == pytest.approx(15 / 24)


def test_only_error_runs_are_passed_to_the_rerun_hook(tmp_path, artifacts):
    seen = []

    class Spy(FlakyEvaluator):
        def rerun(self, candidate_dir, runs):
            seen.extend(r.outcome for r in runs)
            return super().rerun(candidate_dir, runs)

    spy = Spy({"candidate-000": set(TASKS[:4]), "candidate-001": set(TASKS[:5])})
    loop, _, _, _, _ = build(
        tmp_path, artifacts, {}, [reply(BASE_POLICY + "- A.\n")],
        config=LoopConfig(max_generations=1), evaluator=spy,
    )
    loop.run()
    assert seen and set(seen) == {"error"}


def test_a_partial_baseline_is_unusable(tmp_path, artifacts):
    class PartialBaseline(FlakyEvaluator):
        def evaluate(self, candidate_dir, split):
            runs = tuple(self._runs("candidate-000"))
            return EvaluationResult(runs, source="x", partial=True)

    loop, sink, _, _, client = build(
        tmp_path, artifacts, {}, [reply("x")], evaluator=PartialBaseline({"candidate-000": set()})
    )
    with pytest.raises(LoopError):
        loop.run()
    assert sink.records == [] and client.calls == []


def test_a_baseline_with_any_remaining_error_is_unusable(tmp_path, artifacts):
    class OneError(FlakyEvaluator):
        def evaluate(self, candidate_dir, split):
            runs = tuple(self._runs("candidate-000", {("task_01", 1)}))
            return EvaluationResult(runs, source="x")

        def rerun(self, candidate_dir, runs):
            return list(runs)  # the error stays

    loop, _, _, _, _ = build(
        tmp_path, artifacts, {}, [reply("x")], evaluator=OneError({"candidate-000": set(TASKS[:4])})
    )
    with pytest.raises(LoopError):
        loop.run()


def test_an_incomplete_run_is_redone_once(tmp_path, artifacts):
    flaky = FlakyEvaluator(
        {"candidate-000": set(TASKS[:4]), "candidate-001": set(TASKS[:5])},
        broken_first=False, incomplete_times=1,
    )
    loop, _, _, _, _ = build(
        tmp_path, artifacts, {}, [reply(BASE_POLICY + "- A.\n")],
        config=LoopConfig(max_generations=1), evaluator=flaky,
    )
    summary = loop.run()
    assert flaky.evaluate_calls == ["candidate-000", "candidate-001", "candidate-001"]
    assert summary.records[1]["decision_reason"] == "accepted_improved"


def test_a_run_that_stays_incomplete_is_recorded_as_crashed(tmp_path, artifacts):
    flaky = FlakyEvaluator(
        {"candidate-000": set(TASKS[:4]), "candidate-001": set(TASKS[:5])},
        broken_first=False, incomplete_times=2,
    )
    loop, _, _, _, _ = build(
        tmp_path, artifacts, {}, [reply(BASE_POLICY + "- A.\n")],
        config=LoopConfig(max_generations=1), evaluator=flaky,
    )
    record = loop.run().records[1]
    assert record["evaluation_status"] == "crashed"
    assert record["decision_reason"] == "crashed_incomplete_run"


def test_an_unusable_baseline_stops_everything_before_any_proposal(tmp_path, artifacts):
    flaky = FlakyEvaluator({"candidate-000": set(TASKS[:4])})
    flaky.incomplete_left = 0

    class BrokenBaseline(FlakyEvaluator):
        def evaluate(self, candidate_dir, split):
            return EvaluationResult((), complete=False, source="x")

    loop, sink, _, _, client = build(
        tmp_path, artifacts, {}, [reply("x")], evaluator=BrokenBaseline({"candidate-000": set()})
    )
    with pytest.raises(LoopError):
        loop.run()
    assert sink.records == [] and client.calls == []


def test_a_baseline_with_too_many_errors_is_unusable(tmp_path, artifacts):
    class MostlyErrors(FlakyEvaluator):
        def evaluate(self, candidate_dir, split):
            error_on = {(t, r) for t in TASKS[:4] for r in (1, 2, 3)}
            return EvaluationResult(tuple(self._runs("candidate-000", error_on)), source="x")

        def rerun(self, candidate_dir, runs):
            return list(runs)

    loop, _, _, _, _ = build(
        tmp_path, artifacts, {}, [reply("x")], evaluator=MostlyErrors({"candidate-000": set()})
    )
    with pytest.raises(LoopError):
        loop.run()


# --- ids, sealing and setup --------------------------------------------------


def test_new_ids_continue_after_existing_folders(tmp_path, artifacts):
    (artifacts / "candidate-005").mkdir()
    scripts = {"candidate-000": set(TASKS[:4]), "candidate-006": set(TASKS[:5])}
    loop, _, _, _, _ = build(
        tmp_path, artifacts, scripts, [reply(BASE_POLICY + "- A.\n")],
        config=LoopConfig(max_generations=1),
    )
    assert ids(loop.run()) == ["candidate-000", "candidate-006"]


def test_the_baseline_is_sealed_only_when_asked(tmp_path, artifacts):
    scripts = {"candidate-000": set(TASKS[:4])}
    loop, _, _, _, _ = build(tmp_path, artifacts, scripts, [], config=LoopConfig(max_generations=0))
    loop.run()
    assert not is_sealed(artifacts / "candidate-000")
    config = LoopConfig(max_generations=0, seal_baseline=True)
    sealed_loop, _, _, _, _ = build(tmp_path, artifacts, scripts, [], config=config)
    sealed_loop.run()
    assert is_sealed(artifacts / "candidate-000")


def test_an_invalid_baseline_is_refused(tmp_path, artifacts):
    (artifacts / "candidate-000" / "extra.md").write_text("x", encoding="utf-8")
    loop, _, _, _, _ = build(tmp_path, artifacts, {"candidate-000": set()}, [])
    with pytest.raises(Exception, match="exactly"):
        loop.run()


def test_the_baseline_record_describes_the_baseline(tmp_path, artifacts):
    scripts = {"candidate-000": set(TASKS[:4])}
    loop, _, _, _, _ = build(tmp_path, artifacts, scripts, [], config=LoopConfig(max_generations=0))
    record = loop.run().records[0]
    assert record["artifact_hash"] == hash_directory(artifacts / "candidate-000")
    assert record["policy_hash"] == policy_text_hash(normalize_policy_text(BASE_POLICY))
    assert record["score"] == pytest.approx(12 / 24)
    assert record["score_report_refs"] == ["mock://candidate-000/train"]


def test_acceptance_params_flow_through_to_decisions(tmp_path, artifacts):
    scripts = {"candidate-000": set(TASKS[:4]), "candidate-001": set(TASKS[:5])}
    harder = LoopConfig(max_generations=1, acceptance=AcceptanceParams(min_gain_tasks=2.0))
    loop, _, _, _, _ = build(
        tmp_path, artifacts, scripts, [reply(BASE_POLICY + "- A.\n")], config=harder
    )
    assert loop.run().records[1]["decision_reason"] == "rejected_insufficient_gain"


def test_proposal_rules_flow_through_to_checks(tmp_path, artifacts):
    scripts = {"candidate-000": set(TASKS[:4])}
    config = LoopConfig(max_generations=1, proposal_rules=ProposalRules(max_changed_lines=0))
    loop, _, _, _, _ = build(
        tmp_path, artifacts, scripts, [reply(BASE_POLICY + "- A.\n")], config=config
    )
    assert loop.run().records[1]["decision_reason"] == "rejected_invalid_patch"


def test_evaluator_runs_without_heldout_environment_gate(tmp_path, artifacts, monkeypatch):
    import os

    monkeypatch.setenv("HERMES_BENCH_ALLOW_HELDOUT", "1")
    evaluator_seen = []
    client_seen = []

    class EnvCheckingEvaluator(MockEvaluator):
        def evaluate(self, candidate_dir, split):
            evaluator_seen.append((split, os.environ.get("HERMES_BENCH_ALLOW_HELDOUT")))
            return super().evaluate(candidate_dir, split)

    scripts = {
        "candidate-000": set(TASKS[:4]),
        "candidate-001": set(TASKS[:5]),
        "candidate-002": set(TASKS[:6]),
    }
    evaluator = EnvCheckingEvaluator(fixture(scripts), repeats=3)
    first_policy = BASE_POLICY + "- One improvement.\n"
    loop, _, _, _, client = build(
        tmp_path, artifacts, scripts, [reply(first_policy), reply(first_policy + "- Another improvement.\n")],
        config=LoopConfig(max_generations=2), evaluator=evaluator,
    )

    original_complete = client.complete

    def check_model_environment(system, user):
        client_seen.append(os.environ.get("HERMES_BENCH_ALLOW_HELDOUT"))
        return original_complete(system, user)

    client.complete = check_model_environment
    summary = loop.run()
    assert summary.current_parent_id == "candidate-002"
    assert summary.records[-1]["parent_id"] == "candidate-001"
    assert evaluator_seen == [("train", None)] * 3
    assert client_seen == [None, None]
    assert all("task_99" not in prompt for _, prompt in client.calls)
    assert os.environ["HERMES_BENCH_ALLOW_HELDOUT"] == "1"
