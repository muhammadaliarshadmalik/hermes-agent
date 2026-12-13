"""Read the opt-in objective for a bounded AVO run."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from evolve.acceptance import AcceptanceParams
from evolve.efficiency import CORRECTNESS


def load_objective(path: Path | None) -> AcceptanceParams:
    if path is None:
        return AcceptanceParams()
    import hermes_yaml

    try:
        raw = hermes_yaml.safe_load(path.read_text(encoding="utf-8"))
    except hermes_yaml.YAMLError as error:
        raise ValueError("invalid objective YAML") from error
    if not isinstance(raw, Mapping):
        raise ValueError("objective config must be a mapping")
    optimization = raw.get("optimization", {})
    acceptance = raw.get("acceptance", {})
    if not isinstance(optimization, Mapping) or not isinstance(acceptance, Mapping):
        raise ValueError("optimization and acceptance must be mappings")
    objective = optimization.get("objective", acceptance.get("objective", CORRECTNESS))
    if acceptance.get("objective", objective) != objective:
        raise ValueError("optimization and acceptance objectives must agree")
    metric = optimization.get("primary_metric", "total_execution_tokens")
    tasks = acceptance.get("mandatory_tasks", [])
    threshold = acceptance.get("minimum_reduction_percent", acceptance.get("minimum_token_reduction_percent", 10))
    if ("minimum_token_reduction_percent" in acceptance and metric != "total_execution_tokens"):
        raise ValueError("use minimum_reduction_percent for a non-token primary metric")
    if (not isinstance(tasks, list) or any(not isinstance(task, str) or not task for task in tasks)
            or acceptance.get("require_no_mandatory_regressions", True) is not True):
        raise ValueError("mandatory tasks must be a list and mandatory regression protection must be enabled")
    if type(threshold) not in (int, float):
        raise ValueError("minimum reduction percent must be numeric")
    return AcceptanceParams(
        objective=objective, primary_metric=metric, minimum_reduction_percent=threshold,
        evaluation_repeats=acceptance.get("evaluation_repeats", 3), mandatory_tasks=frozenset(tasks),
    )
