"""Matched development comparisons and token amortization."""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass

from evolve.results import EvaluationResult, TaskRun

CORRECTNESS = "correctness_only"
EFFICIENCY = "correctness_preserving_efficiency"
METRICS = (
    "total_execution_tokens", "input_tokens", "output_tokens", "agent_steps",
    "model_calls", "tool_calls", "consecutive_duplicate_tool_calls", "artifact_bytes",
)
TOKEN_METRICS = frozenset(METRICS[:3])


@dataclass(frozen=True)
class EfficiencyComparison:
    reduction_percent: float
    percent_by_repeat: tuple[float, ...]
    sample_std_percent: float

    def consistently_exceeds(self, threshold: float) -> bool:
        return min(self.percent_by_repeat) > 0 and statistics.median(self.percent_by_repeat) > threshold


def _measurement(run: TaskRun, metric: str) -> int | None:
    receipt = run.usage or {}
    if metric in TOKEN_METRICS and receipt.get("usage_source") != "provider_reported":
        return None
    value = receipt.get(metric)
    return value if type(value) is int and value >= 0 else None


def comparable_execution(parent: EvaluationResult, candidate: EvaluationResult) -> bool:
    if (not parent.settings or parent.settings != candidate.settings
            or parent.infra_runs or candidate.infra_runs):
        return False
    for result in (parent, candidate):
        for run in result.runs:
            receipt = run.usage or {}
            if (not receipt.get("actual_model") or not receipt.get("provider")
                    or receipt.get("actual_model") != (result.settings or {}).get("model")
                    or receipt.get("provider") != (result.settings or {}).get("provider")
                    or receipt.get("execution_mode") != (result.settings or {}).get("execution_mode")
                    or (run.failure_reason or "").startswith("invalid_leakage")):
                return False
    return {run.key for run in parent.runs} == {run.key for run in candidate.runs}


def paired_efficiency(parent: EvaluationResult, candidate: EvaluationResult,
                      metric: str) -> EfficiencyComparison | None:
    before = {run.key: _measurement(run, metric) for run in parent.runs}
    after = {run.key: _measurement(run, metric) for run in candidate.runs}
    if before.keys() != after.keys() or None in before.values() or None in after.values():
        return None
    totals = {}
    for key, baseline in before.items():
        b, c = totals.get(key[1], (0, 0))
        totals[key[1]] = b + baseline, c + after[key]
    if not totals or any(b == 0 for b, _ in totals.values()):
        return None
    by_repeat = tuple(100 * (b - c) / b for _, (b, c) in sorted(totals.items()))
    baseline_total = sum(b for b, _ in totals.values())
    reduction = 100 * (baseline_total - sum(c for _, c in totals.values())) / baseline_total
    return EfficiencyComparison(reduction, by_repeat,
                                statistics.stdev(by_repeat) if len(by_repeat) >= 2 else 0.0)


def break_even_tasks(learning_tokens: int, incumbent_per_task: float,
                     optimized_per_task: float) -> int | None:
    if not all(math.isfinite(value) and value >= 0
               for value in (learning_tokens, incumbent_per_task, optimized_per_task)):
        raise ValueError("costs must be finite and non-negative")
    savings = incumbent_per_task - optimized_per_task
    return math.ceil(learning_tokens / savings) if savings > 0 else None
