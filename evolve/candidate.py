"""Candidate artifact format for B2: a bundle.json plus one policy.md.

Locked with B1 (week 2): a candidate directory contains exactly two files.

    bundle.json   {"candidate_id", "parent_id", "description", "policy_file"}
    policy.md     the instruction policy text the variation agent edits

The variation agent may change only the policy text. bundle.json is written by the system
(this module), never by the agent. Hashing lives in ``evolve.versioning``; this module only
knows the bundle layout.

Standard library only.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from evolve.versioning import (
    HASH_PREFIX,
    create_child_snapshot,
    is_valid_candidate_id,
)

BUNDLE_FILE = "bundle.json"
BUNDLE_KEYS = ("candidate_id", "parent_id", "description", "policy_file")
# PROPOSED limit, not yet confirmed by B1. The policy text is added to every task's prompt.
DEFAULT_MAX_POLICY_BYTES = 8 * 1024


class CandidateError(ValueError):
    """The candidate directory or its bundle.json breaks the agreed format."""


def read_bundle(candidate_dir: str | Path) -> dict[str, Any]:
    """Read bundle.json and check it has exactly the four agreed keys with valid types."""
    path = Path(candidate_dir) / BUNDLE_FILE
    if not path.is_file():
        raise CandidateError(f"missing {BUNDLE_FILE} in {candidate_dir}")
    try:
        bundle = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise CandidateError(f"{BUNDLE_FILE} is not valid UTF-8 JSON: {error}") from error
    if not isinstance(bundle, dict):
        raise CandidateError(f"{BUNDLE_FILE} must be a JSON object")
    if set(bundle) != set(BUNDLE_KEYS):
        raise CandidateError(f"{BUNDLE_FILE} keys must be exactly {list(BUNDLE_KEYS)}")
    if not isinstance(bundle["candidate_id"], str):
        raise CandidateError("candidate_id must be a string")
    if bundle["parent_id"] is not None and not isinstance(bundle["parent_id"], str):
        raise CandidateError("parent_id must be a string or null")
    if not isinstance(bundle["description"], str):
        raise CandidateError("description must be a string")
    if not isinstance(bundle["policy_file"], str):
        raise CandidateError("policy_file must be a string")
    return bundle


def _check_policy_file_name(name: str) -> None:
    if not name or name != Path(name).name or "/" in name or "\\" in name or name.startswith("."):
        raise CandidateError(f"policy_file must be a plain file name, got {name!r}")
    if not name.lower().endswith(".md"):
        raise CandidateError(f"policy_file must be a .md file, got {name!r}")
    if name == BUNDLE_FILE:
        raise CandidateError("policy_file cannot be bundle.json")


def validate_candidate(
    candidate_dir: str | Path,
    max_policy_bytes: int = DEFAULT_MAX_POLICY_BYTES,
) -> dict[str, Any]:
    """Check the whole candidate against the agreed format and return its bundle."""
    root = Path(candidate_dir)
    if not root.is_dir():
        raise CandidateError(f"not a directory: {root}")
    if not is_valid_candidate_id(root.name):
        raise CandidateError(f"directory name is not a valid candidate id: {root.name!r}")

    bundle = read_bundle(root)
    if bundle["candidate_id"] != root.name:
        raise CandidateError(
            f"candidate_id {bundle['candidate_id']!r} does not match folder {root.name!r}"
        )
    parent = bundle["parent_id"]
    if parent is not None:
        if not is_valid_candidate_id(parent):
            raise CandidateError(f"invalid parent_id: {parent!r}")
        if parent == bundle["candidate_id"]:
            raise CandidateError("a candidate cannot be its own parent")

    policy_name = bundle["policy_file"]
    _check_policy_file_name(policy_name)

    entries = sorted(entry.name for entry in root.iterdir())
    if entries != sorted([BUNDLE_FILE, policy_name]):
        raise CandidateError(f"candidate must contain exactly {BUNDLE_FILE} and {policy_name}")
    policy_path = root / policy_name
    if policy_path.is_symlink() or (root / BUNDLE_FILE).is_symlink():
        raise CandidateError("symlinks are not allowed in a candidate")
    if not policy_path.is_file():
        raise CandidateError(f"policy file is missing: {policy_name}")

    data = policy_path.read_bytes()
    if len(data) > max_policy_bytes:
        raise CandidateError(f"policy file is {len(data)} bytes, limit is {max_policy_bytes}")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise CandidateError("policy file is not valid UTF-8") from error
    return bundle


def policy_text(candidate_dir: str | Path) -> str:
    bundle = read_bundle(candidate_dir)
    return (Path(candidate_dir) / bundle["policy_file"]).read_text(encoding="utf-8")


def normalize_policy_text(text: str) -> str:
    """Canonical form of policy text: LF line endings and exactly one trailing newline.

    Whitespace-only text becomes the empty string. Every place that stores, hashes or diffs
    policy text uses this form, so equivalent texts are never treated as different.
    """
    stripped = text.replace("\r\n", "\n").rstrip("\n")
    return stripped + "\n" if stripped.strip() else ""


def policy_text_hash(text: str) -> str:
    """Hash of the canonical form of policy text, for duplicate detection."""
    return HASH_PREFIX + hashlib.sha256(normalize_policy_text(text).encode("utf-8")).hexdigest()


def policy_hash(candidate_dir: str | Path) -> str:
    """Hash of a candidate's policy text only, for duplicate detection.

    The directory hash cannot detect duplicates because bundle.json differs for every
    candidate (candidate_id and parent_id). Two candidates with the same policy text have
    the same policy_hash and different directory hashes.
    """
    return policy_text_hash(policy_text(candidate_dir))


def _bundle_bytes(bundle: dict[str, Any]) -> bytes:
    ordered = {key: bundle[key] for key in BUNDLE_KEYS}
    return (json.dumps(ordered, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def create_seed_candidate(
    artifacts_dir: str | Path,
    body: str,
    description: str,
    max_policy_bytes: int = DEFAULT_MAX_POLICY_BYTES,
) -> Path:
    """Import externally supplied procedural guidance as candidate zero."""
    data = body.encode("utf-8")
    if not body.strip() or len(data) > max_policy_bytes:
        raise CandidateError(f"seed guidance must be nonempty and at most {max_policy_bytes} bytes")

    seed = Path(artifacts_dir) / "candidate-000"
    seed.mkdir(parents=True)
    try:
        bundle = {
            "candidate_id": seed.name,
            "parent_id": None,
            "description": description,
            "policy_file": "procedure.md",
        }
        (seed / BUNDLE_FILE).write_bytes(_bundle_bytes(bundle))
        (seed / bundle["policy_file"]).write_bytes(data)
        validate_candidate(seed, max_policy_bytes)
    except Exception:
        shutil.rmtree(seed, ignore_errors=True)
        raise
    return seed


def create_child_candidate(
    artifacts_dir: str | Path,
    parent_id: str,
    new_policy_text: str,
    description: str,
    child_id: str | None = None,
    max_policy_bytes: int = DEFAULT_MAX_POLICY_BYTES,
) -> Path:
    """Create a writable child candidate from a valid parent and return its path.

    The parent is validated first and never modified. The child gets the new policy text and
    a bundle.json naming it and its parent. Call ``evolve.versioning.seal_snapshot`` on the
    result once you are done.
    """
    root = Path(artifacts_dir)
    parent_bundle = validate_candidate(root / parent_id, max_policy_bytes)
    text = normalize_policy_text(new_policy_text)
    if len(text.encode("utf-8")) > max_policy_bytes:
        raise CandidateError(f"new policy is larger than {max_policy_bytes} bytes")

    child = create_child_snapshot(root, parent_id, child_id)
    try:
        bundle = {
            "candidate_id": child.name,
            "parent_id": parent_id,
            "description": description,
            "policy_file": parent_bundle["policy_file"],
        }
        (child / BUNDLE_FILE).write_bytes(_bundle_bytes(bundle))
        (child / bundle["policy_file"]).write_bytes(text.encode("utf-8"))
        validate_candidate(child, max_policy_bytes)
    except Exception:
        shutil.rmtree(child, ignore_errors=True)
        raise
    return child
