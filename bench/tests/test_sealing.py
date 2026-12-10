"""Held-out sealing audit: nothing the variation side runs may load held-out tasks."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from bench.tasks.catalog import HELDOUT_ENV, list_tasks_for_split

ROOT = Path(__file__).resolve().parents[2]


def _env():
    return {k: v for k, v in os.environ.items() if k != HELDOUT_ENV}


def _bundle(d: Path):
    d.mkdir(parents=True, exist_ok=True)
    (d / "bundle.json").write_text(json.dumps({"candidate_id": "candidate-t", "parent_id": None,
                                               "description": "t", "policy_file": "policy.md"}), encoding="utf-8")
    (d / "policy.md").write_text("# p\n", encoding="utf-8")
    return d


@pytest.mark.parametrize("suite", ["classic", "workflow"])
def test_train_run_never_reads_heldout(tmp_path, suite):
    code = """
import sys
from bench.__main__ import main
from bench.tasks.catalog import train_manifest_path
from evolve.proposal import train_task_ids_from_manifest

def fence(event, args):
    if event == 'open' and isinstance(args[0], str) and args[0].endswith('heldout_manifest.json'):
        raise AssertionError('Training attempted to open the held-out manifest')

sys.addaudithook(fence)
candidate, out, suite = sys.argv[1:]
assert train_task_ids_from_manifest(train_manifest_path(suite))
rc = main(['run', '--candidate', candidate, '--split', 'train', '--train-suite', suite,
           '--repeat', '1', '--mock', '--out', out])
print(rc, 'bench.tasks.heldout' in sys.modules)
"""
    p = subprocess.run([sys.executable, "-c", code, str(_bundle(tmp_path / "c")), str(tmp_path / "o"), suite],
                       cwd=str(ROOT), env=_env(), capture_output=True, text=True, timeout=120, check=False)
    assert p.returncode == 0, p.stderr
    assert p.stdout.split()[-2:] == ["0", "False"], p.stdout


def test_blocked_heldout_attempt_does_not_load_heldout_module():
    code = ("import sys\n"
            "from bench.tasks.catalog import list_tasks_for_split\n"
            "try:\n    list_tasks_for_split('heldout')\nexcept PermissionError:\n    print('blocked')\n"
            "print('bench.tasks.heldout' in sys.modules)\n")
    p = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), env=_env(), capture_output=True, text=True, timeout=60, check=False)
    assert p.returncode == 0, p.stderr
    assert p.stdout.split() == ["blocked", "False"], p.stdout


@pytest.mark.parametrize("suite", ["classic", "workflow"])
def test_train_manifest_and_catalog_never_list_heldout_ids(suite):
    tasks = list_tasks_for_split("train", suite=suite)
    assert all(task.split == "train" and task.task_id.startswith("train-") for task in tasks)
