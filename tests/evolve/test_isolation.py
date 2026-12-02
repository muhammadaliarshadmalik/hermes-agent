"""Held-out environment and shell boundary tests."""
import os
import subprocess

import pytest

from evolve.isolation import clean_runner_env, run_runner, sanitized_runner_environment


def test_clean_runner_env_removes_gate_case_insensitively():
    source = {"PATH": "safe", "HERMES_BENCH_ALLOW_HELDOUT": "1", "other": "x"}
    assert clean_runner_env(source) == {"PATH": "safe", "other": "x"}
    assert source["HERMES_BENCH_ALLOW_HELDOUT"] == "1"


def test_evaluator_children_cannot_inherit_gate_and_parent_env_is_restored(monkeypatch):
    monkeypatch.setenv("HERMES_BENCH_ALLOW_HELDOUT", "1")
    with sanitized_runner_environment():
        assert "HERMES_BENCH_ALLOW_HELDOUT" not in os.environ
    assert os.environ["HERMES_BENCH_ALLOW_HELDOUT"] == "1"


def test_runner_uses_clean_env_and_never_shell(monkeypatch, tmp_path):
    seen = {}
    def fake_run(command, **kwargs):
        seen.update(kwargs)
        return subprocess.CompletedProcess(command, 0)
    monkeypatch.setattr(subprocess, "run", fake_run)
    run_runner(["python", "-m", "bench", "run"], cwd=tmp_path,
               env={"HERMES_BENCH_ALLOW_HELDOUT": "1", "PATH": "safe"})
    assert seen["shell"] is False
    assert seen["check"] is False
    assert "HERMES_BENCH_ALLOW_HELDOUT" not in seen["env"]
    assert seen["env"]["PATH"] == "safe"


def test_runner_preserves_explicit_check_argument(monkeypatch, tmp_path):
    seen = {}

    def fake_run(command, **kwargs):
        seen.update(kwargs)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    run_runner(["python", "-m", "bench", "run"], cwd=tmp_path, check=True)
    assert seen["check"] is True


def test_runner_rejects_shell_execution(tmp_path):
    with pytest.raises(ValueError, match="shell"):
        run_runner(["python", "-m", "bench"], cwd=tmp_path, shell=True)
