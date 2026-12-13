"""Summarize task receipts and learning costs without dropping failed trials."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import fmean, stdev

from evolve.efficiency import break_even_tasks


def _reported_totals(counts: list[int | float | None]) -> dict:
    observed = [value for value in counts if value is not None]
    return {
        "total": sum(observed) if counts and len(observed) == len(counts) else None,
        "known_sum": sum(observed),
        "unavailable": len(counts) - len(observed),
    }


def summarize_execution(rows: list[dict]) -> dict:
    tokens = _reported_totals([
        row.get("total_execution_tokens") if row.get("usage_source") == "provider_reported" else None
        for row in rows
    ])
    passed = sum(row["outcome"] == "passed" for row in rows)
    total = tokens["total"]
    metrics = {}
    for name in ("model_calls", "tool_calls", "agent_steps", "time_seconds", "cached_input_tokens"):
        measurements = [row.get(name) for row in rows]
        metrics[name] = fmean(measurements) if measurements and None not in measurements else None
    repeats = {}
    for row in rows:
        repeats.setdefault(row["repeat"], []).append(row.get("total_execution_tokens"))
    repeat_means = [fmean(values) for values in repeats.values() if None not in values]
    return {
        "attempted": len(rows), "passed": passed,
        "infrastructure_failures": sum(bool(row.get("infrastructure_failure")) for row in rows),
        "tokens": tokens, "tokens_per_attempt": total / len(rows) if total is not None else None,
        "tokens_per_success": total / passed if passed and total is not None else None,
        "repeat_mean_token_sample_std": stdev(repeat_means) if total is not None and len(repeat_means) > 1 else None,
        "per_attempt": metrics,
    }


def execution_receipts(root: Path) -> list[dict]:
    return [json.loads(path.read_text(encoding="utf-8"))
            for path in sorted(root.rglob("*.json")) if path.parent.name == "usage"]


def summarize_learning(root: Path) -> dict:
    evaluations = execution_receipts(root)
    stages = {}
    for path in sorted(root.rglob("variation_usage.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            prompt, completion = row["prompt_tokens"], row["completion_tokens"]
            stages.setdefault(row["purpose"], []).append(
                prompt + completion if prompt is not None and completion is not None else None
            )
    for row in evaluations:
        stage = row.get("cost_stage")
        if stage is None:
            stage = "promotion_evaluation" if row.get("split") == "heldout" else "development_evaluation"
        stages.setdefault(stage, []).append(
            row.get("total_execution_tokens") if row.get("usage_source") == "provider_reported" else None
        )
    by_stage = {stage: _reported_totals(values) for stage, values in stages.items()}
    total = _reported_totals([count for values in stages.values() for count in values])
    return {"measured_stages": by_stage, "learning_tokens": total,
            "evaluation_attempts": len(evaluations), "variation_receipts_available": any(
                name.startswith("proposal") for name in stages
            )}


def projected_amortization(incumbent: list[dict], optimized: list[dict], additional_learning_tokens: int) -> dict:
    def pairs(rows):
        return {(row["task_id"], row["repeat"]): row for row in rows}

    before, after = pairs(incumbent), pairs(optimized)
    if (not before or before.keys() != after.keys()
            or len(before) != len(incumbent) or len(after) != len(optimized)):
        raise ValueError("amortization requires one-to-one matched task attempts")
    for key, first in before.items():
        second = after[key]
        if (first["outcome"] != second["outcome"] or first.get("infrastructure_failure")
                or second.get("infrastructure_failure")):
            return {"status": "correctness_or_execution_differs", "break_even_tasks": None}
        if any(first.get(field) != second.get(field) for field in ("provider", "actual_model", "execution_mode")):
            raise ValueError("amortization requires comparable execution settings")
    baseline = summarize_execution(incumbent)["tokens_per_attempt"]
    candidate = summarize_execution(optimized)["tokens_per_attempt"]
    if baseline is None or candidate is None:
        return {"status": "usage_unavailable", "break_even_tasks": None}
    return {
        "status": "positive_savings" if baseline > candidate else "no_positive_savings",
        "additional_learning_tokens": additional_learning_tokens,
        "incumbent_tokens_per_task": baseline, "optimized_tokens_per_task": candidate,
        "savings_per_task": baseline - candidate,
        "break_even_tasks": break_even_tasks(additional_learning_tokens, baseline, candidate),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execution", type=Path, required=True)
    parser.add_argument("--learning", type=Path)
    parser.add_argument("--optimized-execution", type=Path)
    parser.add_argument("--additional-learning-tokens", type=int)
    args = parser.parse_args()
    if (args.optimized_execution is None) != (args.additional_learning_tokens is None):
        parser.error("amortization requires --optimized-execution and --additional-learning-tokens")
    attempts = execution_receipts(args.execution)
    execution = summarize_execution(attempts)
    result = {"execution": execution}
    if args.learning is not None:
        learning = summarize_learning(args.learning)
        a, b = execution["tokens"]["total"], learning["learning_tokens"]["total"]
        result.update(learning=learning, combined_measured_tokens=a + b if a is not None and b is not None else None)
    if args.optimized_execution is not None:
        result["projected_amortization"] = projected_amortization(
            attempts, execution_receipts(args.optimized_execution), args.additional_learning_tokens
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
