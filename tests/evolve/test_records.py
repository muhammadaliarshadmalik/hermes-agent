"""Tests for evolve.records (B2): building lineage records.

Run from the repo root:
    python -m uv run pytest tests/evolve/test_records.py -v
"""

import json
from pathlib import Path

import pytest

from evolve.acceptance import Decision
from evolve.lineage.store import RECORD_KEYS, LineageStore, validate_record
from evolve.records import baseline_record, evaluated_record, not_evaluated_record, utc_now
from evolve.results import EvaluationResult, TaskRun

HASH_A = "sha256:" + "a" * 64
HASH_B = "sha256:" + "b" * 64
STAMP = "2026-11-20T10:00:00Z"
SCHEMA = Path(__file__).resolve().parents[2] / "interfaces" / "lineage_record.v1.schema.json"


def sample_result(source="bench/runs/run-1/reports/", passes=2, total=3):
    runs = tuple(
        TaskRun("t", i, "passed" if i <= passes else "failed", i <= passes, 10, 1, 1.0,
                None if i <= passes else "no")
        for i in range(1, total + 1)
    )
    return EvaluationResult(runs, source=source)


def decision(accepted=True, status="completed", reason="accepted_improved", score=0.8):
    return Decision(accepted, status, reason, 5, 8, 3, 3, (), 0, 0, score)


def test_utc_now_is_a_timezone_aware_iso_string():
    stamp = utc_now()
    assert stamp.endswith("Z") and len(stamp) == 20
    validate_record(baseline_record("candidate-000", HASH_A, HASH_A, sample_result(), stamp))


def test_baseline_record():
    record = baseline_record("candidate-000", HASH_A, HASH_B, sample_result(), STAMP)
    validate_record(record)
    assert list(record) == list(RECORD_KEYS)
    assert record["parent_id"] is None and record["diff_ref"] is None
    assert record["accepted"] is True and record["decision_reason"] == "baseline"
    assert record["score"] == pytest.approx(2 / 3)
    assert record["score_report_refs"] == ["bench/runs/run-1/reports/"]
    assert record["learning_tokens"] == 0 and record["score_split"] == "train"


def test_an_accepted_record():
    record = evaluated_record(
        "candidate-001", "candidate-000", HASH_A, HASH_B, "diffs/candidate-001.patch",
        sample_result(), decision(), 321, STAMP,
    )
    validate_record(record)
    assert record["accepted"] is True and record["score"] == 0.8
    assert record["learning_tokens"] == 321 and record["diff_ref"] == "diffs/candidate-001.patch"


def test_a_rejected_record_keeps_its_score_and_reason():
    rejected = decision(False, reason="rejected_regression: task_07", score=0.4)
    record = evaluated_record(
        "candidate-002", "candidate-000", HASH_A, HASH_B, None, sample_result(), rejected, 5, STAMP
    )
    validate_record(record)
    assert record["accepted"] is False and record["score"] == 0.4
    assert record["decision_reason"] == "rejected_regression: task_07"


def test_a_crashed_record_has_no_score_and_no_references():
    crashed = decision(False, "crashed", "crashed_infrastructure", None)
    record = evaluated_record(
        "candidate-003", "candidate-000", HASH_A, HASH_B, None, sample_result(), crashed, 5, STAMP
    )
    validate_record(record)
    assert record["score"] is None and record["score_report_refs"] == []
    assert record["evaluation_status"] == "crashed" and record["accepted"] is False


def test_a_not_evaluated_record():
    record = not_evaluated_record(
        "candidate-004", "candidate-000", "rejected_duplicate", policy_hash=HASH_B,
        learning_tokens=40, created_at=STAMP,
    )
    validate_record(record)
    assert record["evaluation_status"] == "not_evaluated" and record["accepted"] is False
    assert record["score"] is None and record["score_report_refs"] == []
    assert record["artifact_hash"] is None and record["policy_hash"] == HASH_B


def test_a_not_evaluated_record_without_any_hashes_is_valid():
    record = not_evaluated_record("candidate-005", "candidate-000", "rejected_invalid_patch")
    validate_record(record)
    assert record["policy_hash"] is None and record["learning_tokens"] == 0


def test_a_result_without_a_source_cannot_be_referenced():
    nameless = sample_result(source="")
    with pytest.raises(ValueError):
        baseline_record("candidate-000", HASH_A, HASH_A, nameless, STAMP)


def test_built_records_are_accepted_by_the_store_in_order(tmp_path):
    store = LineageStore(tmp_path / "lineage.jsonl")
    store.append(baseline_record("candidate-000", HASH_A, HASH_A, sample_result(), STAMP))
    store.append(
        evaluated_record("candidate-001", "candidate-000", HASH_B, HASH_B, "diffs/x.patch",
                         sample_result(), decision(), 10, STAMP)
    )
    store.append(not_evaluated_record("candidate-002", "candidate-001", "rejected_duplicate",
                                      policy_hash=HASH_B, created_at=STAMP))
    assert [r["candidate_id"] for r in store.records()] == [
        "candidate-000", "candidate-001", "candidate-002"
    ]


def test_every_builder_output_matches_the_json_schema_file():
    jsonschema = pytest.importorskip("jsonschema")
    if not SCHEMA.is_file():
        pytest.skip("interfaces/lineage_record.v1.schema.json is not in the repo yet")
    validator = jsonschema.Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8")))
    crashed = decision(False, "crashed", "crashed_infrastructure", None)
    records = [
        baseline_record("candidate-000", HASH_A, HASH_A, sample_result(), STAMP),
        evaluated_record("candidate-001", "candidate-000", HASH_A, HASH_B, "d", sample_result(),
                         decision(), 1, STAMP),
        evaluated_record("candidate-002", "candidate-000", HASH_A, HASH_B, None, sample_result(),
                         crashed, 1, STAMP),
        not_evaluated_record("candidate-003", "candidate-000", "rejected_scope_violation"),
        not_evaluated_record("candidate-004", "candidate-000", "rejected_duplicate",
                             policy_hash=HASH_B),
    ]
    for record in records:
        assert list(validator.iter_errors(record)) == []