"""Tests for evolve.lineage.store (B2): the append-only lineage store.

The eight required cases are marked CASE 1 to CASE 8. Run from the repo root:
    python -m uv run pytest tests/evolve/test_lineage_store.py -v
"""

import copy
import json
from datetime import datetime
from pathlib import Path

import pytest

from evolve.lineage.store import RECORD_KEYS, LineageError, LineageStore, validate_record

HASH_A = "sha256:" + "a" * 64
HASH_B = "sha256:" + "b" * 64
SCHEMA = Path(__file__).resolve().parents[2] / "interfaces" / "lineage_record.v1.schema.json"


def baseline(**changes):
    record = {
        "schema_version": 1,
        "candidate_id": "candidate-000",
        "parent_id": None,
        "artifact_hash": HASH_A,
        "policy_hash": HASH_A,
        "diff_ref": None,
        "score_report_refs": ["bench/runs/base/reports/"],
        "score": 0.5,
        "score_split": "train",
        "evaluation_status": "completed",
        "accepted": True,
        "decision_reason": "baseline",
        "created_at": "2026-11-20T10:00:00Z",
        "learning_tokens": 0,
    }
    record.update(changes)
    return record


def child(candidate_id="candidate-001", parent_id="candidate-000", **changes):
    record = baseline(
        candidate_id=candidate_id,
        parent_id=parent_id,
        artifact_hash=HASH_B,
        policy_hash=HASH_B,
        diff_ref=f"diffs/{candidate_id}.patch",
        score=0.7,
        accepted=True,
        decision_reason="accepted_improved",
        learning_tokens=100,
    )
    record.update(changes)
    return record


def rejected(candidate_id, parent_id="candidate-000", reason="rejected_tie", **changes):
    return child(candidate_id, parent_id, accepted=False, decision_reason=reason, **changes)


def crashed(candidate_id, parent_id="candidate-000"):
    return child(
        candidate_id,
        parent_id,
        evaluation_status="crashed",
        accepted=False,
        score=None,
        score_report_refs=[],
        decision_reason="crashed_infrastructure",
    )


def not_evaluated(candidate_id, parent_id="candidate-000", reason="rejected_scope_violation"):
    return child(
        candidate_id,
        parent_id,
        evaluation_status="not_evaluated",
        accepted=False,
        score=None,
        score_report_refs=[],
        artifact_hash=None,
        policy_hash=None,
        diff_ref=None,
        decision_reason=reason,
    )


@pytest.fixture
def path(tmp_path):
    return tmp_path / "state" / "lineage.jsonl"


@pytest.fixture
def store(path):
    s = LineageStore(path)
    s.append(baseline())
    return s


# --- CASE 1: records survive closing and reopening ---------------------------


def test_case_1_records_survive_closing_and_reopening(path):
    first = LineageStore(path)
    first.append(baseline())
    first.append(child("candidate-001"))
    first.append(rejected("candidate-002", "candidate-001"))
    expected = first.records()
    del first

    reopened = LineageStore(path)
    assert reopened.records() == expected
    assert len(reopened) == 3
    assert reopened.current_parent()["candidate_id"] == "candidate-001"
    reopened.append(child("candidate-003", "candidate-001"))
    assert [r["candidate_id"] for r in LineageStore(path).records()] == [
        "candidate-000",
        "candidate-001",
        "candidate-002",
        "candidate-003",
    ]


def test_no_file_is_created_until_the_first_append(path):
    store = LineageStore(path)
    assert not path.exists()
    assert store.records() == []
    assert store.current_parent() is None
    store.append(baseline())
    assert path.exists()


# --- CASE 2: append-only -----------------------------------------------------


def test_case_2_existing_lines_are_never_changed(store, path):
    before = path.read_bytes()
    store.append(child("candidate-001"))
    after = path.read_bytes()
    assert after.startswith(before)
    assert after[len(before) :].count(b"\n") == 1
    store.append(rejected("candidate-002", "candidate-001"))
    assert path.read_bytes().startswith(after)


def test_case_2_the_store_has_no_way_to_update_or_delete(store):
    for name in ("update", "delete", "remove", "pop", "clear", "replace", "__setitem__"):
        assert not hasattr(store, name)


def test_case_2_changing_returned_copies_does_not_change_the_store(store):
    store.records()[0]["accepted"] = False
    store.get("candidate-000")["score"] = 0.0
    store.current_parent()["decision_reason"] = "hacked"
    assert store.get("candidate-000")["accepted"] is True
    assert store.get("candidate-000")["score"] == 0.5
    assert store.current_parent()["decision_reason"] == "baseline"


def test_each_record_is_one_json_line_in_schema_key_order(store, path):
    shuffled = dict(reversed(list(child("candidate-001").items())))
    store.append(shuffled)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert list(json.loads(lines[1])) == list(RECORD_KEYS)


# --- CASE 3: parent and child links ------------------------------------------


def test_case_3_a_child_needs_an_existing_accepted_parent(store):
    with pytest.raises(LineageError):
        store.append(child("candidate-001", "candidate-099"))
    store.append(rejected("candidate-002"))
    with pytest.raises(LineageError):
        store.append(child("candidate-003", "candidate-002"))  # parent was rejected
    assert len(store) == 2


def test_case_3_a_non_baseline_record_needs_a_parent(store):
    with pytest.raises(LineageError):
        store.append(child("candidate-001", None))


def test_case_3_the_first_record_must_be_the_baseline(path):
    store = LineageStore(path)
    with pytest.raises(LineageError):
        store.append(child("candidate-001"))
    with pytest.raises(LineageError):
        store.append(baseline(accepted=False, decision_reason="rejected_tie"))
    with pytest.raises(LineageError):
        store.append(baseline(decision_reason="accepted_improved"))
    assert not path.exists()


def test_case_3_only_one_baseline_is_allowed(store):
    with pytest.raises(LineageError):
        store.append(baseline(candidate_id="candidate-005"))


def test_case_3_children_of_and_chain_links(store):
    store.append(child("candidate-001"))
    store.append(rejected("candidate-002", "candidate-001"))
    store.append(child("candidate-003", "candidate-001"))
    assert [r["candidate_id"] for r in store.children_of("candidate-001")] == [
        "candidate-002",
        "candidate-003",
    ]
    assert store.children_of("candidate-000")[0]["candidate_id"] == "candidate-001"
    for record in store.records():
        if record["parent_id"] is not None:
            assert store.get(record["parent_id"])["accepted"] is True


def test_case_3_a_file_with_a_broken_link_is_refused_on_load(path):
    lines = [baseline(), child("candidate-001", "candidate-077")]
    path.parent.mkdir(parents=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in lines), encoding="utf-8")
    with pytest.raises(LineageError):
        LineageStore(path)


# --- CASE 4: duplicate candidate ids -----------------------------------------


def test_case_4_a_duplicate_candidate_id_is_rejected_and_nothing_is_written(store, path):
    store.append(child("candidate-001"))
    before = path.read_bytes()
    with pytest.raises(LineageError):
        store.append(rejected("candidate-001", "candidate-001"))
    with pytest.raises(LineageError):
        store.append(child("candidate-000"))
    assert path.read_bytes() == before
    assert len(store) == 2


# --- CASE 5: rejected, crashed and not_evaluated records ---------------------


def test_case_5_every_kind_of_outcome_is_recorded(store):
    store.append(rejected("candidate-001", reason="rejected_regression: task_07"))
    store.append(crashed("candidate-002"))
    store.append(not_evaluated("candidate-003"))
    store.append(not_evaluated("candidate-004", reason="rejected_duplicate"))
    statuses = {r["candidate_id"]: r["evaluation_status"] for r in store.records()}
    assert statuses == {
        "candidate-000": "completed",
        "candidate-001": "completed",
        "candidate-002": "crashed",
        "candidate-003": "not_evaluated",
        "candidate-004": "not_evaluated",
    }
    stats = store.stats()
    assert (stats["proposals"], stats["accepted"], stats["rejected"]) == (4, 0, 4)
    assert (stats["crashed"], stats["not_evaluated"]) == (1, 2)
    assert stats["rejection_rate"] == 1.0


def test_case_5_status_rules_are_enforced(store):
    bad = [
        crashed("candidate-001") | {"accepted": True},
        crashed("candidate-001") | {"score": 0.3},
        crashed("candidate-001") | {"artifact_hash": None},
        not_evaluated("candidate-001") | {"accepted": True},
        not_evaluated("candidate-001") | {"score": 0.2},
        not_evaluated("candidate-001") | {"score_report_refs": ["x"]},
        child("candidate-001") | {"score": None},
        child("candidate-001") | {"score_report_refs": []},
        child("candidate-001") | {"artifact_hash": None},
        child("candidate-001") | {"policy_hash": None},
    ]
    for record in bad:
        with pytest.raises(LineageError):
            store.append(record)
    assert len(store) == 1


def test_a_not_evaluated_record_may_carry_a_policy_hash_for_duplicates(store):
    duplicate = not_evaluated("candidate-001", reason="rejected_duplicate")
    store.append(duplicate | {"policy_hash": HASH_A})
    assert HASH_A in store.policy_hashes()


def test_stats_with_accepted_and_rejected(store):
    store.append(child("candidate-001", learning_tokens=300))
    store.append(rejected("candidate-002", "candidate-001", learning_tokens=100))
    store.append(rejected("candidate-003", "candidate-001", learning_tokens=200))
    stats = store.stats()
    assert stats["proposals"] == 3
    assert stats["rejection_rate"] == pytest.approx(2 / 3)
    assert stats["learning_tokens"] == 600
    assert stats["learning_tokens_per_accepted"] == 600


def test_stats_on_a_baseline_only_store(store):
    stats = store.stats()
    assert stats["rejection_rate"] is None
    assert stats["learning_tokens_per_accepted"] is None


# --- CASE 6: the current accepted parent -------------------------------------


def test_case_6_current_parent_is_the_latest_accepted_record(store):
    assert store.current_parent()["candidate_id"] == "candidate-000"
    store.append(child("candidate-001"))
    assert store.current_parent()["candidate_id"] == "candidate-001"
    store.append(rejected("candidate-002", "candidate-001"))
    store.append(crashed("candidate-003", "candidate-001"))
    store.append(not_evaluated("candidate-004", "candidate-001"))
    assert store.current_parent()["candidate_id"] == "candidate-001"
    store.append(child("candidate-005", "candidate-001"))
    assert store.current_parent()["candidate_id"] == "candidate-005"


def test_case_6_get_returns_none_for_unknown_ids(store):
    assert store.get("candidate-404") is None


# --- CASE 7: a half-written last line ----------------------------------------


def test_case_7_a_truncated_last_line_is_ignored_and_earlier_records_survive(store, path):
    store.append(child("candidate-001"))
    good = path.read_bytes()
    line = (json.dumps(child("candidate-002", "candidate-001")) + "\n").encode("utf-8")
    path.write_bytes(good + line[: len(line) // 2])

    reopened = LineageStore(path)
    assert [r["candidate_id"] for r in reopened.records()] == ["candidate-000", "candidate-001"]
    assert reopened.skipped_tail == line[: len(line) // 2]
    assert path.read_bytes() == good + line[: len(line) // 2]  # nothing deleted until an append


def test_case_7_the_next_append_trims_the_tail_and_keeps_it_in_a_partial_file(store, path):
    store.append(child("candidate-001"))
    good = path.read_bytes()
    broken = b'{"schema_version":1,"candidate_id":"candidate-0'
    path.write_bytes(good + broken)

    reopened = LineageStore(path)
    reopened.append(child("candidate-002", "candidate-001"))
    assert reopened.skipped_tail is None
    assert path.read_bytes().startswith(good)
    assert [r["candidate_id"] for r in LineageStore(path).records()] == [
        "candidate-000",
        "candidate-001",
        "candidate-002",
    ]
    partial = path.with_name(path.name + ".partial")
    assert partial.read_bytes() == broken + b"\n"


def test_case_7_a_complete_last_line_missing_only_its_newline_is_kept(store, path):
    line = json.dumps(child("candidate-001"))
    path.write_bytes(path.read_bytes() + line.encode("utf-8"))  # no trailing newline
    reopened = LineageStore(path)
    assert [r["candidate_id"] for r in reopened.records()] == ["candidate-000", "candidate-001"]
    assert reopened.skipped_tail is None
    reopened.append(child("candidate-002", "candidate-001"))
    again = LineageStore(path)
    assert [r["candidate_id"] for r in again.records()] == [
        "candidate-000",
        "candidate-001",
        "candidate-002",
    ]
    assert path.read_bytes().count(b"\n") == 3


def test_case_7_corruption_in_the_middle_is_an_error_not_silently_skipped(store, path):
    store.append(child("candidate-001"))
    lines = path.read_text(encoding="utf-8").splitlines()
    lines.insert(1, "{garbage")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(LineageError):
        LineageStore(path)


def test_blank_lines_are_ignored(store, path):
    path.write_bytes(path.read_bytes() + b"\n\n")
    assert len(LineageStore(path)) == 1


# --- CASE 8: held-out scores are refused -------------------------------------


def test_case_8_held_out_scores_are_refused(store, path):
    before = path.read_bytes()
    with pytest.raises(LineageError):
        store.append(child("candidate-001", score_split="heldout"))
    with pytest.raises(LineageError):
        store.append(child("candidate-001") | {"heldout_score": 0.9})
    with pytest.raises(LineageError):
        store.append(child("candidate-001", score_split="test"))
    assert path.read_bytes() == before


def test_case_8_a_file_containing_a_held_out_record_is_refused_on_load(path):
    path.parent.mkdir(parents=True)
    lines = [baseline(), child("candidate-001", score_split="heldout")]
    path.write_text("".join(json.dumps(r) + "\n" for r in lines), encoding="utf-8")
    with pytest.raises(LineageError):
        LineageStore(path)


# --- record validation -------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"schema_version": 2},
        {"schema_version": True},
        {"schema_version": "1"},
        {"candidate_id": ""},
        {"candidate_id": 5},
        {"parent_id": ""},
        {"parent_id": 7},
        {"artifact_hash": "abc"},
        {"artifact_hash": "sha256:" + "A" * 64},
        {"policy_hash": "sha256:" + "a" * 63},
        {"diff_ref": 5},
        {"score_report_refs": "x"},
        {"score_report_refs": [""]},
        {"score_report_refs": [1]},
        {"score": 1.5},
        {"score": -0.1},
        {"score": True},
        {"score": "0.5"},
        {"evaluation_status": "maybe"},
        {"accepted": 1},
        {"accepted": "yes"},
        {"decision_reason": ""},
        {"decision_reason": None},
        {"created_at": "yesterday"},
        {"created_at": "2026-11-20T10:00:00"},
        {"created_at": 12345},
        {"learning_tokens": -1},
        {"learning_tokens": 1.5},
        {"learning_tokens": True},
    ],
)
def test_invalid_field_values_are_rejected(path, change):
    store = LineageStore(path)
    with pytest.raises(LineageError):
        store.append(baseline(**change))
    assert not path.exists()


@pytest.mark.parametrize("key", RECORD_KEYS)
def test_every_field_is_required(path, key):
    record = baseline()
    del record[key]
    with pytest.raises(LineageError):
        LineageStore(path).append(record)


def test_extra_fields_and_non_objects_are_rejected(path):
    with pytest.raises(LineageError):
        LineageStore(path).append(baseline(extra=1))
    for junk in (None, [], "text", 5):
        with pytest.raises(LineageError):
            validate_record(junk)


def test_valid_timestamp_forms_are_accepted():
    for stamp in ("2026-11-20T10:00:00Z", "2026-11-20T10:00:00+00:00", "2026-11-20T10:00:00.5Z"):
        validate_record(baseline(created_at=stamp))


def test_unicode_in_text_fields_round_trips(path):
    store = LineageStore(path)
    store.append(baseline(decision_reason="baseline"))
    store.append(child("candidate-001", decision_reason="accepted_improved: añadir regla ✓"))
    assert LineageStore(path).get("candidate-001")["decision_reason"].endswith("✓")


def test_a_failed_append_changes_nothing_in_memory(store):
    with pytest.raises(LineageError):
        store.append(child("candidate-001", score=9))
    assert len(store) == 1
    store.append(child("candidate-001"))
    assert len(store) == 2


def test_policy_hashes_collects_all_non_null_hashes(store):
    store.append(child("candidate-001"))
    store.append(not_evaluated("candidate-002", "candidate-001"))
    assert store.policy_hashes() == {HASH_A, HASH_B}


# --- parity with the JSON schema file ----------------------------------------


def test_validator_agrees_with_the_json_schema_file():
    jsonschema = pytest.importorskip("jsonschema")
    if not SCHEMA.is_file():
        pytest.skip("interfaces/lineage_record.v1.schema.json is not in the repo yet")
    validator = jsonschema.Draft202012Validator(
        json.loads(SCHEMA.read_text(encoding="utf-8")),
        format_checker=_format_checker(jsonschema),
    )

    samples = [
        baseline(),
        child(),
        rejected("candidate-002"),
        crashed("candidate-003"),
        not_evaluated("candidate-004"),
        not_evaluated("candidate-005") | {"artifact_hash": HASH_A, "policy_hash": HASH_A},
        crashed("candidate-006") | {"accepted": True},
        crashed("candidate-006") | {"score": 0.5},
        not_evaluated("candidate-007") | {"score_report_refs": ["x"]},
        child() | {"score": None},
        child() | {"score_report_refs": []},
        child() | {"artifact_hash": None},
        child() | {"score_split": "heldout"},
        child() | {"artifact_hash": "bad"},
        child() | {"schema_version": 2},
        child() | {"evaluation_status": "maybe"},
        child() | {"learning_tokens": -1},
        child() | {"extra": 1},
        {k: v for k, v in child().items() if k != "policy_hash"},
    ]
    for sample in samples:
        schema_ok = not list(validator.iter_errors(sample))
        try:
            validate_record(copy.deepcopy(sample))
            code_ok = True
        except LineageError:
            code_ok = False
        assert schema_ok == code_ok, sample


def _format_checker(jsonschema):
    checker = jsonschema.FormatChecker()
    if "date-time" not in checker.checkers:
        @checker.checks("date-time")
        def has_timezone_and_valid_iso_datetime(value):
            if not isinstance(value, str):
                return True
            try:
                parsed = datetime.fromisoformat(value)
            except ValueError:
                return False
            return parsed.tzinfo is not None
    return checker


def _schema_validator():
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator(
        schema, format_checker=_format_checker(jsonschema)
    )


def test_schema_accepts_valid_completed_record():
    _schema_validator().validate(baseline())


def test_schema_crashed_requires_empty_refs_and_failed_decision():
    validator = _schema_validator()
    validator.validate(crashed("candidate-001"))
    invalid_records = (
        crashed("candidate-001") | {"score_report_refs": ["bench/runs/x/reports.jsonl"]},
        crashed("candidate-001") | {"accepted": True},
        crashed("candidate-001") | {"score": 0.25},
    )
    for record in invalid_records:
        assert list(validator.iter_errors(record))


def test_schema_not_evaluated_requires_empty_refs():
    validator = _schema_validator()
    validator.validate(not_evaluated("candidate-001"))
    invalid = not_evaluated("candidate-001") | {
        "score_report_refs": ["bench/runs/x/reports.jsonl"]
    }
    assert list(validator.iter_errors(invalid))


def test_schema_enforces_baseline_relationship_fields():
    validator = _schema_validator()
    validator.validate(baseline())
    assert list(validator.iter_errors(baseline(parent_id="candidate-009")))
    assert list(validator.iter_errors(baseline(diff_ref="diffs/candidate-000.patch")))
    assert list(validator.iter_errors(child(parent_id=None)))
    # not_evaluated children intentionally have no stored patch reference.
    validator.validate(not_evaluated("candidate-001"))


def test_schema_checks_created_at_format():
    validator = _schema_validator()
    invalid = baseline(created_at="not-a-date-time")
    assert list(validator.iter_errors(invalid))


def test_records_written_and_read_by_lineage_store_validate_against_schema(tmp_path):
    validator = _schema_validator()
    store = LineageStore(tmp_path / "lineage.jsonl")
    store.append(baseline())
    store.append(child())
    store.append(crashed("candidate-002"))
    store.append(not_evaluated("candidate-003"))

    reopened = LineageStore(store.path)
    for record in reopened.records():
        validator.validate(record)
