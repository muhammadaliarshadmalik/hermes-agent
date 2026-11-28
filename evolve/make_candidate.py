"""Create and trace a hand-authored candidate for a train-only sanity check.

This command registers the candidate as ``not_evaluated`` in lineage. Use EvolutionLoop for
scored accept/reject decisions; a sanity run is not an evolution decision.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

from evolve.candidate import (
    CandidateError,
    create_child_candidate,
    normalize_policy_text,
    policy_text,
    policy_text_hash,
    validate_candidate,
)
from evolve.guard.scope import ScopeRules, check_child_changes
from evolve.lineage.store import LineageStore
from evolve.patching import make_unified_diff
from evolve.proposal import Proposal, ProposalRules, check_proposal, primary_reason
from evolve.records import not_evaluated_record, utc_now
from evolve.versioning import hash_directory, seal_snapshot, unseal_snapshot

_ID = re.compile(r"^candidate-(\d{3,})$")


class MakeCandidateError(ValueError):
    """The requested manual candidate cannot be safely created or recorded."""


def _next_id(artifacts_dir: Path, store: LineageStore) -> str:
    numbers = [int(match.group(1)) for record in store.records()
               if (match := _ID.fullmatch(record["candidate_id"]))]
    if artifacts_dir.is_dir():
        numbers.extend(int(match.group(1)) for item in artifacts_dir.iterdir()
                       if (match := _ID.fullmatch(item.name)))
    return f"candidate-{max(numbers, default=-1) + 1:03d}"


def create_candidate(
    artifacts_dir: str | Path,
    state_dir: str | Path,
    policy: str,
    description: str,
    *,
    parent_id: str | None = None,
    candidate_id: str | None = None,
    rules: ProposalRules | None = None,
) -> dict[str, Any]:
    """Create a child, persist its diff and hashes, and append a not-evaluated lineage record."""
    artifacts = Path(artifacts_dir)
    state = Path(state_dir)
    lineage = LineageStore(state / "lineage.jsonl")
    parent_record = lineage.current_parent()
    if parent_record is None:
        raise MakeCandidateError("lineage must contain an accepted baseline before creating a candidate")
    parent_id = parent_id or parent_record["candidate_id"]
    selected_parent = lineage.get(parent_id)
    if selected_parent is None or not selected_parent["accepted"]:
        raise MakeCandidateError(f"parent is not an accepted lineage candidate: {parent_id}")

    rules = rules or ProposalRules()
    parent_dir = artifacts / parent_id
    try:
        validate_candidate(parent_dir, rules.max_policy_bytes)
    except CandidateError as error:
        raise MakeCandidateError(str(error)) from error

    policy = normalize_policy_text(policy)
    child_id = candidate_id or _next_id(artifacts, lineage)
    proposal = Proposal(policy, description.strip())
    violations = check_proposal(proposal, policy_text(parent_dir), rules, lineage.policy_hashes())
    if violations:
        raise MakeCandidateError(f"{primary_reason(violations)}: " + "; ".join(v.message for v in violations))
    if lineage.get(child_id) is not None or (artifacts / child_id).exists():
        raise MakeCandidateError(f"candidate id already exists: {child_id}")

    diff = make_unified_diff(policy_text(parent_dir), policy)
    child_dir = create_child_candidate(
        artifacts, parent_id, policy, proposal.description, child_id, rules.max_policy_bytes
    )
    diff_path = state / "diffs" / f"{child_id}.patch"
    try:
        violations = check_child_changes(parent_dir, child_dir, ScopeRules(max_bytes=rules.max_policy_bytes))
        if violations:
            raise MakeCandidateError("rejected_scope_violation: " + "; ".join(v.message for v in violations))
        child_hash = seal_snapshot(child_dir)
        if hash_directory(child_dir) != child_hash:
            raise MakeCandidateError("candidate hash changed while sealing")
        diff_path.parent.mkdir(parents=True, exist_ok=True)
        diff_path.write_text(diff, encoding="utf-8", newline="\n")
        record = not_evaluated_record(
            child_id,
            parent_id,
            "not_evaluated_manual_candidate",
            artifact_hash=child_hash,
            policy_hash=policy_text_hash(policy),
            diff_ref=diff_path.relative_to(state).as_posix(),
            created_at=utc_now(),
        )
        lineage.append(record)
    except Exception:
        if child_dir.exists():
            unseal_snapshot(child_dir)
            shutil.rmtree(child_dir, ignore_errors=True)
        diff_path.unlink(missing_ok=True)
        raise
    return {
        "candidate_id": child_id,
        "parent_id": parent_id,
        "candidate_dir": str(child_dir),
        "artifact_hash": child_hash,
        "policy_hash": record["policy_hash"],
        "diff_ref": record["diff_ref"],
        "evaluation_status": record["evaluation_status"],
        "decision_reason": record["decision_reason"],
    }


def main(argv: list[str] | None = None) -> int:
    repo_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy-file", required=True, type=Path, help="UTF-8 file containing the full replacement policy")
    parser.add_argument("--description", required=True, help="One-sentence reason for the policy change")
    parser.add_argument("--parent-id")
    parser.add_argument("--candidate-id")
    parser.add_argument("--artifacts-dir", type=Path, default=repo_root / "evolve" / "artifacts")
    parser.add_argument("--state-dir", type=Path, default=repo_root / "evolve" / "state")
    args = parser.parse_args(argv)
    try:
        result = create_candidate(
            args.artifacts_dir,
            args.state_dir,
            args.policy_file.read_text(encoding="utf-8"),
            args.description,
            parent_id=args.parent_id,
            candidate_id=args.candidate_id,
        )
    except (OSError, ValueError) as error:
        print(f"make-candidate: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
