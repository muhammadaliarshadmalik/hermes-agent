"""Build schema-shaped lineage records from evaluation and decision results."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from evolve.lineage.store import validate_record
from evolve.results import EvaluationResult


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _base(
    candidate_id: str,
    parent_id: str | None,
    artifact_hash: str | None,
    policy_hash: str | None,
    diff_ref: str | None,
    score_report_refs: list[str],
    score: float | None,
    evaluation_status: str,
    accepted: bool,
    decision_reason: str,
    learning_tokens: int,
    created_at: str,
) -> dict[str, Any]:
    record = {
        "schema_version": 1,
        "candidate_id": candidate_id,
        "parent_id": parent_id,
        "artifact_hash": artifact_hash,
        "policy_hash": policy_hash,
        "diff_ref": diff_ref,
        "score_report_refs": score_report_refs,
        "score": score,
        "score_split": "train",
        "evaluation_status": evaluation_status,
        "accepted": accepted,
        "decision_reason": decision_reason,
        "created_at": created_at,
        "learning_tokens": learning_tokens,
    }
    validate_record(record)
    return record


def baseline_record(
    candidate_id: str,
    artifact_hash: str,
    policy_hash: str,
    result: EvaluationResult,
    created_at: str | None = None,
) -> dict[str, Any]:
    if result.split != "train" or not result.complete or result.partial or result.error_runs:
        raise ValueError("baseline record requires a complete, non-partial train result without errors")
    if not result.source:
        raise ValueError("a result without a source cannot be referenced")
    return _base(candidate_id, None, artifact_hash, policy_hash, None, [result.source],
                 result.pass_rate, "completed", True, "baseline", 0, created_at or utc_now())


def evaluated_record(
    candidate_id: str,
    parent_id: str,
    artifact_hash: str,
    policy_hash: str,
    diff_ref: str | None,
    result: EvaluationResult,
    decision: Any,
    learning_tokens: int,
    created_at: str | None = None,
) -> dict[str, Any]:
    if result.split != "train":
        raise ValueError("only train results may be written to lineage")
    if decision.evaluation_status == "completed" and not result.source:
        raise ValueError("a completed result without a source cannot be referenced")
    refs = [result.source] if decision.evaluation_status == "completed" else []
    return _base(
        candidate_id, parent_id, artifact_hash, policy_hash, diff_ref, refs,
        decision.score, decision.evaluation_status, decision.accepted,
        decision.decision_reason, learning_tokens, created_at or utc_now(),
    )


def not_evaluated_record(
    candidate_id: str,
    parent_id: str,
    decision_reason: str,
    *,
    artifact_hash: str | None = None,
    policy_hash: str | None = None,
    diff_ref: str | None = None,
    learning_tokens: int = 0,
    created_at: str | None = None,
) -> dict[str, Any]:
    return _base(
        candidate_id, parent_id, artifact_hash, policy_hash, diff_ref, [], None,
        "not_evaluated", False, decision_reason, learning_tokens, created_at or utc_now(),
    )
