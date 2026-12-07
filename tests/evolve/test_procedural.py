from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from agent.subagent_lifecycle import SubagentState
from bench.continual_replay import load_recorded_proposal
from bench.tasks.catalog import HELDOUT_ENV, apply_reference, prepare_workspace
from bench.tasks.procedural import development, sealed
from bench.tasks.validators import validate_task
from evolve.lineage.store import LineageStore
from evolve.loop import LoopError
from evolve.procedural import check_promotion, previous_attempts
from evolve.results import EvaluationResult, TaskRun
from evolve.variation import ModelResponse
from memd.clients.python import prime_integration, prime_refinement
from memd.clients.python.prime_learning import PrimeLearner


def test_strategy_replay_loads_the_original_body_and_grounded_evidence(tmp_path):
    learning = tmp_path / "learning"
    run = learning / "avo" / "artifact" / "run"
    run.mkdir(parents=True)
    relevant = {"scope": "python-imports", "experience_id": "train", "objective_outcome": False}
    unrelated = {"scope": "sqlite-migrations", "experience_id": "other", "objective_outcome": True}
    seed = {"scope": "python-imports", "body": "Original procedure", "evidence_refs": ["train"]}
    (learning / "prime.json").write_text(json.dumps({
        "experiences": {"train": relevant, "other": unrelated},
        "proposals": {"final": {**seed, "body": "A different finalist"}},
    }), encoding="utf-8")
    manifest = run / "run.json"
    manifest.write_text(json.dumps(seed), encoding="utf-8")
    assert load_recorded_proposal(tmp_path) == (seed, (relevant,))
    manifest.write_text(json.dumps({**seed, "evidence_refs": ["other"]}), encoding="utf-8")
    with pytest.raises(ValueError, match="labeled source experiences"):
        load_recorded_proposal(tmp_path)


class Reviewer:
    def complete_structured(self, *, input, **kwargs):
        experiences = json.loads(input[0]["text"])["experiences"]
        assert experiences[0]["final_response"] == "Original learner response"
        return SimpleNamespace(content_type="json", parsed={
            "should_refine": True, "body": "Original procedural instruction.",
            "evidence_refs": [item["experience_id"] for item in experiences],
        })


class Variation:
    def __init__(self, body, prompts):
        self.body = body
        self.prompts = prompts

    def complete(self, system, user):
        self.prompts.append((system, user))
        return ModelResponse(json.dumps({"policy": self.body, "description": "Refine prerequisite"}))


class Leaf:
    def __init__(self, learner, behavior, expect_avo=True):
        from bench.tasks.procedural import DEVELOPMENT
        from bench.tasks.procedural_promotion import PROMOTION

        self.learner = learner
        self.behavior = behavior
        self.current = None
        self.requests = []
        self.development = DEVELOPMENT["python-imports"]
        self.promotion = PROMOTION["python-imports"]
        self.expect_avo = expect_avo

    def launch(self, request):
        assert self.learner.active("python-imports") is None
        assert prime_integration.render_guidance({"session_id": "validation-child"}) == ""
        prime_integration.capture_turn(session_id="evaluation", turn_id="evaluation")
        assert request.isolated_text_steps == 15
        self.current = request
        self.requests.append(request)
        return SimpleNamespace(provider="openai-codex", model="gpt-6-luna")

    def wait(self, handle, *, timeout_seconds):
        state = SubagentState.FAILED if self.behavior == "infrastructure" else SubagentState.SUCCEEDED
        return SimpleNamespace(completed=True, state=state)

    def result(self, handle):
        context = self.current.context or ""
        if not self.expect_avo:
            return SimpleNamespace(summary="VALIDATED" if context else "")
        case = next(case for case in (*self.development, *self.promotion) if case.scenario in self.current.goal)
        passes = bool(context)
        if self.behavior == "variant" and "Original" in context and case == self.development[1]:
            passes = False
        if self.behavior == "rejected" and case in self.promotion:
            passes = False
        return SimpleNamespace(summary=json.dumps(case.expected) if passes else "{}")


@pytest.mark.parametrize("behavior, expected", [
    ("original", "prime"), ("variant", "avo"), ("rejected", None), ("infrastructure", None),
])
def test_prime_review_uses_avo_then_prime_publishes_once(tmp_path, monkeypatch, behavior, expected):
    learner = PrimeLearner(tmp_path / "prime.json")
    settings = {"provider": "prime", "prime": {
        "scope": "python-imports", "refinement": "avo", "minimum_experiences": 1,
        "validation_provider": "openai-codex", "validation_model": "gpt-6-luna",
        "validation_tasks": [{"instructions": "Answer.", "checks": [{"type": "equals", "value": "VALIDATED"}]}],
    }, "avo": {"enabled": True, "evaluation_repeats": 1, "max_generations": 2}}
    monkeypatch.setattr(prime_integration, "_config", lambda: settings)
    monkeypatch.setattr(prime_integration, "_learner", lambda: learner)
    prompts = []
    monkeypatch.setattr(prime_refinement, "HermesModelClient",
                        lambda *route: Variation("Verify the module origin before changing dependencies.", prompts))
    prime_integration.capture_turn(session_id="training", turn_id="turn",
                                   task_instructions="Inspect the interpreter.",
                                   final_response="Original learner response")
    experience_id = next(iter(learner._read()["experiences"]))
    learner.label(experience_id, False)
    leaf = Leaf(learner, behavior)
    ctx = SimpleNamespace(llm=Reviewer(), subagent_lifecycle=leaf)
    if behavior == "infrastructure":
        with pytest.raises(LoopError):
            prime_integration._review(ctx)
    else:
        report = prime_integration._review(ctx)
        assert report["accepted"] is bool(expected)
        if expected:
            assert all(receipt["injected_context_sha256"] for receipt in report["evidence"])
    assert set(learner._read()["experiences"]) == {experience_id}
    active = PrimeLearner(learner.path).active("python-imports")
    if expected:
        assert active["provenance"] == expected and active["version"] == 1
        assert active["evidence_refs"] == [experience_id]
        guidance = prime_integration.render_guidance({"session_id": "future"})
        assert guidance.count(active["body"]) == 1
        learner.rollback("python-imports", None)
        assert prime_integration.render_guidance({"session_id": "after-rollback"}) == ""
        learner.rollback("python-imports", 1)
        assert active["body"] in prime_integration.render_guidance({"session_id": "restored"})
    else:
        assert active is None
    if behavior == "variant":
        lineage_path = next(tmp_path.glob("avo/*/*/lineage.jsonl"))
        records = LineageStore(lineage_path).records()
        assert [record["accepted"] for record in records] == [True, True]
        manifest = json.loads(lineage_path.with_name("run.json").read_text(encoding="utf-8"))
        attempts = previous_attempts(lineage_path.parent.parent, manifest["benchmark_version"], 5)
        assert attempts[0].accepted
        assert len(prompts) == 1
        assert all(case.scenario not in prompts[0][1] for case in leaf.promotion)


def test_stale_active_revision_detects_rollback_to_original_version(tmp_path):
    learner = PrimeLearner(tmp_path / "prime.json")
    learner.observe({"experience_id": "first", "task_id": "first", "objective_outcome": True})
    original = learner.propose("python/imports", "Original", ["first"])
    learner.validate(original, [None], lambda body, _: bool(body))
    learner.observe({"experience_id": "second", "task_id": "second", "objective_outcome": True})

    def refine(body, refs, active, experiences):
        learner.rollback("python/imports", None)
        learner.rollback("python/imports", active["version"])
        return body, [None], lambda *_: True, {"provenance": "avo"}

    with pytest.raises(RuntimeError, match="changed during refinement"):
        learner.learn("python/imports", lambda *_: {"body": "New"}, [None], lambda *_: False, refine=refine)
    assert learner.active("python/imports")["body"] == "Original"
    assert learner.active("python/dependencies") is None


@pytest.mark.parametrize("family", ["python-imports", "sqlite-migrations"])
def test_suite_strategies_and_read_only_fixtures(tmp_path, monkeypatch, family):
    monkeypatch.delenv(HELDOUT_ENV, raising=False)
    with pytest.raises(PermissionError):
        sealed(family)
    fixed = development(family, "fixed", "")
    dynamic = development(family, "dynamic", "optional assessment unrelated read-only")
    hybrid = development(family, "hybrid", "optional assessment unrelated read-only")
    assert len(dynamic) < len(fixed) and fixed[0] in hybrid
    assert set(task.task_id for task in dynamic).isdisjoint(task.task_id for task in fixed)
    assert hybrid[1:] == dynamic
    assert dynamic == development(family, "dynamic", "optional assessment unrelated read-only")
    assert dynamic != development(family, "dynamic", "different source evidence")
    for task in fixed:
        workspace = prepare_workspace(task, tmp_path / task.task_id)
        assert not validate_task(task, workspace).passed
        apply_reference(task, workspace)
        assert validate_task(task, workspace).passed
        (workspace / "incident.txt").write_text("modified", encoding="utf-8")
        assert not validate_task(task, workspace).passed


def test_promotion_rejects_regression_and_infrastructure():
    def result(*outcomes):
        return EvaluationResult(tuple(TaskRun(str(i), 1, status, status == "passed", 0, 0, 0, None)
                                      for i, status in enumerate(outcomes)), split="heldout")

    baseline = result("passed", "failed")
    assert check_promotion(baseline, result("passed", "passed"))
    assert not check_promotion(baseline, result("failed", "passed"))
    with pytest.raises(LoopError):
        check_promotion(baseline, result("passed", "error"))
