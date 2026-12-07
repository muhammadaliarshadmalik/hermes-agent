"""Optional adapter from Prime review to AVO's development-only optimizer."""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import asdict
from pathlib import Path

from bench.tasks.procedural import DEVELOPMENT, select_development
from evolve.candidate import create_seed_candidate, policy_text
from evolve.live import HermesModelClient, configured_route
from evolve.loop import LoopConfig
from evolve.procedural import ProceduralArtifact, optimize_procedure, previous_attempts
from evolve.procedural_benchmark import benchmark_version
from evolve.proposal import ProposalRules
from evolve.results import EvaluationResult, TaskRun
from evolve.versioning import hash_directory

from .prime_learning import validate_procedural_body


class DevelopmentEvaluator:
    def __init__(self, evaluator, fixtures: tuple[dict, ...], repeats: int, out: Path):
        self.evaluator = evaluator
        self.fixtures = fixtures
        self.repeats = repeats
        self.out = out

    def evaluate(self, candidate_dir: Path, split: str) -> EvaluationResult:
        if split != "train":
            raise ValueError("Prime evolution evaluates only its frozen development cases")
        self.out.mkdir(parents=True, exist_ok=True)
        report = self.out / f"{candidate_dir.name}-{uuid.uuid4().hex[:12]}.json"
        runs = []
        body = policy_text(candidate_dir)
        self.evaluator.evidence.clear()
        for repeat in range(1, self.repeats + 1):
            for fixture in self.fixtures:
                start = time.monotonic()
                try:
                    passed = bool(self.evaluator(body, {**fixture, "repeat": repeat}))
                    outcome = "passed" if passed else "failed"
                    reason = None if passed else "objective checks failed"
                except (RuntimeError, OSError) as error:
                    passed, outcome, reason = False, "error", type(error).__name__
                runs.append(TaskRun(fixture["task_id"], repeat, outcome, passed, 0, 0,
                                    time.monotonic() - start, reason))
        result = EvaluationResult(tuple(runs), source=report.as_posix())
        report.write_text(json.dumps({
            "candidate_hash": hash_directory(candidate_dir), "result": asdict(result),
            "injected_guidance": self.evaluator.evidence,
        }, indent=2) + "\n", encoding="utf-8")
        return result


def refinement_callback(home: Path, scope: str, config: dict, evaluator, *, manual: bool):
    family = config.get("family", scope)
    if family not in DEVELOPMENT:
        return None
    eligibility = config.get("eligibility", {})
    repeats = int(config.get("evaluation_repeats", 3))
    generations = min(int(config.get("max_generations", 3)), int(config.get("max_candidates", 4)) - 1)
    rejections = int(config.get("max_consecutive_rejections", 3))
    if not 1 <= repeats <= 10 or generations < 0 or rejections < 1:
        raise ValueError("invalid AVO repetition, generation or rejection limits")

    def refine(body, refs, active, experiences):
        failures = sum(item.get("objective_outcome") is False for item in experiences)
        if len(refs) < int(eligibility.get("minimum_evidence", 1)):
            return None
        if not ((manual and eligibility.get("manual", True))
                or (failures >= 2 and eligibility.get("on_repeated_failure", True))
                or eligibility.get("on_validation_failure", True)):
            return None
        route = (evaluator.provider, evaluator.model)
        if not all(route):
            route = configured_route()
        evaluator.provider, evaluator.model = route
        evaluator.route = route
        context = "\n".join(str(item.get("task_instructions") or "") for item in experiences
                            if item.get("experience_id") in refs)
        cases = select_development(family, config.get("benchmark_mode", "fixed"), body + "\n" + context)
        fixtures = tuple(case.leaf_fixture(family, "train") for case in cases)
        version = benchmark_version([fixtures, route, repeats, evaluator.max_steps, evaluator.timeout])
        rules = ProposalRules(task_ids=frozenset(fixture["task_id"] for fixture in fixtures))
        loop_config = LoopConfig(max_generations=generations, max_consecutive_rejections=rejections,
                                 proposal_rules=rules, seal_baseline=True, stop_at_ceiling=True,
                                 abort_on_infrastructure=True)
        runs = home / "avo" / hashlib.sha256(scope.encode()).hexdigest()[:20]
        out = runs / f"{time.time_ns():x}-{uuid.uuid4().hex[:8]}"
        development = DevelopmentEvaluator(evaluator, fixtures, repeats, out / "evaluations")
        seed = ProceduralArtifact(scope, scope, body, refs, active["version"] if active else None)
        finalist = optimize_procedure(seed, development, HermesModelClient(*route), out,
                                      benchmark_version=version, config=loop_config,
                                      body_validator=validate_procedural_body,
                                      history=previous_attempts(runs, version, loop_config.history_window))
        baseline = create_seed_candidate(out / "deployment", active["body"] if active else "")
        deployment = development.evaluate(baseline, "train")
        if deployment.infra_runs:
            raise RuntimeError("deployed guidance evaluation was inconclusive")
        return _prepare_promotion(family, evaluator, repeats, finalist, version, deployment)

    return refine


def _prepare_promotion(family, evaluator, repeats, finalist, version, deployment):
    # Promotion fixtures and evidence stay out of the development evaluator and history.
    from bench.tasks.procedural_promotion import PROMOTION

    fixtures = tuple({**case.leaf_fixture(family, "heldout"), "repeat": repeat}
                     for repeat in range(1, repeats + 1) for case in PROMOTION[family])
    if hash_directory(finalist.path) != finalist.candidate_hash:
        raise RuntimeError("finalist snapshot changed before promotion")
    evaluator.evidence.clear()
    return finalist.body, fixtures, evaluator, {
        "provenance": "prime" if finalist.path.name == "candidate-000" else "avo",
        "candidate_hash": finalist.candidate_hash,
        "benchmark_version": version,
        "promotion_version": benchmark_version(fixtures),
        "deployment_development_report": deployment.source,
        "lineage": finalist.lineage.as_posix(),
    }
