"""Manual candidate command records identity and provenance without scoring it."""
import json
from pathlib import Path

from evolve.candidate import policy_text_hash
from evolve.lineage.store import LineageStore
from evolve.make_candidate import create_candidate
from evolve.records import baseline_record
from evolve.results import EvaluationResult, TaskRun
from evolve.versioning import hash_directory, is_sealed


def baseline(artifacts: Path, state: Path):
    folder = artifacts / "candidate-000"
    folder.mkdir(parents=True)
    (folder / "bundle.json").write_text(json.dumps({
        "candidate_id": "candidate-000", "parent_id": None,
        "description": "baseline", "policy_file": "policy.md",
    }), encoding="utf-8")
    (folder / "policy.md").write_text("- Original rule\n", encoding="utf-8")
    result = EvaluationResult((TaskRun("train-001-x", 1, "passed", True, 10, 1, 1.0, None),),
                              source="bench/runs/base/reports/")
    store = LineageStore(state / "lineage.jsonl")
    store.append(baseline_record("candidate-000", hash_directory(folder),
                                 policy_text_hash("- Original rule\n"), result))


def test_command_creates_hashed_child_diff_and_not_evaluated_lineage(tmp_path):
    artifacts, state = tmp_path / "artifacts", tmp_path / "state"
    baseline(artifacts, state)
    result = create_candidate(artifacts, state, "- Original rule\n- Added rule\n", "Add one rule")
    child = artifacts / "candidate-001"
    record = LineageStore(state / "lineage.jsonl").get("candidate-001")
    assert result["artifact_hash"] == hash_directory(child)
    assert is_sealed(child)
    assert (state / "diffs" / "candidate-001.patch").is_file()
    assert record["evaluation_status"] == "not_evaluated"
    assert record["decision_reason"] == "not_evaluated_manual_candidate"
    assert record["artifact_hash"] == result["artifact_hash"]
    assert record["policy_hash"] == policy_text_hash("- Original rule\n- Added rule\n")


def test_command_refuses_to_create_without_an_accepted_baseline(tmp_path):
    artifacts, state = tmp_path / "artifacts", tmp_path / "state"
    artifacts.mkdir()
    try:
        create_candidate(artifacts, state, "policy\n", "add rule")
    except ValueError as error:
        assert "accepted baseline" in str(error)
    else:
        raise AssertionError("candidate creation must require a recorded parent")
