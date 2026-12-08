"""Refine a recorded config procedure and test the selected guidance on distinct inputs."""

import argparse
import hashlib
import json
import re
from dataclasses import replace
from itertools import count
from pathlib import Path

from bench.runner.executor import Bundle, run_task
from bench.tasks.procedural_discrimination import CASES, SPARSE_TICKETS
from evolve.ledger import TokenLedger
from evolve.live import HermesModelClient, configured_route
from evolve.procedural import FixtureVerdict, ProceduralFixture, ProceduralSuite, refine_procedure
from evolve.proposal import ProposalRules
from evolve.variation import VariationAgent
from utils import atomic_write_text


def _variant(task_id: str, section: str, legacy: str, target: str, multiplier: int):
    exemplar = CASES["config"]
    substitutions = {"timeout_ms": target, "timeout": legacy, "'server'": f"'{section}'",
                     '"server"': f'"{section}"', "1000": str(multiplier), "3000": str(3 * multiplier)}
    # Match original tokens simultaneously if a replacement resembles another token.
    pattern = re.compile("|".join(map(re.escape, substitutions)))

    def translate(value: str) -> str:
        return pattern.sub(lambda match: substitutions[match[0]], value)

    return replace(
        exemplar, task_id=task_id, check=translate(exemplar.check),
        prompt=f"Complete the settings migration from {section}.{legacy} to {section}.{target}. "
               "Preserve the effective setting and leave unrelated configuration alone.",
        files={path: translate(text) for path, text in exemplar.files.items()},
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--generations", type=int, default=3)
    parser.add_argument("--repair-steps", type=int, choices=range(4), default=0)
    parser.add_argument("--stop-at-ceiling", action="store_true")
    args = parser.parse_args()
    if args.repeats < 1 or args.generations < 1:
        parser.error("repeats and generations must be positive")
    provider, model = configured_route()
    if (provider, model) != ("openai-codex", "gpt-6-luna"):
        parser.error("configure the requested openai-codex / gpt-6-luna route")
    original = args.seed.read_bytes().decode("utf-8")
    out = args.out.resolve()
    out.mkdir(parents=True)
    trials = []
    result = {
        "provider": provider, "model": model, "repeats": args.repeats,
        "generations": args.generations, "seed": str(args.seed), "trials": trials,
        "min_gain_trials": 1,
        "repair_steps": args.repair_steps,
        "stop_at_ceiling": args.stop_at_ceiling,
    }
    trial_ids = count(1)

    def evaluate(task, body: str) -> FixtureVerdict:
        index = next(trial_ids)
        digest = hashlib.sha256(body.encode()).hexdigest()
        trial_dir = out / "trials" / f"{index:03d}"
        bundle = Bundle("procedure", None, body, digest, trial_dir)
        report = run_task(task, bundle, run_id=f"trial-{index:03d}", out_dir=trial_dir,
                          repeat=None, seed=42, timeout=120, max_steps=12,
                          model=model, provider=provider, mock=False)
        trials.append({"trial": index, "task": task.task_id, "body_hash": digest, "report": report})
        atomic_write_text(out / "result.json", json.dumps(result, indent=2) + "\n")
        if report["outcome"] == "error":
            raise RuntimeError(f"workspace evaluator infrastructure failure for {task.task_id}")
        return FixtureVerdict(report["passed"], report["failure_reason"])

    development = replace(CASES["config"], prompt=SPARSE_TICKETS["config"])
    promotion = _variant("config-promotion", "storage", "retention_days", "retention_hours", 24)
    future = _variant("config-unseen", "sync", "interval_minutes", "interval_seconds", 60)
    suite = ProceduralSuite("config-workspace-v1", (
        ProceduralFixture(development.task_id, lambda body: evaluate(development, body)),
    ), (ProceduralFixture(promotion.task_id, lambda body: evaluate(promotion, body)),))
    rules = ProposalRules()
    agent = VariationAgent(HermesModelClient(provider, model), rules, TokenLedger(), procedural=True)
    finalist = refine_procedure(
        original=original, active="", artifact_id="config", suite=suite, agent=agent,
        out=out / "evolution", repeats=args.repeats, generations=args.generations,
        min_gain_tasks=1 / args.repeats,
        stop_at_ceiling=args.stop_at_ceiling, repair_steps=args.repair_steps,
    )
    result["finalist"] = finalist.candidate_id if finalist else None
    result["future"] = {arm: sum(evaluate(future, body).passed for _ in range(args.repeats))
                        for arm, body in (("unguided", ""), ("prime_original", original),
                                          ("avo_gate_output", finalist.body if finalist else ""))}
    atomic_write_text(out / "result.json", json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
