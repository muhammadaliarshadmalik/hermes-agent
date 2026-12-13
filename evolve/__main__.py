"""Run live, train-only candidate evolution with Hermes' configured main model."""
from __future__ import annotations

import argparse
import json
import shutil
import statistics
from dataclasses import asdict, replace
from pathlib import Path

from bench.tasks.catalog import TRAIN_SUITES, train_manifest_path
from evolve.acceptance import required_gain, threshold_from_baseline_spread
from evolve.efficiency import EFFICIENCY
from evolve.ledger import TokenLedger
from evolve.lineage.store import LineageStore
from evolve.live import BenchmarkEvaluator, HermesModelClient, configured_route, load_baseline
from evolve.loop import EvolutionLoop, LoopConfig
from evolve.objective_config import load_objective
from evolve.proposal import ProposalRules, train_task_ids_from_manifest
from evolve.variation import VariationAgent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", help="main Hermes provider (defaults to model.provider)")
    parser.add_argument("--model", help="main Hermes model (defaults to model.default)")
    parser.add_argument("--out", type=Path, required=True, help="new directory for candidate and run evidence")
    parser.add_argument("--baseline-run", type=Path, help="reuse a complete live benchmark run and freeze its measured threshold")
    parser.add_argument("--objective-config", type=Path, help="AVO optimization and acceptance YAML")
    parser.add_argument("--confirm-non-isolated", action="store_true",
                        help="run development trials with the exploratory local backend")
    parser.add_argument("--train-suite", choices=TRAIN_SUITES, default="classic")
    parser.add_argument("--generations", type=int, default=2)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--workers", type=int, default=1, help="run general training repeats in separate processes")
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--max-steps", type=int, default=15)
    parser.add_argument("--procedure", type=Path, help="external procedural Markdown seed")
    parser.add_argument("--family", choices=("python-imports", "sqlite-migrations"))
    parser.add_argument("--benchmark-mode", choices=("fixed", "dynamic", "hybrid"), default="fixed")
    parser.add_argument("--deployed", type=Path, help="active guidance for procedural comparison")
    parser.add_argument("--previous-runs", type=Path, help="previous procedure run directories")
    parser.add_argument("--promotion", action="store_true", help="run the sealed procedural comparison")
    args = parser.parse_args(argv)
    if min(args.generations, args.repeat, args.timeout, args.max_steps, args.workers) <= 0:
        parser.error("generations, repeat, timeout, max-steps and workers must be positive")
    try:
        acceptance = load_objective(args.objective_config)
        if args.provider and args.model:
            provider, model = args.provider, args.model
        else:
            configured_provider, configured_model = configured_route()
            provider, model = args.provider or configured_provider, args.model or configured_model
    except ValueError as error:
        parser.error(str(error))
    except OSError as error:
        parser.error(str(error))
    if acceptance.objective == EFFICIENCY and args.repeat < acceptance.evaluation_repeats:
        parser.error("the efficiency objective requires the configured number of repeats")
    if args.promotion and args.confirm_non_isolated:
        parser.error("promotion requires isolated execution")

    root = Path(__file__).resolve().parents[1]
    out = args.out.resolve()
    if out.exists():
        parser.error("--out must be a new directory so previous evidence cannot be overwritten")
    if args.procedure or args.family:
        if not args.procedure or not args.family or args.baseline_run or args.train_suite != "classic" or args.workers != 1:
            parser.error("procedure optimization requires --procedure and --family, without general training options")
        from evolve.procedural_cli import run_procedure
        return run_procedure(args, out, provider, model, acceptance)
    if args.deployed or args.previous_runs or args.promotion or args.benchmark_mode != "fixed":
        parser.error("procedure evaluation options require --procedure and --family")
    baseline_dir = root / "evolve" / "artifacts" / "candidate-000"
    baseline = None
    if args.baseline_run is not None:
        if args.repeat < 3:
            parser.error("--baseline-run requires at least three repeats")
        try:
            baseline = load_baseline(args.baseline_run, baseline_dir, provider=provider, model=model,
                                     repeat=args.repeat, timeout=args.timeout, max_steps=args.max_steps,
                                     train_suite=args.train_suite, workers=args.workers,
                                     exploratory_local=args.confirm_non_isolated)
        except (OSError, ValueError) as error:
            parser.error(str(error))
        passes = [sum(run.passed for run in baseline.runs if run.repeat == index)
                  for index in range(1, args.repeat + 1)]
        spread = statistics.stdev(passes)
        acceptance = replace(acceptance, min_gain_tasks=threshold_from_baseline_spread(spread))
    artifacts = out / "artifacts"
    artifacts.mkdir(parents=True)
    shutil.copytree(baseline_dir, artifacts / "candidate-000")
    frozen = {**asdict(acceptance), "mandatory_tasks": sorted(acceptance.mandatory_tasks),
              "exempt_tasks": sorted(acceptance.exempt_tasks), "evaluation_repeats_used": args.repeat,
              "required_additional_passes": required_gain(acceptance.min_gain_tasks, args.repeat),
              "promotion_eligible": False, "non_isolated": args.confirm_non_isolated}
    if baseline is not None:
        frozen.update(baseline_run=baseline.source, passes_per_repeat=passes, sample_std_tasks=spread)
    (out / "acceptance.json").write_text(json.dumps(frozen, indent=2) + "\n", encoding="utf-8")
    state = out / "state"
    ledger = TokenLedger(out / "variation_usage.jsonl")
    task_ids = train_task_ids_from_manifest(train_manifest_path(args.train_suite))
    rules = ProposalRules(task_ids=task_ids)
    metric = acceptance.primary_metric if acceptance.objective == EFFICIENCY else None
    agent = VariationAgent(HermesModelClient(provider, model), rules, ledger, iteration_budget=args.max_steps,
                           efficiency_metric=metric)
    evaluator = BenchmarkEvaluator(root, out / "runs", provider, model, args.repeat, args.timeout,
                                   args.max_steps, args.train_suite, args.workers, args.confirm_non_isolated)
    loop = EvolutionLoop(artifacts, state, evaluator, agent,
                         LineageStore(state / "lineage.jsonl"), ledger,
                         LoopConfig(max_generations=args.generations, acceptance=acceptance,
                                    proposal_rules=rules, stop_at_ceiling=True))
    summary = loop.run(baseline_result=baseline)
    result = {"provider": provider, "model": model, "train_suite": args.train_suite, "stop_reason": summary.stop_reason,
              "current_parent_id": summary.current_parent_id,
              "learning_tokens": ledger.total(),
              "decisions": [{"candidate_id": record["candidate_id"],
                             "decision_reason": record["decision_reason"],
                             "score": record["score"]} for record in summary.records],
              "out": str(out)}
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
