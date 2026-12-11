import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from bench.runner.executor import BundleError, hash_directory, load_bundle
from bench.scorer.report import FIELDS, validate_score_report
from bench.tasks.catalog import HELDOUT_ENV
from bench.runner.executor import _external_workspace_parent

ROOT = Path(__file__).resolve().parents[2]


def _bundle(d: Path, with_skills_dir=False, policy="# p\n", policy_file="policy.md"):
    d.mkdir(parents=True, exist_ok=True)
    meta = {"candidate_id": "candidate-t", "parent_id": None, "description": "t", "policy_file": policy_file}
    if with_skills_dir:
        meta["skills_dir"] = "skills"
    (d / "bundle.json").write_text(json.dumps(meta), encoding="utf-8", newline="")
    (d / "policy.md").write_text(policy, encoding="utf-8", newline="")
    return d


def test_live_task_workspaces_are_created_outside_the_checkout(tmp_path, monkeypatch):
    from bench.runner import executor

    repo = tmp_path / "repo"
    repo.mkdir()
    external = tmp_path / "external-temp"
    external.mkdir()
    monkeypatch.setattr(executor, "REPO_ROOT", repo)
    monkeypatch.setattr(executor.tempfile, "gettempdir", lambda: external)

    assert _external_workspace_parent() == external.resolve()


def test_workspace_parent_skips_a_temp_root_inside_the_checkout(tmp_path, monkeypatch):
    from bench.runner import executor

    repo = tmp_path / "repo"
    nested = repo / "scratch"
    external = tmp_path / "system-temp"
    nested.mkdir(parents=True)
    external.mkdir()
    monkeypatch.setattr(executor, "REPO_ROOT", repo)
    monkeypatch.setattr(executor.tempfile, "gettempdir", lambda: nested)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    assert _external_workspace_parent() == (tmp_path / "Temp").resolve()


def _cli(*args, env_extra=None):
    env = {k: v for k, v in os.environ.items() if k != HELDOUT_ENV}
    env.update(env_extra or {})
    return subprocess.run([sys.executable, "-m", "bench", *args], cwd=str(ROOT), env=env,
                          capture_output=True, text=True, timeout=300, check=False)


def test_bundle_policy_only_and_skills_dir_ignored(tmp_path):
    b = load_bundle(_bundle(tmp_path / "a"))
    assert b.candidate_id == "candidate-t" and b.policy_text == "# p\n"
    b2 = load_bundle(_bundle(tmp_path / "b", with_skills_dir=True))
    assert b2.policy_sha256 == b.policy_sha256


def test_bundle_rejects_bad(tmp_path):
    with pytest.raises(BundleError):
        load_bundle(tmp_path / "missing")
    _bundle(tmp_path / "t", policy_file="../evil.md")
    (tmp_path / "evil.md").write_text("x")
    with pytest.raises(BundleError):
        load_bundle(tmp_path / "t")
    with pytest.raises(BundleError):
        load_bundle(_bundle(tmp_path / "big", policy="x" * (64 * 1024 + 1)))


def test_mock_train_run_outputs_are_schema_valid(tmp_path):
    cand, out = _bundle(tmp_path / "c"), tmp_path / "out"
    p = _cli("run", "--candidate", str(cand), "--split", "train", "--repeat", "3", "--mock", "--out", str(out))
    assert p.returncode == 0, p.stderr
    reports = sorted((out / "reports").glob("*.json"))
    assert len(reports) == 36  # 12 tasks x 3 repeats
    for rp in reports:
        r = json.loads(rp.read_text(encoding="utf-8"))
        validate_score_report(r)
        assert set(r) == set(FIELDS) and r["split"] == "train" and r["candidate_id"] == "candidate-t"
    assert len(list((out / "trajectories").glob("*.jsonl"))) == 36
    s = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert s["repeat"] == 3 and s["mock"] is True and s["split"] == "train"
    assert s["candidate_hash"].startswith("sha256:") and len(s["candidate_hash"]) == 7 + 64
    assert s["aggregate"]["repeats"] == 3 and len(s["task_ids"]) == 12


def test_mock_is_deterministic(tmp_path):
    cand = _bundle(tmp_path / "c")
    rates = []
    for i in range(2):
        out = tmp_path / f"o{i}"
        assert _cli("run", "--candidate", str(cand), "--split", "train", "--mock", "--out", str(out)).returncode == 0
        s = json.loads((out / "summary.json").read_text(encoding="utf-8"))
        rates.append(s["aggregate"]["suite"]["pass_rate_per_repeat"])
    assert rates[0] == rates[1]


def test_heldout_blocked_without_env(tmp_path):
    p = _cli("run", "--candidate", str(_bundle(tmp_path / "c")), "--split", "heldout", "--mock", "--out", str(tmp_path / "o"))
    assert p.returncode == 2 and "sealed" in p.stderr
    assert not (tmp_path / "o").exists()


def test_heldout_blocked_when_env_not_1(tmp_path):
    p = _cli("run", "--candidate", str(_bundle(tmp_path / "c")), "--split", "heldout", "--mock",
             "--out", str(tmp_path / "o"), env_extra={HELDOUT_ENV: "true"})
    assert p.returncode == 2


def test_heldout_allowed_with_env(tmp_path):
    out = tmp_path / "o"
    p = _cli("run", "--candidate", str(_bundle(tmp_path / "c")), "--split", "heldout", "--repeat", "1",
             "--mock", "--out", str(out), env_extra={HELDOUT_ENV: "1"})
    assert p.returncode == 0, p.stderr
    assert len(list((out / "reports").glob("*.json"))) == 4


def test_live_requires_model(tmp_path):
    p = _cli("run", "--candidate", str(_bundle(tmp_path / "c")), "--split", "train", "--out", str(tmp_path / "o"))
    assert p.returncode == 2 and "--model" in p.stderr


def test_bad_candidate_exit_2(tmp_path):
    p = _cli("run", "--candidate", str(tmp_path / "nope"), "--split", "train", "--mock", "--out", str(tmp_path / "o"))
    assert p.returncode == 2 and "invalid candidate bundle" in p.stderr


def test_real_candidate_000_loads():
    b = load_bundle(ROOT / "evolve" / "artifacts" / "candidate-000")
    assert b.candidate_id == "candidate-000" and b.policy_text.strip()
    assert hash_directory(ROOT / "evolve" / "artifacts" / "candidate-000").startswith("sha256:")


def test_candidate_hash_prefix_and_stability(tmp_path):
    b = _bundle(tmp_path / "c")
    h1 = hash_directory(b)
    h2 = hash_directory(b)
    assert h1 == h2 and h1.startswith("sha256:") and len(h1) == 7 + 64


def test_candidate_hash_crlf_equivalent(tmp_path):
    a = _bundle(tmp_path / "a", policy="# p\n")
    b = _bundle(tmp_path / "b", policy="# p\r\n")
    assert hash_directory(a) == hash_directory(b)


def test_candidate_hash_rejects_symlink(tmp_path):
    b = _bundle(tmp_path / "c")
    target = tmp_path / "outside.txt"
    target.write_text("x", encoding="utf-8")
    link = b / "link.txt"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available on this host")
    with pytest.raises(BundleError):
        hash_directory(b)


def test_candidate_hash_rejects_empty_dir(tmp_path):
    b = _bundle(tmp_path / "c")
    (b / "empty").mkdir()
    with pytest.raises(BundleError):
        hash_directory(b)


def test_live_agent_sets_and_restores_hermes_home(monkeypatch, tmp_path):
    from bench.runner.executor import Bundle, _live_agent
    from bench.tasks.catalog import get_task
    from bench.trajectories.capture import TrajectoryWriter

    seen = {}

    class FakeAgent:
        def __init__(self, **kw):
            seen["HERMES_HOME"] = os.environ.get("HERMES_HOME")
            seen["policy"] = kw["ephemeral_system_prompt"]
            seen["cwd"] = Path.cwd()
            seen["terminal_env"] = os.environ.get("TERMINAL_ENV")
            seen["docker_mount"] = os.environ.get("TERMINAL_DOCKER_MOUNT_CWD_TO_WORKSPACE")
            seen["docker_network"] = os.environ.get("TERMINAL_DOCKER_NETWORK")
            seen["docker_volumes"] = os.environ.get("TERMINAL_DOCKER_VOLUMES")
            self.session_id = "benchmark-session"
            self.session_total_tokens = 11

        def run_conversation(self, prompt):
            from tools.terminal_tool import get_session_cwd

            seen["session_key"] = os.environ.get("HERMES_SESSION_KEY")
            seen["session_cwd"] = get_session_cwd(self.session_id)
            return {"messages": [], "completed": True, "api_calls": 2, "final_response": "ok"}

        def close(self):
            pass

    monkeypatch.setitem(sys.modules, "run_agent", SimpleNamespace(AIAgent=FakeAgent))
    monkeypatch.delenv("HERMES_HOME", raising=False)
    monkeypatch.setenv("TERMINAL_ENV", "local")
    monkeypatch.setenv("TERMINAL_CWD", str(tmp_path / "prior-cwd"))
    monkeypatch.setenv("HERMES_SESSION_KEY", "prior-session")
    monkeypatch.setattr("tools.terminal_tool.check_terminal_requirements", lambda: True)
    task = get_task("train-001-fix-off-by-one")
    bundle = Bundle("candidate-t", None, "# p\n", "deadbeef", tmp_path)
    traj = TrajectoryWriter(tmp_path / "t.jsonl")
    try:
        usage = _live_agent(task, bundle, tmp_path, model="m", provider=None,
                            timeout=5.0, max_steps=2, traj=traj)
    finally:
        traj.close()
    assert usage["tokens"] == 11 and usage["steps"] == 2
    assert seen["policy"] == bundle.policy_text
    assert seen["cwd"] == tmp_path
    assert seen["session_key"] == "benchmark-session"
    assert seen["session_cwd"] == str(tmp_path)
    assert seen["terminal_env"] == "docker"
    assert seen["docker_mount"] == "true"
    assert seen["docker_network"] == "false"
    assert seen["docker_volumes"] == "[]"
    assert seen["HERMES_HOME"] and "benchhome_" in seen["HERMES_HOME"]
    assert "HERMES_HOME" not in os.environ
    assert os.environ["TERMINAL_CWD"] == str(tmp_path / "prior-cwd")
    assert os.environ["HERMES_SESSION_KEY"] == "prior-session"
    from tools.terminal_tool import get_session_cwd

    assert get_session_cwd("benchmark-session") is None


def test_live_agent_resolves_credentials_before_isolating_home(monkeypatch, tmp_path):
    from bench.runner.executor import Bundle, _live_agent
    from bench.tasks.catalog import get_task
    from bench.trajectories.capture import TrajectoryWriter

    seen = {}

    def resolve(**kwargs):
        seen["resolve_home"] = os.environ.get("HERMES_HOME")
        return {"base_url": "https://example.test/v1", "api_key": "test-token", "api_mode": "codex_responses"}

    class FakeAgent:
        def __init__(self, **kwargs):
            seen["agent_home"] = os.environ.get("HERMES_HOME")
            seen["kwargs"] = kwargs
            self.session_total_tokens = 1

        def run_conversation(self, prompt):
            return {"messages": [], "completed": True, "api_calls": 1, "final_response": "ok"}

        def close(self):
            pass

    monkeypatch.setattr("hermes_cli.runtime_provider.resolve_runtime_provider", resolve)
    monkeypatch.setattr("tools.terminal_tool.check_terminal_requirements", lambda: True)
    monkeypatch.setitem(sys.modules, "run_agent", SimpleNamespace(AIAgent=FakeAgent))
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "user-home"))
    task = get_task("train-001-fix-off-by-one")
    bundle = Bundle("candidate-000", None, "policy text", "hash", tmp_path)
    with TrajectoryWriter(tmp_path / "trajectory.jsonl") as trajectory:
        _live_agent(task, bundle, tmp_path, "gpt-6-luna", "openai-codex", 5, 2, trajectory)
    assert seen["resolve_home"] == str(tmp_path / "user-home")
    assert seen["agent_home"] != seen["resolve_home"]
    assert seen["kwargs"]["api_key"] == "test-token"
    assert seen["kwargs"]["ephemeral_system_prompt"] == "policy text"


def test_task_id_runs_only_that_task(tmp_path):
    out = tmp_path / "o"
    p = _cli("run", "--candidate", str(_bundle(tmp_path / "c")), "--split", "train", "--repeat", "2", "--mock",
             "--task-id", "train-008-semver-sorter", "--out", str(out))
    assert p.returncode == 0, p.stderr
    names = sorted(x.name for x in (out / "reports").glob("*.json"))
    assert names == ["train-008-semver-sorter__r1.json", "train-008-semver-sorter__r2.json"]
    s = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert s["task_ids"] == ["train-008-semver-sorter"] and s["partial"] is True


def test_workflow_suite_runs_as_full_training_split(tmp_path):
    out = tmp_path / "workflow"
    result = _cli("run", "--candidate", str(_bundle(tmp_path / "c")), "--split", "train",
                  "--train-suite", "workflow", "--repeat", "2", "--workers", "2", "--mock", "--out", str(out))

    assert result.returncode == 0, result.stderr
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["train_suite"] == "workflow"
    assert summary["repeat"] == summary["workers"] == 2
    assert summary["partial"] is False
    assert "train-workflow-invoice-reconciliation" in summary["task_ids"]
    assert "train-001-fix-off-by-one" not in summary["task_ids"]
    assert {p.name for p in (out / "reports").glob("*.json")} == {
        f"{task_id}__r{repeat}.json" for task_id in summary["task_ids"] for repeat in (1, 2)
    }


def test_task_id_repeatable_keeps_manifest_order(tmp_path):
    out = tmp_path / "o"
    p = _cli("run", "--candidate", str(_bundle(tmp_path / "c")), "--split", "train", "--repeat", "1", "--mock",
             "--task-id", "train-008-semver-sorter", "--task-id", "train-002-json-normalizer", "--out", str(out))
    assert p.returncode == 0, p.stderr
    s = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert s["task_ids"] == ["train-002-json-normalizer", "train-008-semver-sorter"]


def test_task_id_unknown_exit_2(tmp_path):
    p = _cli("run", "--candidate", str(_bundle(tmp_path / "c")), "--split", "train", "--mock",
             "--task-id", "train-999-nope", "--out", str(tmp_path / "o"))
    assert p.returncode == 2 and "train-999-nope" in p.stderr


def test_task_id_heldout_id_cannot_run_under_train_and_is_not_leaked(tmp_path):
    p = _cli("run", "--candidate", str(_bundle(tmp_path / "c")), "--split", "train", "--mock",
             "--task-id", "heldout-001-interval-merger", "--out", str(tmp_path / "o"))
    assert p.returncode == 2
    assert "heldout-002" not in p.stderr and "heldout-003" not in p.stderr


def test_task_id_heldout_still_needs_gate(tmp_path):
    p = _cli("run", "--candidate", str(_bundle(tmp_path / "c")), "--split", "heldout", "--mock",
             "--task-id", "heldout-001-interval-merger", "--out", str(tmp_path / "o"))
    assert p.returncode == 2 and "sealed" in p.stderr


def test_exit_0_when_tasks_fail_but_none_error(tmp_path):
    out = tmp_path / "o"
    p = _cli("run", "--candidate", str(_bundle(tmp_path / "c")), "--split", "train", "--repeat", "1", "--mock",
             "--out", str(out))
    s = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert s["error_or_timeout"] == 0 and p.returncode == 0


def test_exit_1_when_a_task_errors(tmp_path, monkeypatch):
    import bench.runner.executor as ex
    from bench.__main__ import main

    def boom(*a, **k):
        raise RuntimeError("agent crashed")

    monkeypatch.setattr(ex, "_mock_agent", boom)
    out = tmp_path / "o"
    rc = main(["run", "--candidate", str(_bundle(tmp_path / "c")), "--split", "train", "--repeat", "1",
               "--mock", "--task-id", "train-008-semver-sorter", "--out", str(out)])
    assert rc == 1
    r = json.loads(next((out / "reports").glob("*.json")).read_text(encoding="utf-8"))
    assert r["outcome"] == "error" and "RuntimeError" in r["failure_reason"]
    s = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert s["error_or_timeout"] == 1 and s["finished_at"]


def test_error_attribution_agent_vs_harness(tmp_path, monkeypatch):
    import bench.runner.executor as ex
    from bench.__main__ import main

    def run_once(name):
        out = tmp_path / name
        main(["run", "--candidate", str(_bundle(tmp_path / ("c" + name))), "--split", "train", "--repeat", "1",
              "--mock", "--task-id", "train-008-semver-sorter", "--out", str(out)])
        return json.loads(next((out / "reports").glob("*.json")).read_text(encoding="utf-8"))

    def boom(*a, **k):
        raise RuntimeError("x")

    with monkeypatch.context() as m:
        m.setattr(ex, "_mock_agent", boom)
        r = run_once("agent")
    assert r["outcome"] == "error" and r["failure_reason"].startswith("[mock] RuntimeError")
    with monkeypatch.context() as m:
        m.setattr(ex, "validate_task", boom)
        r = run_once("harness")
    assert r["outcome"] == "error" and r["failure_reason"].startswith("[harness] RuntimeError")


def test_temperature_out_of_range_exit_2(tmp_path):
    p = _cli("run", "--candidate", str(_bundle(tmp_path / "c")), "--split", "train", "--mock",
             "--temperature", "5", "--out", str(tmp_path / "o"))
    assert p.returncode == 2 and "--temperature" in p.stderr
    assert not (tmp_path / "o").exists()


def test_temperature_recorded_in_summary(tmp_path):
    for name, extra, want in (("a", ["--temperature", "0"], 0.0), ("b", [], None)):
        out = tmp_path / name
        p = _cli("run", "--candidate", str(_bundle(tmp_path / ("c" + name))), "--split", "train", "--repeat", "1",
                 "--mock", "--task-id", "train-008-semver-sorter", "--out", str(out), *extra)
        assert p.returncode == 0, p.stderr
        s = json.loads((out / "summary.json").read_text(encoding="utf-8"))
        assert s["temperature_requested"] == want


def test_live_agent_passes_temperature_via_request_overrides(monkeypatch, tmp_path):
    from bench.runner.executor import Bundle, _live_agent
    from bench.tasks.catalog import get_task
    from bench.trajectories.capture import TrajectoryWriter

    seen = []

    class FakeAgent:
        def __init__(self, **kw):
            seen.append(kw)
            self.session_total_tokens = 1

        def run_conversation(self, prompt):
            return {"messages": [], "completed": True, "api_calls": 1, "final_response": "ok"}

        def close(self):
            pass

    monkeypatch.setitem(sys.modules, "run_agent", SimpleNamespace(AIAgent=FakeAgent))
    monkeypatch.setattr("tools.terminal_tool.check_terminal_requirements", lambda: True)
    task = get_task("train-001-fix-off-by-one")
    bundle = Bundle("candidate-t", None, "# p\n", "deadbeef", tmp_path)
    for temp in (0.0, None):
        traj = TrajectoryWriter(tmp_path / f"t{temp}.jsonl")
        try:
            _live_agent(task, bundle, tmp_path, model="m", provider=None, timeout=5.0, max_steps=2,
                        traj=traj, temperature=temp)
        finally:
            traj.close()
    assert seen[0]["request_overrides"] == {"temperature": 0.0}
    assert "request_overrides" not in seen[1]
