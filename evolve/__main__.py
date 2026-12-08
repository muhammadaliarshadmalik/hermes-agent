"""Run live, train-only candidate evolution with Hermes' configured main model."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from evolve.candidate import CandidateError, create_seed_candidate
from evolve.families import FIXED_DEVELOPMENT_SUITES
from evolve.ledger import TokenLedger
from evolve.lineage.store import LineageStore
from evolve.live import BenchmarkEvaluator, HermesModelClient, configured_route
from evolve.loop import EvolutionLoop, LoopConfig
from evolve.proposal import ProposalRules
from evolve.variation import VariationAgent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", help="main Hermes provider (defaults to model.provider)")
    parser.add_argument("--model", help="main Hermes model (defaults to model.default)")
    parser.add_argument("--out", type=Path, required=True, help="new directory for candidate and run evidence")
    parser.add_argument("--procedure", type=Path, help="UTF-8 procedural guidance to use as candidate zero")
    parser.add_argument("--family", choices=tuple(FIXED_DEVELOPMENT_SUITES),
                        help="use a fixed development suite for the procedure")
    parser.add_argument("--generations", type=int, default=2)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--max-steps", type=int, default=15)
    args = parser.parse_args(argv)
    if args.generations < 1 or args.repeat < 1 or args.timeout <= 0 or args.max_steps < 1:
        parser.error("generations, repeat, timeout and max-steps must be positive")
    if args.family and args.procedure is None:
        parser.error("--family requires --procedure")
    try:
        if args.provider and args.model:
            provider, model = args.provider, args.model
        else:
            configured_provider, configured_model = configured_route()
            provider, model = args.provider or configured_provider, args.model or configured_model
    except ValueError as error:
        parser.error(str(error))

    root = Path(__file__).resolve().parents[1]
    out = args.out.resolve()
    if out.exists():
        parser.error("--out must be a new directory so previous evidence cannot be overwritten")
    artifacts = out / "artifacts"
    if args.procedure is None:
        artifacts.mkdir(parents=True)
        shutil.copytree(root / "evolve" / "artifacts" / "candidate-000", artifacts / "candidate-000")
    else:
        try:
            body = args.procedure.read_bytes().decode("utf-8")
            create_seed_candidate(artifacts, body, "Imported procedural guidance")
        except (OSError, UnicodeError, CandidateError) as error:
            parser.error(str(error))
    state = out / "state"
    ledger = TokenLedger()
    agent = VariationAgent(HermesModelClient(provider, model), ProposalRules(), ledger,
                           procedural=args.procedure is not None)
    development_tasks = FIXED_DEVELOPMENT_SUITES.get(args.family, ())
    evaluator = BenchmarkEvaluator(root, out / "runs", provider, model, args.repeat,
                                   args.timeout, args.max_steps, development_tasks=development_tasks)
    loop = EvolutionLoop(artifacts, state, evaluator, agent,
                         LineageStore(state / "lineage.jsonl"), ledger,
                         LoopConfig(max_generations=args.generations,
                                    seal_baseline=args.procedure is not None))
    summary = loop.run()
    result = {"provider": provider, "model": model, "stop_reason": summary.stop_reason,
              "current_parent_id": summary.current_parent_id,
              "learning_tokens": ledger.total(),
              "decisions": [{"candidate_id": record["candidate_id"],
                             "decision_reason": record["decision_reason"],
                             "score": record["score"]} for record in summary.records],
              "out": str(out)}
    if args.family:
        result["family"] = args.family
        result["development_tasks"] = development_tasks
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
