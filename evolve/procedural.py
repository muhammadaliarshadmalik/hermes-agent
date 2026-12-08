"""Refine procedural guidance through a host's non-activating fixture evaluator."""
from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from uuid import uuid4

from evolve.candidate import create_seed_candidate, policy_text_hash, read_bundle
from evolve.lineage.store import LineageStore
from evolve.loop import EvolutionLoop, LoopConfig
from evolve.results import EvaluationResult, TaskRun
from evolve.variation import VariationAgent
from utils import atomic_write_text


@dataclass(frozen=True)
class ProceduralFixture:
    task_id: str
    evaluate: Callable[[str], bool]


@dataclass(frozen=True)
class ProceduralSuite:
    version: str
    development: tuple[ProceduralFixture, ...]
    promotion: tuple[ProceduralFixture, ...]

    def __post_init__(self) -> None:
        ids = [fixture.task_id for fixture in (*self.development, *self.promotion)]
        if not self.version or not self.development or not self.promotion:
            raise ValueError("a versioned suite needs development and promotion fixtures")
        if not all(ids) or len(ids) != len(set(ids)):
            raise ValueError("development and promotion fixture IDs must be unique")


def _run_fixtures(body: str, fixtures: tuple[ProceduralFixture, ...],
                  split: str, repeats: int) -> EvaluationResult:
    runs = []
    for fixture in fixtures:
        for repeat in range(1, repeats + 1):
            passed = fixture.evaluate(body)
            if type(passed) is not bool:
                raise ValueError("procedural fixture evaluator must return a boolean verdict")
            outcome = "passed" if passed else "failed"
            reason = None if passed else "objective checks failed"
            runs.append(TaskRun(fixture.task_id, repeat, outcome, passed, 0, 0, 0.0, reason))
    return EvaluationResult(tuple(runs), split=split)


@dataclass(frozen=True)
class _DevelopmentEvaluator:
    fixtures: tuple[ProceduralFixture, ...]
    repeats: int
    reports: Path

    def evaluate(self, candidate_dir: Path, split: str) -> EvaluationResult:
        if split != "train":
            raise ValueError("evolution can only evaluate development fixtures")
        result = _run_fixtures(_body(candidate_dir), self.fixtures, split, self.repeats)
        report = self.reports / f"{candidate_dir.name}.json"
        report.parent.mkdir(parents=True, exist_ok=True)
        _write_json(report, asdict(result))
        return replace(result, source=report.as_posix())

    def load(self, candidate_id: str) -> EvaluationResult:
        report = self.reports / f"{candidate_id}.json"
        saved = json.loads(report.read_text(encoding="utf-8"))
        runs = tuple(TaskRun(**row) for row in saved["runs"])
        expected = {(fixture.task_id, repeat) for fixture in self.fixtures
                    for repeat in range(1, self.repeats + 1)}
        if {run.key for run in runs} != expected or saved["split"] != "train":
            raise ValueError("saved development evaluation does not match the frozen suite")
        return EvaluationResult(runs, source=report.as_posix())


def _body(candidate_dir: Path) -> str:
    bundle = read_bundle(candidate_dir)
    return (candidate_dir / bundle["policy_file"]).read_bytes().decode("utf-8")


def _write_json(path: Path, payload: dict) -> None:
    atomic_write_text(path, json.dumps(payload, indent=2) + "\n")


@contextmanager
def _run_lock(path: Path) -> Iterator[None]:
    # Closing the handle releases the OS lock even after an interrupted run.
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


@dataclass(frozen=True)
class ProceduralFinalist:
    candidate_id: str
    body: str
    content_hash: str
    promotion_report: Path


def refine_procedure(
    *,
    original: str,
    active: str,
    artifact_id: str,
    suite: ProceduralSuite,
    agent: VariationAgent,
    out: Path,
    repeats: int = 3,
    generations: int = 2,
    resume: bool = False,
    evidence_refs: tuple[str, ...] = (),
) -> ProceduralFinalist | None:
    """Return a finalist for the host's final validation and activation gate.

    The fixture callbacks own trial isolation. Each invocation must start with fresh
    state and inject the supplied guidance exactly once. An infrastructure failure
    must raise so the caller can retain the current active version.
    """
    if repeats < 1 or generations < 0 or not artifact_id.strip():
        raise ValueError("provide an artifact ID, positive repeats and nonnegative generations")
    out = out.resolve()
    if not resume:
        out.mkdir(parents=True)
    with _run_lock(out / ".lock"):
        return _refine(original, active, artifact_id, suite, agent, out, repeats, generations,
                       resume, evidence_refs)


def _refine(
    original: str, active: str, artifact_id: str, suite: ProceduralSuite,
    agent: VariationAgent, out: Path, repeats: int, generations: int, resume: bool,
    evidence_refs: tuple[str, ...],
) -> ProceduralFinalist | None:
    development_ids = [fixture.task_id for fixture in suite.development]
    rules = replace(agent.rules, task_ids=frozenset(development_ids))
    procedural_agent = VariationAgent(agent.client, rules, agent.ledger, procedural=True)
    metadata = {
        "artifact_id": artifact_id,
        "suite_version": suite.version,
        "original_hash": policy_text_hash(original),
        "baseline_hash": policy_text_hash(active),
        "repeats": repeats,
        "development_ids": development_ids,
        "evidence_refs": list(evidence_refs),
    }
    manifest = out / "procedure.json"
    if resume:
        if json.loads(manifest.read_text(encoding="utf-8")) != metadata:
            raise ValueError("artifact, active guidance, repeats or development suite changed")
    else:
        _write_json(manifest, metadata)
    artifacts = out / "artifacts"
    state = out / "state"
    store = LineageStore(state / "lineage.jsonl")
    if not (artifacts / "candidate-000").exists():
        if len(store):
            raise ValueError("the original candidate snapshot is missing")
        create_seed_candidate(artifacts, original, "Original procedural proposal", rules.max_policy_bytes)
    if _body(artifacts / "candidate-000") != original:
        raise ValueError("the original candidate snapshot does not match the supplied body")
    evaluator = _DevelopmentEvaluator(suite.development, repeats, out / "development")
    loop = EvolutionLoop(
        artifacts, state, evaluator, procedural_agent, store,
        config=LoopConfig(max_generations=generations, proposal_rules=rules, seal_baseline=True),
    )
    parent = store.current_parent()
    summary = loop.resume(store.records(), evaluator.load(parent["candidate_id"])) if parent else loop.run()
    candidate_id = summary.current_parent_id
    body = _body(artifacts / candidate_id)
    baseline = _run_fixtures(active, suite.promotion, "heldout", repeats)
    finalist = _run_fixtures(body, suite.promotion, "heldout", repeats)
    content_hash = policy_text_hash(body)
    # Require every mandatory promotion trial to pass and a strict improvement.
    approved = finalist.total_passes == finalist.n_runs and finalist.total_passes > baseline.total_passes
    report = {
        **metadata,
        "candidate_id": candidate_id,
        "content_hash": content_hash,
        "baseline_passes": baseline.passes_by_task(),
        "finalist_passes": finalist.passes_by_task(),
        "approved": approved,
    }
    report_path = out / (f"promotion-{uuid4().hex}.json" if resume else "promotion.json")
    _write_json(report_path, report)
    return ProceduralFinalist(candidate_id, body, content_hash, report_path) if approved else None
