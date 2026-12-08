"""Refine a recorded config procedure and test the selected guidance on distinct inputs."""

import argparse
import hashlib
import json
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
from evolve.workspace_curriculum import config_variant, curriculum
from utils import atomic_write_text


def _agent_completed(trajectory: Path) -> bool:
    with trajectory.open(encoding="utf-8") as stream:
        for line in stream:
            event = json.loads(line)
            if event["type"] == "agent_result":
                return event["data"].get("completed") is True
    return False


def _seed_trials(path, route, development, original):
    prior = json.loads(path.read_text(encoding="utf-8"))
    if tuple(prior.get(key) for key in ("family", "provider", "model", "prompt")) != (*route, development.prompt):
        raise ValueError("seed evidence belongs to a different workspace or model")
    return [row["report"] for row in prior["reports"]
            if row.get("body") == original and row["report"]["task_id"] == development.task_id
            and row["report"]["outcome"] in {"passed", "failed"}]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--family", choices=tuple(CASES), help="use the disjoint workspace-learning curriculum")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--generations", type=int, default=3)
    parser.add_argument("--repair-steps", type=int, choices=range(4), default=0)
    parser.add_argument("--stop-at-ceiling", action="store_true")
    parser.add_argument("--screen-only", action="store_true", help="measure development weakness without variation")
    parser.add_argument("--seed-evidence", type=Path, help="reuse this seed's completed sparse discrimination trials")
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
        "family": args.family or "config",
        "seed_sha256": hashlib.sha256(original.encode()).hexdigest(),
    }
    trial_ids = count(1)
    frozen_seed_trials = []

    def evaluate(task, body: str) -> FixtureVerdict:
        index = next(trial_ids)
        digest = hashlib.sha256(body.encode()).hexdigest()
        trial_dir = out / "trials" / f"{index:03d}"
        bundle = Bundle("procedure", None, body, digest, trial_dir)
        replay = task is development and body == original and bool(frozen_seed_trials)
        if replay:
            report = frozen_seed_trials.pop(0)
        else:
            report = run_task(task, bundle, run_id=f"trial-{index:03d}", out_dir=trial_dir,
                              repeat=None, seed=42, timeout=120, max_steps=12,
                              model=model, provider=provider, mock=False)
        completed = replay or _agent_completed(trial_dir / "trajectories" / f"{task.task_id}.jsonl")
        trials.append({"trial": index, "task": task.task_id, "body_hash": digest, "report": report,
                       "replayed": replay, "completed": completed})
        atomic_write_text(out / "result.json", json.dumps(result, indent=2) + "\n")
        if report["outcome"] not in {"passed", "failed"} or not completed:
            raise RuntimeError(f"workspace evaluator did not complete {task.task_id}")
        return FixtureVerdict(report["passed"], report["failure_reason"])

    if args.family:
        cases = curriculum(args.family)
        development, promotion, future = (cases[key] for key in ("development", "promotion", "future"))
    else:
        development = replace(CASES["config"], prompt=SPARSE_TICKETS["config"])
        promotion = config_variant("config-promotion", "storage", "retention_days", "retention_hours", 24)
        future = config_variant("config-unseen", "sync", "interval_minutes", "interval_seconds", 60)
    if args.seed_evidence:
        try:
            frozen_seed_trials = _seed_trials(
                args.seed_evidence, (args.family or "config", provider, model), development, original,
            )
        except ValueError as error:
            parser.error(str(error))
        if len(frozen_seed_trials) != args.repeats:
            parser.error("repeats must match the completed source trials for the exact original")
        result["seed_evidence"] = str(args.seed_evidence)
    if args.screen_only:
        result["development_passes"] = sum(evaluate(development, original).passed for _ in range(args.repeats))
        atomic_write_text(out / "result.json", json.dumps(result, indent=2) + "\n")
        return
    suite = ProceduralSuite(f"{args.family or 'config'}-workspace-v1", (
        ProceduralFixture(development.task_id, lambda body: evaluate(development, body)),
    ), (ProceduralFixture(promotion.task_id, lambda body: evaluate(promotion, body)),))
    rules = ProposalRules()
    agent = VariationAgent(HermesModelClient(provider, model), rules, TokenLedger(), procedural=True)
    finalist = refine_procedure(
        original=original, active="", artifact_id=args.family or "config", suite=suite, agent=agent,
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
