"""Refine procedural guidance through a host's non-activating fixture evaluator."""
from __future__ import annotations

import json
import math
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from evolve.acceptance import AcceptanceParams
from evolve.candidate import create_seed_candidate, policy_text_hash, read_bundle
from evolve.lineage.store import LineageStore
from evolve.loop import EvolutionLoop, LoopConfig
from evolve.results import EvaluationResult, TaskRun
from evolve.variation import VariationAgent
from utils import atomic_write_text


@dataclass(frozen=True)
class FixtureVerdict:
    """Deterministic result and an optional trusted development diagnosis."""

    passed: bool
    diagnostic: str | None = None


@dataclass(frozen=True)
class ProceduralFixture:
    task_id: str
    evaluate: Callable[[str], bool | FixtureVerdict]


@dataclass(frozen=True)
class ProceduralSuite:
    version: str
    development: tuple[ProceduralFixture, ...]
    promotion: tuple[ProceduralFixture, ...]
    development_only: bool = False

    def __post_init__(self) -> None:
        ids = [fixture.task_id for fixture in (*self.development, *self.promotion)]
        if not self.version or not self.development or (not self.promotion and not self.development_only):
            raise ValueError("a versioned suite needs development and promotion fixtures")
        if not all(ids) or len(ids) != len(set(ids)):
            raise ValueError("development and promotion fixture IDs must be unique")


def _run_fixtures(body: str, fixtures: tuple[ProceduralFixture, ...],
                  split: str, repeats: int) -> EvaluationResult:
    runs = []
    for fixture in fixtures:
        for repeat in range(1, repeats + 1):
            verdict = fixture.evaluate(body)
            passed = verdict.passed if isinstance(verdict, FixtureVerdict) else verdict
            if type(passed) is not bool:
                raise ValueError("procedural fixture evaluator must return a boolean verdict")
            outcome = "passed" if passed else "failed"
            reason = None if passed else "objective checks failed"
            if reason and split == "train" and isinstance(verdict, FixtureVerdict) and verdict.diagnostic:
                reason = verdict.diagnostic[:300]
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
    promote: bool = True,
    min_gain_tasks: float = 1.0,
    stop_at_ceiling: bool = False,
    repair_steps: int = 0,
) -> ProceduralFinalist | None:
    """Return a finalist for the host's final validation and activation gate.

    The fixture callbacks own trial isolation. Each invocation must start with fresh
    state and inject the supplied guidance exactly once. An infrastructure failure
    must raise so the caller can retain the current active version.
    """
    if repeats < 1 or generations < 0 or not artifact_id.strip():
        raise ValueError("provide an artifact ID, positive repeats and nonnegative generations")
    if promote and suite.development_only:
        raise ValueError("development-only suites cannot open standalone promotion")
    if not math.isfinite(min_gain_tasks) or min_gain_tasks <= 0:
        raise ValueError("minimum gain must be finite and positive")
    if type(repair_steps) is not int or not 0 <= repair_steps <= 3:
        raise ValueError("repair_steps must be between zero and three")
    out = out.resolve()
    if not resume:
        out.mkdir(parents=True)
    with _run_lock(out / ".lock"):
        if resume and ((out / ".promotion-started").exists() or any(out.glob("promotion*.json"))):
            raise ValueError("cannot resume development after opening the sealed promotion suite")
        return _refine(original, active, artifact_id, suite, agent, out, repeats, generations,
                       resume, evidence_refs, promote, min_gain_tasks, stop_at_ceiling, repair_steps)


def _refine(
    original: str, active: str, artifact_id: str, suite: ProceduralSuite,
    agent: VariationAgent, out: Path, repeats: int, generations: int, resume: bool,
    evidence_refs: tuple[str, ...],
    promote: bool,
    min_gain_tasks: float,
    stop_at_ceiling: bool,
    repair_steps: int,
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
    if min_gain_tasks != 1.0:
        metadata["min_gain_tasks"] = min_gain_tasks
    if repair_steps:
        from evolve.variation.repair import DevelopmentRepairAgent

        fixtures = {fixture.task_id: fixture for fixture in suite.development}

        def probe(candidate_id, step, task_id, body):
            result = _run_fixtures(body, (fixtures[task_id],), "train", 1)
            folder = out / "repair"
            folder.mkdir(exist_ok=True)
            _write_json(folder / f"{candidate_id}-{step}.json",
                        {"body": body, "evaluation": asdict(result)})
            return result

        metadata["repair_steps"] = repair_steps
        procedural_agent = DevelopmentRepairAgent(agent.client, rules, agent.ledger, probe, repair_steps)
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
        config=LoopConfig(max_generations=generations, proposal_rules=rules, seal_baseline=True,
                          acceptance=AcceptanceParams(min_gain_tasks=min_gain_tasks),
                          stop_at_ceiling=stop_at_ceiling),
    )
    parent = store.current_parent()
    summary = loop.resume(store.records(), evaluator.load(parent["candidate_id"])) if parent else loop.run()
    if not promote:
        return None
    candidate_id = summary.current_parent_id
    body = _body(artifacts / candidate_id)
    (out / ".promotion-started").touch(exist_ok=False)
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
    report_path = out / "promotion.json"
    _write_json(report_path, report)
    return ProceduralFinalist(candidate_id, body, content_hash, report_path) if approved else None
