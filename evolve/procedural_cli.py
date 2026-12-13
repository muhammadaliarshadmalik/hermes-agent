"""Standalone procedure CLI shared by the two optimization targets."""
from __future__ import annotations

import json
from dataclasses import asdict

from bench.tasks.catalog import HELDOUT_ENV
from bench.tasks.procedural import development, sealed
from evolve.acceptance import AcceptanceParams
from evolve.candidate import create_seed_candidate
from evolve.efficiency import EFFICIENCY
from evolve.live import HermesModelClient
from evolve.loop import LoopConfig, LoopError
from evolve.procedural import ProceduralArtifact, check_promotion, optimize_procedure, previous_attempts
from evolve.procedural_benchmark import EvaluationSettings, StandaloneEvaluator, benchmark_version
from evolve.proposal import ProposalRules


def run_procedure(args, out, provider, model, acceptance=AcceptanceParams()):
    import os

    if args.promotion and os.environ.get(HELDOUT_ENV) != "1":
        raise ValueError(f"set {HELDOUT_ENV}=1 to authorize sealed promotion")
    proposal = args.procedure.read_text(encoding="utf-8")
    if args.procedure.suffix.lower() == ".json":
        saved = json.loads(proposal)
        artifact = ProceduralArtifact(saved["artifact_id"], saved["scope"], saved["body"],
                                      tuple(saved["evidence_refs"]), saved.get("baseline_version"))
    else:
        artifact = ProceduralArtifact(args.family, args.family, proposal)
    deployed = args.deployed.read_text(encoding="utf-8") if args.deployed else ""
    tasks = development(args.family, args.benchmark_mode, artifact.body)
    settings = EvaluationSettings(provider, model, args.repeat, args.timeout, args.max_steps,
                                  args.confirm_non_isolated)
    version = benchmark_version([[asdict(task) for task in tasks], asdict(settings)])
    rules = ProposalRules(task_ids=frozenset(task.task_id for task in tasks))
    config = LoopConfig(max_generations=args.generations, proposal_rules=rules,
                        seal_baseline=True, stop_at_ceiling=True, abort_on_infrastructure=True,
                        acceptance=acceptance)
    history = previous_attempts(args.previous_runs, version, config.history_window) if args.previous_runs else ()
    evaluator = StandaloneEvaluator(tasks, settings, out / "development")
    finalist = optimize_procedure(artifact, evaluator, HermesModelClient(provider, model), out,
                                  benchmark_version=version, config=config, history=history)
    result = {"candidate": finalist.path.name, "candidate_hash": finalist.candidate_hash,
              "development_score": finalist.development.pass_rate}
    if args.deployed or args.promotion or acceptance.objective != EFFICIENCY:
        baseline = create_seed_candidate(out / "deployment", deployed)
        deployment = evaluator.evaluate(baseline, "train")
        result["deployed_development"] = asdict(deployment)
        if deployment.infra_runs:
            raise LoopError("deployed guidance evaluation was inconclusive")
    if args.promotion:
        promotion_tasks = sealed(args.family)
        promotion = StandaloneEvaluator(promotion_tasks, settings, out / "promotion")
        before = promotion.evaluate(baseline, "heldout")
        after = promotion.evaluate(finalist.path, "heldout")
        result["promotion"] = {
            "version": benchmark_version([asdict(task) for task in promotion_tasks]),
            "before": asdict(before), "after": asdict(after),
            "approved": check_promotion(before, after, acceptance),
        }
    (out / "comparison.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0
