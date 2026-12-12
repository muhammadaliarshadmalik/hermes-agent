"""Contracts for explicitly opted-in, promotion-ineligible local evaluation."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from bench.promotion import PromotionEvidenceError, decide_promotion
from bench.runner import exploratory
from bench.runner.executor import Bundle
from bench.runner.exploratory_audit import audit_messages, collect_changed_outputs
from bench.scorer.report import build_score_report
from bench.tasks.catalog import get_task
from bench.trajectories.capture import TrajectoryWriter
from evolve.results import EvaluationResult, TaskRun


REPO = Path(__file__).resolve().parents[2]
INCUMBENT = REPO / "evolve" / "artifacts" / "candidate-000"
OPTIMIZED = REPO / "evolve" / "artifacts" / "workflow-v1" / "candidate-001"


def test_exploratory_cli_requires_explicit_non_isolated_opt_in(tmp_path):
    from bench.__main__ import main

    args = ["explore", "--mode", "exploratory_local", "--incumbent", str(INCUMBENT),
            "--optimized", str(OPTIMIZED), "--out-root", str(tmp_path / "run"),
            "--model", "model", "--provider", "provider"]
    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code == 2


def test_exploratory_audit_flags_repository_paths_but_marks_clean_audit_incomplete(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    messages = [{"role": "assistant", "tool_calls": [{"function": {
        "name": "read_file", "arguments": json.dumps({"path": str(REPO / "bench" / "tasks" / "heldout.py")}),
    }}]}]
    result = audit_messages(messages, workspace, REPO)
    assert result["classification"] == "invalid_leakage"
    assert result["findings"][0]["kind"] == "repository_access_attempt"
    clean = audit_messages([], workspace, REPO)
    assert clean["classification"] == "inconclusive_audit"
    assert clean["audit_complete"] is False


def test_changed_outputs_are_collected_without_following_symlinks(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    output = workspace / "result.json"
    output.write_text("{}", encoding="utf-8")
    destination = tmp_path / "collected"
    result = collect_changed_outputs({}, {"result.json": {"bytes": 2}}, workspace, destination)
    assert result["copied"][0]["path"] == "result.json"
    assert (destination / "result.json").read_text(encoding="utf-8") == "{}"


def test_matched_exploratory_runs_record_provenance_and_randomized_order(tmp_path, monkeypatch):
    def fake_run(task, bundle, *, run_id, out_dir, repeat, **kwargs):
        passed = bundle.candidate_id == "candidate-001" or task.task_id == "explore-release-queue"
        report = build_score_report(
            run_id=run_id, task_id=task.task_id, candidate_id=bundle.candidate_id,
            split="exploratory", outcome="passed" if passed else "failed",
            tokens=10, steps=2, time_seconds=1.0, trajectory_ref="bench/runs/fake.jsonl",
            failure_reason=None if passed else "synthetic failure",
        )
        name = task.task_id if repeat is None else f"{task.task_id}__r{repeat}"
        (out_dir / "reports").mkdir(exist_ok=True)
        (out_dir / "audits").mkdir(exist_ok=True)
        (out_dir / "reports" / f"{name}.json").write_text(json.dumps(report), encoding="utf-8")
        (out_dir / "audits" / f"{name}.json").write_text(json.dumps({
            "classification": "inconclusive_audit", "audit_complete": False,
            "trial_classification": "completed_exploratory" if passed else "task_failed",
            "model_api_calls": 1,
        }), encoding="utf-8")
        return report

    monkeypatch.setattr(exploratory, "run_task", fake_run)
    result = exploratory.run_comparison(
        incumbent_path=INCUMBENT, optimized_path=OPTIMIZED, out_root=tmp_path / "comparison",
        repeat=1, seed=17, timeout=30, max_steps=5, model="model", provider="provider",
    )
    assert result["runs"]["incumbent"]["scheduled_trials"] == len(exploratory.EXPLORATORY_TASKS)
    assert result["runs"]["incumbent"]["isolation_enforced"] is False
    assert result["runs"]["incumbent"]["promotion_eligible"] is False
    assert result["comparison"]["tasks_improved"]
    assert len(result["comparison"]["execution_order"]) == len(exploratory.EXPLORATORY_TASKS) * 2


def test_exploratory_split_is_valid_score_report():
    report = build_score_report(run_id="explore", task_id="task", candidate_id="candidate",
                                split="exploratory", outcome="passed", tokens=0, steps=0,
                                time_seconds=0, trajectory_ref="bench/runs/explore.jsonl")
    assert report["split"] == "exploratory"


def test_exploratory_agent_uses_local_backend_and_identical_file_terminal_surface(monkeypatch, tmp_path):
    from bench.runner.executor import _live_agent

    observed = {}

    class FakeAgent:
        def __init__(self, **kwargs):
            observed.update(kwargs=kwargs, terminal=os.environ.get("TERMINAL_ENV"), cwd=Path.cwd())
            self.session_id = "exploratory-test-session"
            self.session_total_tokens = 12

        def run_conversation(self, prompt):
            observed["prompt"] = prompt
            return {"messages": [], "completed": True, "api_calls": 1, "final_response": "done"}

        def close(self):
            pass

    monkeypatch.setitem(sys.modules, "run_agent", SimpleNamespace(AIAgent=FakeAgent))
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "prior-home"))
    monkeypatch.setenv("TERMINAL_ENV", "docker")
    monkeypatch.setenv("TERMINAL_CWD", str(tmp_path / "prior-cwd"))
    monkeypatch.setenv("HERMES_SESSION_KEY", "prior-session")
    monkeypatch.setattr("tools.terminal_tool.check_terminal_requirements", lambda: True)
    monkeypatch.setattr("tools.terminal_tool_lifecycle.cleanup_vm", lambda *args, **kwargs: None)
    task = get_task("train-001-fix-off-by-one")
    bundle = Bundle("candidate-t", None, "policy under test", "policy-hash", tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    trajectory = TrajectoryWriter(tmp_path / "trial.jsonl")
    try:
        usage = _live_agent(task, bundle, workspace, model="model", provider=None,
                            timeout=10, max_steps=4, traj=trajectory,
                            execution_mode="exploratory_local")
    finally:
        trajectory.close()
    assert observed["terminal"] == "local"
    assert observed["kwargs"]["enabled_toolsets"] == ["file", "terminal"]
    assert observed["kwargs"]["ephemeral_system_prompt"] == bundle.policy_text
    assert observed["cwd"] == workspace
    assert usage["_audit"]["classification"] == "inconclusive_audit"
    assert usage["api_calls"] == 1
    assert os.environ["HERMES_HOME"] == str(tmp_path / "prior-home")
    assert os.environ["TERMINAL_ENV"] == "docker"
    assert os.environ["HERMES_SESSION_KEY"] == "prior-session"
