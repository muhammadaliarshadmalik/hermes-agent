"""Contracts for the live adapters without making network calls."""
from __future__ import annotations

import json
import platform
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from bench.runner.executor import load_baseline_config
from bench.scorer.report import build_score_report, write_score_report
from evolve.live import BenchmarkEvaluator, HermesModelClient, configured_route, load_baseline
from evolve.proposal import train_task_ids_from_manifest
from evolve.results import TaskRun
from evolve.versioning import hash_directory


def test_configured_route_uses_main_model(monkeypatch):
    monkeypatch.setattr("hermes_cli.config.load_config_readonly", lambda: {
        "model": {"provider": "openai-codex", "default": "example-model"}
    })
    assert configured_route() == ("openai-codex", "example-model")


def test_configured_route_requires_explicit_main_selection(monkeypatch):
    monkeypatch.setattr("hermes_cli.config.load_config_readonly", lambda: {"model": {}})
    with pytest.raises(ValueError, match="hermes model"):
        configured_route()


def test_model_client_sends_text_only_and_tracks_usage(monkeypatch):
    calls = []

    def fake_call_llm(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content='{"policy":"new","description":"edit"}'))],
            usage=SimpleNamespace(prompt_tokens=12, completion_tokens=8),
        )

    monkeypatch.setattr("agent.auxiliary_client.call_llm", fake_call_llm)
    result = HermesModelClient("openai-codex", "example-model").complete("system", "user")
    assert result.prompt_tokens == 12 and result.completion_tokens == 8
    assert calls[0]["provider"] == "openai-codex" and calls[0]["model"] == "example-model"
    assert calls[0]["tools"] is None
    assert calls[0]["messages"] == [
        {"role": "system", "content": "system"}, {"role": "user", "content": "user"},
    ]


def test_interrupted_benchmark_allows_full_run_retry(monkeypatch, tmp_path):
    calls = []

    def interrupted(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 1, "", "")

    monkeypatch.setattr("evolve.live.run_runner", interrupted)
    evaluator = BenchmarkEvaluator(tmp_path, tmp_path / "runs", "example", "model")
    result = evaluator.evaluate(tmp_path / "candidate-000", "train")
    assert not result.complete
    assert not result.runs
    assert calls[0][calls[0].index("--split") + 1] == "train"


def test_interrupted_task_retry_keeps_original_error(monkeypatch, tmp_path):
    def interrupted(command, **kwargs):
        return subprocess.CompletedProcess(command, 1, "", "")

    monkeypatch.setattr("evolve.live.run_runner", interrupted)
    evaluator = BenchmarkEvaluator(tmp_path, tmp_path / "runs", "example", "model")
    original = TaskRun("train-example", 2, "error", False, 0, 0, 1.0, "provider error")
    assert evaluator.rerun(tmp_path / "candidate-000", [original]) == []


def test_reuses_only_matching_complete_training_baseline(tmp_path):
    candidate = Path(__file__).resolve().parents[2] / "evolve" / "artifacts" / "candidate-000"
    defaults = load_baseline_config()
    task_ids = sorted(train_task_ids_from_manifest())
    summary = {
        "split": "train", "mock": False, "partial": False, "provider": "example", "model": "model",
        "repeat": 3, "timeout_seconds": 120, "max_steps": 15, "temperature_requested": None,
        "seed": defaults["default_seed"], "candidate_id": candidate.name,
        "candidate_hash": hash_directory(candidate), "pinned_commit": defaults["pinned_commit"],
        "platform": platform.platform(), "python": sys.version.split()[0], "task_ids": task_ids,
        "finished_at": "2026-12-03T00:00:00Z", "error_or_timeout": 0,
    }
    (tmp_path / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    for task_id in task_ids:
        for index in range(1, 4):
            report = build_score_report(run_id="test", task_id=task_id, candidate_id=candidate.name,
                                        split="train", outcome="passed", tokens=1, steps=1,
                                        time_seconds=0.1, trajectory_ref="bench/runs/test.jsonl",
                                        failure_reason=None)
            write_score_report(report, tmp_path / "reports" / f"{task_id}__r{index}.json")
    settings = dict(provider="example", model="model", repeat=3, timeout=120, max_steps=15)
    assert load_baseline(tmp_path, candidate, **settings).total_passes == len(task_ids) * 3

    with pytest.raises(ValueError, match="model"):
        load_baseline(tmp_path, candidate, **{**settings, "model": "different"})
    with pytest.raises(ValueError, match="train_suite"):
        load_baseline(tmp_path, candidate, **settings, train_suite="workflow")
    with pytest.raises(ValueError, match="workers"):
        load_baseline(tmp_path, candidate, **settings, workers=3)
    (tmp_path / "reports" / f"{task_ids[0]}__r1.json").unlink()
    with pytest.raises(ValueError, match="every training task"):
        load_baseline(tmp_path, candidate, **settings)
