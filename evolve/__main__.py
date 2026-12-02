"""Run live, train-only candidate evolution with Hermes' configured main model."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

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
    parser.add_argument("--generations", type=int, default=2)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--max-steps", type=int, default=15)
    args = parser.parse_args(argv)
    if args.generations < 1 or args.repeat < 1 or args.timeout <= 0 or args.max_steps < 1:
        parser.error("generations, repeat, timeout and max-steps must be positive")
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
    artifacts.mkdir(parents=True)
    shutil.copytree(root / "evolve" / "artifacts" / "candidate-000", artifacts / "candidate-000")
    state = out / "state"
    ledger = TokenLedger()
    agent = VariationAgent(HermesModelClient(provider, model), ProposalRules(), ledger)
    evaluator = BenchmarkEvaluator(root, out / "runs", provider, model, args.repeat, args.timeout, args.max_steps)
    loop = EvolutionLoop(artifacts, state, evaluator, agent,
                         LineageStore(state / "lineage.jsonl"), ledger,
                         LoopConfig(max_generations=args.generations))
    summary = loop.run()
    result = {"provider": provider, "model": model, "stop_reason": summary.stop_reason,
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
