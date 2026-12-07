"""Optimize a text artifact without access to its owner's activation store."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from evolve.candidate import create_seed_candidate, policy_text, read_bundle
from evolve.ledger import TokenLedger
from evolve.lineage.store import LineageStore
from evolve.loop import Evaluator, EvolutionLoop, LoopConfig, LoopError
from evolve.results import EvaluationResult
from evolve.variation import HistoryItem, ModelClient, VariationAgent
from evolve.versioning import hash_directory


@dataclass(frozen=True)
class ProceduralArtifact:
    artifact_id: str
    scope: str
    body: str
    evidence_refs: tuple[str, ...] = ()
    baseline_version: int | None = None


@dataclass(frozen=True)
class Finalist:
    path: Path
    body: str
    candidate_hash: str
    development: EvaluationResult
    lineage: Path


def previous_attempts(runs: Path, suite_version: str, limit: int) -> tuple[HistoryItem, ...]:
    if limit <= 0:
        return ()
    attempts = []
    for manifest in sorted(runs.glob("*/run.json"), reverse=True):
        if json.loads(manifest.read_text(encoding="utf-8"))["benchmark_version"] != suite_version:
            continue
        records = LineageStore(manifest.with_name("lineage.jsonl")).records()
        for record in reversed(records[1:]):
            candidate = manifest.parent / "artifacts" / record["candidate_id"]
            if not candidate.is_dir():
                continue
            description = read_bundle(candidate)["description"]
            attempts.append(HistoryItem(record["candidate_id"], description, record["decision_reason"],
                                        record["score"], record["accepted"]))
            if len(attempts) == limit:
                return tuple(reversed(attempts))
    return tuple(reversed(attempts))


def optimize_procedure(artifact: ProceduralArtifact, evaluator: Evaluator, client: ModelClient,
                       out: Path, *, benchmark_version: str, config: LoopConfig,
                       body_validator=None, history: tuple[HistoryItem, ...] = ()) -> Finalist:
    if not artifact.artifact_id.strip() or not artifact.scope.strip() or not artifact.body.strip():
        raise ValueError("procedure identity, scope and body are required")
    if body_validator is not None:
        body_validator(artifact.body)
    out.mkdir(parents=True)
    envelope = {**asdict(artifact), "benchmark_version": benchmark_version}
    (out / "run.json").write_text(json.dumps(envelope, indent=2) + "\n", encoding="utf-8")
    create_seed_candidate(out / "artifacts", artifact.body, max_bytes=config.proposal_rules.max_policy_bytes)
    lineage = out / "lineage.jsonl"
    ledger = TokenLedger()
    variation = VariationAgent(client, config.proposal_rules, ledger, procedure_scope=artifact.scope)
    summary = EvolutionLoop(
        out / "artifacts", out, evaluator, variation, LineageStore(lineage), ledger, config,
        body_validator=body_validator, initial_history=history,
    ).run()
    path = out / "artifacts" / summary.current_parent_id
    finalist = Finalist(path, policy_text(path), hash_directory(path), summary.finalist_result, lineage)
    (out / "finalist.json").write_text(json.dumps({
        "candidate_id": path.name, "candidate_hash": finalist.candidate_hash,
        "stop_reason": summary.stop_reason, "score": finalist.development.pass_rate,
        "development": asdict(finalist.development),
    }, indent=2) + "\n", encoding="utf-8")
    return finalist


def check_promotion(baseline: EvaluationResult, finalist: EvaluationResult) -> bool:
    """Require a full sealed comparison and strict gain over deployed guidance."""
    if any(result.split != "heldout" or not result.complete or result.partial or result.infra_runs
           for result in (baseline, finalist)):
        raise LoopError("sealed promotion was inconclusive")
    before = {run.key: run.passed for run in baseline.runs}
    after = {run.key: run.passed for run in finalist.runs}
    if before.keys() != after.keys():
        raise LoopError("sealed promotion ran different cases or repeats")
    return all(after.values()) and sum(after.values()) > sum(before.values())
