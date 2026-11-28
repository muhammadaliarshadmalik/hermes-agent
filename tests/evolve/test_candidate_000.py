"""Tests for the baseline artifact evolve/artifacts/candidate-000 (B2, week 2).

These tests check the FORMAT of candidate-000 (bundle.json plus one policy .md file), not the
text of the policy, so the baseline wording can change without touching them.
"""

import re
from pathlib import Path

from evolve.candidate import policy_hash, validate_candidate
from evolve.versioning import hash_directory, is_valid_candidate_id

CANDIDATE = Path(__file__).resolve().parents[2] / "evolve" / "artifacts" / "candidate-000"


def test_candidate_000_exists_and_has_a_valid_id():
    assert CANDIDATE.is_dir()
    assert is_valid_candidate_id(CANDIDATE.name)


def test_candidate_000_follows_the_agreed_bundle_format():
    bundle = validate_candidate(CANDIDATE)
    assert bundle["candidate_id"] == "candidate-000"
    assert bundle["parent_id"] is None
    assert bundle["policy_file"].endswith(".md")


def test_candidate_000_contains_only_the_two_agreed_files():
    bundle = validate_candidate(CANDIDATE)
    files = sorted(p.name for p in CANDIDATE.rglob("*") if p.is_file())
    assert files == sorted(["bundle.json", bundle["policy_file"]])


def test_hashes_have_the_agreed_format():
    pattern = r"sha256:[0-9a-f]{64}"
    assert re.fullmatch(pattern, hash_directory(CANDIDATE))
    assert re.fullmatch(pattern, policy_hash(CANDIDATE))


def test_hash_ignores_windows_line_endings(tmp_path):
    copy = tmp_path / "candidate-000"
    copy.mkdir()
    for source in CANDIDATE.iterdir():
        text = source.read_text(encoding="utf-8")
        (copy / source.name).write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
    assert hash_directory(copy) == hash_directory(CANDIDATE)