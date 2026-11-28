"""Tests for evolve.candidate (B2, week 2): the bundle.json + policy.md format.

Run from the repo root:
    python -m uv run pytest tests/evolve/test_candidate.py -v
"""

import json
import os
from pathlib import Path

import pytest

from evolve.candidate import (
    BUNDLE_FILE,
    CandidateError,
    create_child_candidate,
    normalize_policy_text,
    policy_hash,
    policy_text,
    policy_text_hash,
    read_bundle,
    validate_candidate,
)
from evolve.versioning import (
    hash_directory,
    is_sealed,
    seal_snapshot,
    unseal_snapshot,
    verify_snapshot,
)


def make_candidate(
    root: Path,
    candidate_id: str = "candidate-000",
    parent_id: str | None = None,
    policy: str = "Inspect the tests before editing.\n",
    description: str = "baseline",
    policy_file: str = "policy.md",
) -> Path:
    folder = root / candidate_id
    folder.mkdir(parents=True)
    bundle = {
        "candidate_id": candidate_id,
        "parent_id": parent_id,
        "description": description,
        "policy_file": policy_file,
    }
    (folder / BUNDLE_FILE).write_text(json.dumps(bundle), encoding="utf-8")
    (folder / policy_file).write_text(policy, encoding="utf-8", newline="")
    return folder


@pytest.fixture
def artifacts(tmp_path):
    root = tmp_path / "artifacts"
    root.mkdir()
    yield root
    for entry in root.iterdir():
        unseal_snapshot(entry)


def rewrite_bundle(folder: Path, **changes):
    bundle = json.loads((folder / BUNDLE_FILE).read_text(encoding="utf-8"))
    bundle.update(changes)
    (folder / BUNDLE_FILE).write_text(json.dumps(bundle), encoding="utf-8")


# --- read_bundle -------------------------------------------------------------


def test_a_valid_baseline_passes_validation(artifacts):
    folder = make_candidate(artifacts)
    bundle = validate_candidate(folder)
    assert bundle["candidate_id"] == "candidate-000"
    assert bundle["parent_id"] is None
    assert bundle["policy_file"] == "policy.md"


def test_missing_bundle_file_is_rejected(artifacts):
    folder = make_candidate(artifacts)
    (folder / BUNDLE_FILE).unlink()
    with pytest.raises(CandidateError):
        read_bundle(folder)


def test_bundle_that_is_not_json_is_rejected(artifacts):
    folder = make_candidate(artifacts)
    (folder / BUNDLE_FILE).write_text("{not json", encoding="utf-8")
    with pytest.raises(CandidateError):
        read_bundle(folder)


def test_bundle_that_is_not_an_object_is_rejected(artifacts):
    folder = make_candidate(artifacts)
    (folder / BUNDLE_FILE).write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(CandidateError):
        read_bundle(folder)


@pytest.mark.parametrize("missing", ["candidate_id", "parent_id", "description", "policy_file"])
def test_each_required_key_is_required(artifacts, missing):
    folder = make_candidate(artifacts)
    bundle = json.loads((folder / BUNDLE_FILE).read_text(encoding="utf-8"))
    del bundle[missing]
    (folder / BUNDLE_FILE).write_text(json.dumps(bundle), encoding="utf-8")
    with pytest.raises(CandidateError):
        read_bundle(folder)


def test_extra_bundle_keys_are_rejected(artifacts):
    folder = make_candidate(artifacts)
    rewrite_bundle(folder, extra="nope")
    with pytest.raises(CandidateError):
        read_bundle(folder)


@pytest.mark.parametrize(
    "change",
    [{"candidate_id": 7}, {"parent_id": 3}, {"description": None}, {"policy_file": ["policy.md"]}],
)
def test_wrong_value_types_are_rejected(artifacts, change):
    folder = make_candidate(artifacts)
    rewrite_bundle(folder, **change)
    with pytest.raises(CandidateError):
        read_bundle(folder)


# --- validate_candidate ------------------------------------------------------


def test_candidate_id_must_match_the_folder_name(artifacts):
    folder = make_candidate(artifacts)
    rewrite_bundle(folder, candidate_id="candidate-005")
    with pytest.raises(CandidateError):
        validate_candidate(folder)


def test_folder_name_must_be_a_valid_candidate_id(tmp_path):
    folder = make_candidate(tmp_path, candidate_id="not-a-candidate")
    with pytest.raises(CandidateError):
        validate_candidate(folder)


def test_a_candidate_cannot_be_its_own_parent(artifacts):
    folder = make_candidate(artifacts, "candidate-001", parent_id="candidate-001")
    with pytest.raises(CandidateError):
        validate_candidate(folder)


def test_invalid_parent_id_is_rejected(artifacts):
    folder = make_candidate(artifacts, "candidate-001", parent_id="../x")
    with pytest.raises(CandidateError):
        validate_candidate(folder)


@pytest.mark.parametrize(
    "bad_name", ["../policy.md", "sub/policy.md", "sub\\policy.md", "policy.txt", ".hidden.md", ""]
)
def test_policy_file_must_be_a_plain_markdown_name(artifacts, bad_name):
    folder = make_candidate(artifacts)
    rewrite_bundle(folder, policy_file=bad_name)
    with pytest.raises(CandidateError):
        validate_candidate(folder)


def test_policy_file_cannot_be_the_bundle_file(artifacts):
    folder = make_candidate(artifacts)
    rewrite_bundle(folder, policy_file="bundle.json")
    with pytest.raises(CandidateError):
        validate_candidate(folder)


def test_a_missing_policy_file_is_rejected(artifacts):
    folder = make_candidate(artifacts)
    (folder / "policy.md").unlink()
    with pytest.raises(CandidateError):
        validate_candidate(folder)


def test_extra_files_are_rejected(artifacts):
    folder = make_candidate(artifacts)
    (folder / "notes.md").write_text("extra", encoding="utf-8")
    with pytest.raises(CandidateError):
        validate_candidate(folder)


def test_oversize_policy_is_rejected(artifacts):
    folder = make_candidate(artifacts, policy="x" * 100)
    with pytest.raises(CandidateError):
        validate_candidate(folder, max_policy_bytes=50)
    validate_candidate(folder, max_policy_bytes=100)


def test_policy_that_is_not_utf8_is_rejected(artifacts):
    folder = make_candidate(artifacts)
    (folder / "policy.md").write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(CandidateError):
        validate_candidate(folder)


def test_symlinked_policy_is_rejected(artifacts, tmp_path):
    folder = make_candidate(artifacts)
    outside = tmp_path / "outside.md"
    outside.write_text("secret", encoding="utf-8")
    (folder / "policy.md").unlink()
    try:
        os.symlink(outside, folder / "policy.md")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available on this system")
    with pytest.raises(CandidateError):
        validate_candidate(folder)


# --- policy_text and policy_hash ---------------------------------------------


def test_policy_text_reads_the_named_file(artifacts):
    folder = make_candidate(artifacts, policy="hello\n")
    assert policy_text(folder) == "hello\n"


def test_same_policy_text_gives_the_same_policy_hash_but_a_different_directory_hash(artifacts):
    parent = make_candidate(artifacts, "candidate-000", policy="same text\n")
    child = make_candidate(
        artifacts, "candidate-001", parent_id="candidate-000", policy="same text\n"
    )
    assert policy_hash(parent) == policy_hash(child)
    assert hash_directory(parent) != hash_directory(child)


def test_policy_hash_ignores_windows_line_endings(artifacts):
    lf = make_candidate(artifacts, "candidate-000", policy="a\nb\n")
    crlf = make_candidate(
        artifacts, "candidate-001", parent_id="candidate-000", policy="a\r\nb\r\n"
    )
    assert policy_hash(lf) == policy_hash(crlf)


def test_different_policy_text_gives_a_different_policy_hash(artifacts):
    one = make_candidate(artifacts, "candidate-000", policy="one\n")
    two = make_candidate(artifacts, "candidate-001", parent_id="candidate-000", policy="two\n")
    assert policy_hash(one) != policy_hash(two)


# --- create_child_candidate --------------------------------------------------


def test_child_gets_new_policy_and_a_bundle_naming_it_and_its_parent(artifacts):
    make_candidate(artifacts, policy="old\n")
    child = create_child_candidate(artifacts, "candidate-000", "new rule\n", "add a rule")
    assert child.name == "candidate-001"
    bundle = validate_candidate(child)
    assert bundle["candidate_id"] == "candidate-001"
    assert bundle["parent_id"] == "candidate-000"
    assert bundle["description"] == "add a rule"
    assert policy_text(child) == "new rule\n"


def test_creating_a_child_never_changes_the_parent(artifacts):
    parent = make_candidate(artifacts, policy="old\n")
    before = hash_directory(parent)
    create_child_candidate(artifacts, "candidate-000", "new\n", "edit")
    assert hash_directory(parent) == before
    assert policy_text(parent) == "old\n"


def test_child_of_a_sealed_parent_is_writable_and_sealable(artifacts):
    parent = make_candidate(artifacts)
    seal_snapshot(parent)
    child = create_child_candidate(artifacts, "candidate-000", "new\n", "edit")
    assert not is_sealed(child)
    recorded = seal_snapshot(child)
    assert is_sealed(child)
    assert verify_snapshot(child, recorded)


def test_crlf_in_new_policy_is_normalized_to_lf(artifacts):
    make_candidate(artifacts)
    child = create_child_candidate(artifacts, "candidate-000", "a\r\nb\r\n", "edit")
    assert (child / "policy.md").read_bytes() == b"a\nb\n"


def test_explicit_child_id_is_used(artifacts):
    make_candidate(artifacts)
    child = create_child_candidate(
        artifacts, "candidate-000", "x\n", "edit", child_id="candidate-007"
    )
    assert child.name == "candidate-007"
    assert read_bundle(child)["candidate_id"] == "candidate-007"


def test_oversize_new_policy_is_rejected_and_leaves_no_folder(artifacts):
    make_candidate(artifacts)
    with pytest.raises(CandidateError):
        create_child_candidate(artifacts, "candidate-000", "x" * 200, "edit", max_policy_bytes=100)
    assert sorted(p.name for p in artifacts.iterdir()) == ["candidate-000"]


def test_invalid_parent_is_rejected_and_leaves_no_folder(artifacts):
    folder = make_candidate(artifacts)
    (folder / "notes.md").write_text("extra", encoding="utf-8")
    with pytest.raises(CandidateError):
        create_child_candidate(artifacts, "candidate-000", "x\n", "edit")
    assert sorted(p.name for p in artifacts.iterdir()) == ["candidate-000"]


def test_missing_parent_is_rejected(artifacts):
    with pytest.raises(CandidateError):
        create_child_candidate(artifacts, "candidate-000", "x\n", "edit")


def test_a_chain_of_children_links_each_to_its_parent(artifacts):
    make_candidate(artifacts)
    previous = "candidate-000"
    for number in (1, 2, 3):
        child = create_child_candidate(artifacts, previous, f"rule {number}\n", f"edit {number}")
        seal_snapshot(child)
        assert read_bundle(child)["parent_id"] == previous
        previous = child.name
    assert previous == "candidate-003"
    assert len({hash_directory(artifacts / f"candidate-00{i}") for i in range(4)}) == 4


# --- normalization -----------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", ""),
        ("\n\n", ""),
        ("   \n", ""),
        ("x", "x\n"),
        ("x\n", "x\n"),
        ("x\n\n\n", "x\n"),
        ("a\r\nb\r\n", "a\nb\n"),
        ("a\n\nb", "a\n\nb\n"),
    ],
)
def test_normalize_policy_text(raw, expected):
    assert normalize_policy_text(raw) == expected


def test_normalizing_twice_changes_nothing():
    once = normalize_policy_text("a\r\n\r\nb\n\n")
    assert normalize_policy_text(once) == once


def test_texts_that_differ_only_in_line_endings_or_trailing_newlines_hash_the_same():
    assert policy_text_hash("a\nb") == policy_text_hash("a\r\nb\r\n\r\n")
    assert policy_text_hash("a\nb") != policy_text_hash("a\nc")


def test_empty_policy_hash_is_the_sha256_of_nothing():
    expected = "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    assert policy_text_hash("") == expected


def test_child_policy_always_ends_with_exactly_one_newline(artifacts):
    make_candidate(artifacts)
    child = create_child_candidate(artifacts, "candidate-000", "no newline", "edit")
    assert (child / "policy.md").read_bytes() == b"no newline\n"