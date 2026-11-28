"""Parsing and deterministic validation of variation proposals."""
from __future__ import annotations

import difflib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evolve.candidate import normalize_policy_text, policy_text_hash


def train_task_ids_from_manifest(path: str | Path | None = None) -> frozenset[str]:
    """Load only train task ids; held-out manifests are never read here."""
    manifest = Path(path) if path is not None else Path(__file__).resolve().parents[1] / "bench" / "config" / "train_manifest.json"
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return frozenset()
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read train task manifest {manifest}: {error}") from error
    if data.get("split") != "train" or not isinstance(data.get("task_ids"), list):
        raise ValueError("train task manifest must contain split='train' and a task_ids list")
    ids = data["task_ids"]
    if any(not isinstance(task_id, str) or not task_id for task_id in ids):
        raise ValueError("train task ids must be non-empty strings")
    return frozenset(ids)


@dataclass(frozen=True)
class ProposalRules:
    max_policy_bytes: int = 8192
    max_changed_lines: int = 6
    min_description_chars: int = 1
    max_description_chars: int = 200
    task_ids: frozenset[str] = field(default_factory=train_task_ids_from_manifest)
    forbidden_terms: tuple[str, ...] = ("heldout", "held-out", "held out", "hermes_bench", "bench/")

    def __post_init__(self) -> None:
        if self.max_policy_bytes < 1 or self.max_changed_lines < 0:
            raise ValueError("proposal limits must be non-negative, with max_policy_bytes positive")
        if self.min_description_chars < 1 or self.max_description_chars < self.min_description_chars:
            raise ValueError("invalid description length limits")
        object.__setattr__(self, "task_ids", frozenset(self.task_ids))


@dataclass(frozen=True)
class Proposal:
    policy_text: str
    description: str


@dataclass(frozen=True)
class ProposalViolation:
    code: str
    message: str


def parse_proposal(text: str) -> Proposal:
    """Parse the model's exact JSON response; extra keys are rejected."""
    if not isinstance(text, str):
        raise ValueError("model response must be text")
    try:
        payload: Any = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"response is not valid JSON: {error.msg}") from error
    if not isinstance(payload, dict) or set(payload) != {"policy", "description"}:
        raise ValueError("response must be a JSON object with exactly policy and description")
    if not isinstance(payload["policy"], str) or not isinstance(payload["description"], str):
        raise ValueError("policy and description must be strings")
    return Proposal(normalize_policy_text(payload["policy"]), payload["description"].strip())


def changed_line_count(before: str, after: str) -> int:
    """Count added and removed lines, so a replacement counts as two changes."""
    matcher = difflib.SequenceMatcher(
        a=normalize_policy_text(before).splitlines(),
        b=normalize_policy_text(after).splitlines(),
        autojunk=False,
    )
    return sum(
        (i2 - i1) + (j2 - j1)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes()
        if tag != "equal"
    )


def check_proposal(
    proposal: Proposal,
    current_policy: str,
    rules: ProposalRules = ProposalRules(),
    known_policy_hashes: set[str] | frozenset[str] = frozenset(),
) -> list[ProposalViolation]:
    violations: list[ProposalViolation] = []
    policy = normalize_policy_text(proposal.policy_text)
    description = proposal.description.strip()
    combined = f"{policy}\n{description}".casefold()

    if "\x00" in policy:
        violations.append(ProposalViolation("invalid", "policy contains a NUL character"))
    if len(policy.encode("utf-8")) > rules.max_policy_bytes:
        violations.append(ProposalViolation("invalid", "policy exceeds the byte limit"))
    if not rules.min_description_chars <= len(description) <= rules.max_description_chars:
        violations.append(ProposalViolation("invalid", "description length is outside the allowed range"))
    if changed_line_count(current_policy, policy) > rules.max_changed_lines:
        violations.append(ProposalViolation("invalid", "proposal changes too many lines"))

    for term in rules.forbidden_terms:
        if term.casefold() in combined:
            violations.append(ProposalViolation("scope", f"proposal contains forbidden term {term!r}"))
    for task_id in rules.task_ids:
        if task_id.casefold() in combined:
            violations.append(ProposalViolation("scope", f"proposal mentions train task id {task_id!r}"))

    hashes = set(known_policy_hashes)
    hashes.add(policy_text_hash(current_policy))
    if policy_text_hash(policy) in hashes:
        violations.append(ProposalViolation("duplicate", "policy text has already been proposed"))
    return violations


def primary_reason(violations: list[ProposalViolation]) -> str:
    """Map deterministic failures to the lineage decision-reason vocabulary."""
    codes = {violation.code for violation in violations}
    if "scope" in codes:
        return "rejected_scope_violation"
    if "duplicate" in codes:
        return "rejected_duplicate"
    return "rejected_invalid_patch"
