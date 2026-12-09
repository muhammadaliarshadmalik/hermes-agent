"""The development probes reject seeded defects and accept objective fixes."""

import json

import pytest

from bench.tasks.catalog import prepare_workspace
from bench.tasks.procedural_discrimination import CASES
from bench.tasks.validators import validate_task
from evolve.workspace_curriculum import config_variant, curriculum
from evolve.workspace_refinement import _seed_trials
from evolve.workspace_transfer import TRANSFER


SOLUTIONS = {
    "sqlite": ("migrate.py", """
import sqlite3
with sqlite3.connect('app.db') as db:
    cols = {row[1] for row in db.execute('PRAGMA table_info(users)')}
    if 'active' not in cols:
        db.execute('ALTER TABLE users ADD COLUMN active INTEGER NOT NULL DEFAULT 1')
    index = [row[2] for row in db.execute('PRAGMA index_info(users_email)')]
    if index != ['email']:
        db.execute('DROP INDEX IF EXISTS users_email')
        db.execute('CREATE INDEX users_email ON users(email)')
"""),
    "python": ("quarry/cli.py", "from .settings import LIMIT\ndef limit():\n    return LIMIT\n"),
    "config": ("migrate.py", """
import json
from pathlib import Path
p = Path('settings.json')
data = json.loads(p.read_text())
server = data['server']
if 'timeout' in server:
    legacy = server.pop('timeout')
    if 'timeout_ms' not in server:
        if type(legacy) is not int or legacy < 0:
            raise SystemExit(1)
        server['timeout_ms'] = legacy * 1000
    p.write_text(json.dumps(data))
"""),
}


@pytest.mark.parametrize("family", SOLUTIONS)
def test_workspace_case_checks_actual_state(family, tmp_path):
    task = CASES[family]
    broken = prepare_workspace(task, tmp_path / "broken")
    assert not validate_task(task, broken).passed
    workspace = prepare_workspace(task, tmp_path / "repaired")
    name, code = SOLUTIONS[family]
    (workspace / name).write_text(code, encoding="utf-8")
    result = validate_task(task, workspace)
    assert result.passed, result.reason


@pytest.mark.parametrize("family", SOLUTIONS)
def test_workspace_learning_stages_start_with_scored_defects(family, tmp_path):
    cases = curriculum(family)
    assert len({task.task_id for task in cases.values()}) == len(cases)
    assert len({tuple(task.files.items()) for task in cases.values()}) == len(cases)
    for stage, task in cases.items():
        workspace = prepare_workspace(task, tmp_path / stage)
        result = validate_task(task, workspace)
        assert not result.passed
        expected = "sqlite3.OperationalError: duplicate column name:" if family == "sqlite" else "AssertionError:"
        assert result.reason.startswith(expected), (stage, result.reason)


def test_frozen_seed_evidence_replays_only_completed_exact_matches(tmp_path):
    task = CASES["config"]
    source = tmp_path / "evidence.json"
    source.write_text(json.dumps({
        "family": "config", "provider": "openai-codex", "model": "gpt-6-luna", "prompt": task.prompt,
        "reports": [{"body": "original", "report": {"task_id": task.task_id, "outcome": state}}
                    for state in ("passed", "timeout", "failed")]
                   + [{"body": "other", "report": {"task_id": task.task_id, "outcome": "passed"}}],
    }), encoding="utf-8")
    selected = _seed_trials(source, ("config", "openai-codex", "gpt-6-luna"), task, "original")
    assert [row["outcome"] for row in selected] == ["passed", "failed"]
    with pytest.raises(ValueError, match="different workspace or model"):
        _seed_trials(source, ("config", "openai-codex", "another-model"), task, "original")


@pytest.mark.parametrize("family", TRANSFER)
def test_independent_transfer_cases_detect_seeded_defects(family, tmp_path):
    tasks = TRANSFER[family]
    assert len({task.task_id for task in tasks}) == 2
    for task in tasks:
        result = validate_task(task, prepare_workspace(task, tmp_path / task.task_id))
        assert not result.passed
        assert result.reason.startswith("AssertionError:"), result.reason


def test_config_development_feedback_identifies_invalid_type(tmp_path):
    task = curriculum("config")["development"]
    workspace = prepare_workspace(task, tmp_path / "migration")
    _, fixed = SOLUTIONS["config"]
    fixed = fixed.replace("timeout_ms", "delay_ms").replace("timeout", "delay_seconds").replace("'server'", "'worker'")
    (workspace / "migrate.py").write_text(fixed, encoding="utf-8")
    assert validate_task(task, workspace).passed
    permissive = fixed.replace("type(legacy) is not int", "type(legacy) not in (int, float)")
    (workspace / "migrate.py").write_text(permissive, encoding="utf-8")
    result = validate_task(task, workspace)
    assert not result.passed
    assert result.reason == "AssertionError: invalid legacy input (float) exited zero"


@pytest.mark.parametrize(("phase", "section", "legacy", "target", "multiplier"), [
    ("promotion", "storage", "retention_days", "retention_hours", 24),
    ("unseen", "sync", "interval_minutes", "interval_seconds", 60),
])
def test_config_variants_enforce_their_own_units_and_state(
    phase, section, legacy, target, multiplier, tmp_path,
):
    task = config_variant(phase, section, legacy, target, multiplier)
    workspace = prepare_workspace(task, tmp_path / phase)
    name, solution = SOLUTIONS["config"]
    solution = (solution.replace("timeout_ms", target).replace("timeout", legacy)
                .replace("'server'", repr(section)).replace("1000", str(multiplier)))
    (workspace / name).write_text(solution, encoding="utf-8")
    result = validate_task(task, workspace)
    assert result.passed, result.reason
