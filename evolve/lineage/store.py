"""Append-only JSON Lines lineage store for B2.

One line per candidate, written after every decision: accepted, rejected, crashed or
not_evaluated. Records follow ``interfaces/lineage_record.v1.schema.json``. Rules:

- append-only: there is no update or delete; existing lines are never rewritten;
- candidate ids are unique;
- the first record is the baseline (parent_id null, accepted, completed, reason "baseline");
- every later record names a parent that exists and was accepted;
- only train-split scores are stored (held-out results never enter the lineage);
- a crash can leave a half-written last line: it is ignored on load, saved to
  ``<file>.partial`` and trimmed before the next append, so earlier records are never lost.

Standard library only. One process should write at a time.
"""

from __future__ import annotations

import copy
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

RECORD_KEYS = (
    "schema_version",
    "candidate_id",
    "parent_id",
    "artifact_hash",
    "policy_hash",
    "diff_ref",
    "score_report_refs",
    "score",
    "score_split",
    "evaluation_status",
    "accepted",
    "decision_reason",
    "created_at",
    "learning_tokens",
)
STATUSES = ("completed", "crashed", "not_evaluated")
HASH_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")


class LineageError(ValueError):
    """A record is invalid, breaks a lineage rule, or the file is corrupt."""


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_hash(record: dict[str, Any], key: str) -> None:
    value = record[key]
    if value is not None and not (isinstance(value, str) and HASH_PATTERN.match(value)):
        raise LineageError(f"{key} must be null or 'sha256:' plus 64 hex characters")


def validate_record(record: Any) -> None:
    """Check one record against the v1 schema rules. Raises LineageError."""
    if not isinstance(record, dict):
        raise LineageError("record must be a JSON object")
    if set(record) != set(RECORD_KEYS):
        missing = sorted(set(RECORD_KEYS) - set(record))
        extra = sorted(set(record) - set(RECORD_KEYS))
        raise LineageError(f"record keys must match the schema (missing {missing}, extra {extra})")

    if not _is_int(record["schema_version"]) or record["schema_version"] != 1:
        raise LineageError("schema_version must be the integer 1")
    for key in ("candidate_id", "decision_reason"):
        if not isinstance(record[key], str) or not record[key]:
            raise LineageError(f"{key} must be a non-empty string")
    if record["parent_id"] is not None and (
        not isinstance(record["parent_id"], str) or not record["parent_id"]
    ):
        raise LineageError("parent_id must be null or a non-empty string")
    _check_hash(record, "artifact_hash")
    _check_hash(record, "policy_hash")
    if record["diff_ref"] is not None and not isinstance(record["diff_ref"], str):
        raise LineageError("diff_ref must be null or a string")

    refs = record["score_report_refs"]
    if not isinstance(refs, list) or any(not isinstance(r, str) or not r for r in refs):
        raise LineageError("score_report_refs must be a list of non-empty strings")

    score = record["score"]
    if score is not None and (
        isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 1
    ):
        raise LineageError("score must be null or a number between 0 and 1")
    if record["score_split"] != "train":
        raise LineageError("score_split must be 'train': held-out scores never enter the lineage")
    if record["evaluation_status"] not in STATUSES:
        raise LineageError(f"evaluation_status must be one of {STATUSES}")
    if not isinstance(record["accepted"], bool):
        raise LineageError("accepted must be true or false")
    if not _is_int(record["learning_tokens"]) or record["learning_tokens"] < 0:
        raise LineageError("learning_tokens must be a non-negative integer")
    _check_timestamp(record["created_at"])
    _check_status_rules(record)


def _check_timestamp(value: Any) -> None:
    if not isinstance(value, str):
        raise LineageError("created_at must be an ISO 8601 date-time string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise LineageError("created_at must be an ISO 8601 date-time string") from error
    if parsed.tzinfo is None:
        raise LineageError("created_at must include a timezone (use UTC, e.g. ...Z)")


def _check_status_rules(record: dict[str, Any]) -> None:
    status = record["evaluation_status"]
    if status == "completed":
        if record["score"] is None or not record["score_report_refs"]:
            raise LineageError("a completed record needs a score and score report references")
        if record["artifact_hash"] is None or record["policy_hash"] is None:
            raise LineageError("a completed record needs artifact_hash and policy_hash")
        return
    if record["accepted"] or record["score"] is not None:
        raise LineageError(f"a {status} record must have accepted=false and a null score")
    if status == "crashed" and (record["artifact_hash"] is None or record["policy_hash"] is None):
        raise LineageError("a crashed record needs artifact_hash and policy_hash")
    if status == "not_evaluated" and record["score_report_refs"]:
        raise LineageError("a not_evaluated record cannot have score report references")


class LineageStore:
    """Append-only lineage kept in one JSONL file."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._records: list[dict[str, Any]] = []
        self._by_id: dict[str, dict[str, Any]] = {}
        self.skipped_tail: bytes | None = None
        self._tail_needs_newline = False
        self._load()

    # --- reading -------------------------------------------------------------

    def _load(self) -> None:
        if not self.path.exists():
            return
        data = self.path.read_bytes()
        pieces = data.split(b"\n")
        tail = pieces.pop()  # text after the last newline; empty when the file ends cleanly
        for number, raw in enumerate(pieces, start=1):
            if raw.strip():
                self._index(self._parse(raw, number))
        if tail.strip():
            self._load_tail(tail, len(pieces) + 1)

    def _load_tail(self, tail: bytes, number: int) -> None:
        try:
            record = self._parse(tail, number)
            self._index(record)
        except LineageError:
            self.skipped_tail = tail  # half-written line from a crash: ignore, repair later
        else:
            self._tail_needs_newline = True

    @staticmethod
    def _parse(raw: bytes, number: int) -> dict[str, Any]:
        try:
            record = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise LineageError(f"line {number} is not valid UTF-8 JSON: {error}") from error
        validate_record(record)
        return record

    def _index(self, record: dict[str, Any]) -> None:
        self._check_relations(record)
        self._records.append(record)
        self._by_id[record["candidate_id"]] = record

    def _check_relations(self, record: dict[str, Any]) -> None:
        candidate_id = record["candidate_id"]
        if candidate_id in self._by_id:
            raise LineageError(f"duplicate candidate_id: {candidate_id}")
        if not self._records:
            if record["parent_id"] is not None:
                raise LineageError("the first record must be the baseline (parent_id null)")
            if not (
                record["accepted"]
                and record["evaluation_status"] == "completed"
                and record["decision_reason"] == "baseline"
            ):
                raise LineageError(
                    "the first record must be an accepted, completed record with reason 'baseline'"
                )
            return
        parent = self._by_id.get(record["parent_id"]) if record["parent_id"] else None
        if parent is None:
            raise LineageError(f"unknown parent_id: {record['parent_id']!r}")
        if not parent["accepted"]:
            raise LineageError(f"parent {parent['candidate_id']} was not accepted")

    def records(self) -> list[dict[str, Any]]:
        """All records in file order (copies, so callers cannot change the store)."""
        return copy.deepcopy(self._records)

    def get(self, candidate_id: str) -> dict[str, Any] | None:
        record = self._by_id.get(candidate_id)
        return copy.deepcopy(record) if record else None

    def __len__(self) -> int:
        return len(self._records)

    def current_parent(self) -> dict[str, Any] | None:
        """The most recently accepted record, or None if the store is empty."""
        for record in reversed(self._records):
            if record["accepted"]:
                return copy.deepcopy(record)
        return None

    def children_of(self, candidate_id: str) -> list[dict[str, Any]]:
        return copy.deepcopy([r for r in self._records if r["parent_id"] == candidate_id])

    def policy_hashes(self) -> set[str]:
        """Every policy text hash seen so far (used to refuse duplicates)."""
        return {r["policy_hash"] for r in self._records if r["policy_hash"] is not None}

    def stats(self) -> dict[str, Any]:
        proposals = [r for r in self._records if r["parent_id"] is not None]
        accepted = [r for r in proposals if r["accepted"]]
        rejected = [r for r in proposals if not r["accepted"]]
        tokens = sum(r["learning_tokens"] for r in self._records)
        return {
            "records": len(self._records),
            "proposals": len(proposals),
            "accepted": len(accepted),
            "rejected": len(rejected),
            "crashed": sum(1 for r in proposals if r["evaluation_status"] == "crashed"),
            "not_evaluated": sum(1 for r in proposals if r["evaluation_status"] == "not_evaluated"),
            "rejection_rate": len(rejected) / len(proposals) if proposals else None,
            "learning_tokens": tokens,
            "learning_tokens_per_accepted": tokens / len(accepted) if accepted else None,
        }

    # --- writing -------------------------------------------------------------

    def append(self, record: dict[str, Any]) -> None:
        """Validate a record, check the lineage rules, then append it as one line."""
        validate_record(record)
        self._check_relations(record)
        ordered = {key: record[key] for key in RECORD_KEYS}
        line = json.dumps(ordered, ensure_ascii=False, separators=(",", ":")) + "\n"

        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._repair_tail()
        with self.path.open("ab") as handle:
            handle.write(line.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        self._index(copy.deepcopy(ordered))

    def _repair_tail(self) -> None:
        if self._tail_needs_newline:
            with self.path.open("ab") as handle:
                handle.write(b"\n")
            self._tail_needs_newline = False
        if self.skipped_tail is not None:
            partial = self.path.with_name(self.path.name + ".partial")
            with partial.open("ab") as handle:
                handle.write(self.skipped_tail + b"\n")
            size = self.path.stat().st_size
            with self.path.open("r+b") as handle:
                handle.truncate(size - len(self.skipped_tail))
            self.skipped_tail = None