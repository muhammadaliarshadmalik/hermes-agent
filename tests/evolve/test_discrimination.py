"""The development probes reject seeded defects and accept objective fixes."""

import pytest

from bench.tasks.catalog import prepare_workspace
from bench.tasks.procedural_discrimination import CASES
from bench.tasks.validators import validate_task
from evolve.workspace_refinement import _variant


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


@pytest.mark.parametrize(("phase", "section", "legacy", "target", "multiplier"), [
    ("promotion", "storage", "retention_days", "retention_hours", 24),
    ("unseen", "sync", "interval_minutes", "interval_seconds", 60),
])
def test_config_variants_enforce_their_own_units_and_state(
    phase, section, legacy, target, multiplier, tmp_path,
):
    task = _variant(phase, section, legacy, target, multiplier)
    workspace = prepare_workspace(task, tmp_path / phase)
    name, solution = SOLUTIONS["config"]
    solution = (solution.replace("timeout_ms", target).replace("timeout", legacy)
                .replace("'server'", repr(section)).replace("1000", str(multiplier)))
    (workspace / name).write_text(solution, encoding="utf-8")
    result = validate_task(task, workspace)
    assert result.passed, result.reason
