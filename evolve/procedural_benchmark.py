"""Standalone evaluation of frozen procedure cases through the existing benchmark runner."""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, replace
from pathlib import Path

from bench.runner.executor import load_bundle, run_task, task_suite_hash
from bench.tasks.catalog import Task
from evolve.results import EvaluationResult, task_run_from_report


@dataclass(frozen=True)
class EvaluationSettings:
    provider: str
    model: str
    repeats: int = 3
    timeout: float = 120
    max_steps: int = 15
    exploratory_local: bool = False

    def __post_init__(self) -> None:
        if self.repeats < 1 or self.timeout <= 0 or self.max_steps < 1:
            raise ValueError("repeats, timeout and max_steps must be positive")


def benchmark_version(fixtures: object) -> str:
    frozen = json.dumps(fixtures, sort_keys=True, ensure_ascii=False)
    return "sha256:" + hashlib.sha256(frozen.encode()).hexdigest()


class StandaloneEvaluator:
    def __init__(self, tasks: tuple[Task, ...], settings: EvaluationSettings, output: Path):
        self.tasks = tasks
        self.settings = settings
        self.output = output
        if not tasks or len({task.task_id for task in tasks}) != len(tasks):
            raise ValueError("benchmark requires non-empty, unique task IDs")

    def evaluate(self, candidate_dir: Path, split: str) -> EvaluationResult:
        if {task.split for task in self.tasks} != {split}:
            raise ValueError("evaluation split differs from the frozen suite")
        cfg = self.settings
        if cfg.exploratory_local and split != "train":
            raise ValueError("non-isolated execution is ineligible for sealed procedural evaluation")
        bundle = load_bundle(candidate_dir)
        mode = "exploratory_local" if cfg.exploratory_local else "isolated_docker"
        run_id = f"{bundle.candidate_id}-{split}-{uuid.uuid4().hex}"
        out = self.output / run_id
        runs = []
        for repeat in range(1, cfg.repeats + 1):
            for task in self.tasks:
                report = run_task(
                    task, bundle, run_id=run_id, out_dir=out, repeat=repeat, seed=42 + repeat - 1,
                    timeout=cfg.timeout, max_steps=cfg.max_steps, model=cfg.model,
                    provider=cfg.provider, mock=False, execution_mode=mode,
                )
                receipt_path = out / "usage" / f"{task.task_id}__r{repeat}.json"
                receipt = json.loads(receipt_path.read_text(encoding="utf-8")) if receipt_path.is_file() else None
                runs.append(replace(task_run_from_report(report, repeat)[0], usage=receipt))
        settings = {
            "provider": cfg.provider, "model": cfg.model, "execution_mode": mode,
            "task_suite_sha256": task_suite_hash(self.tasks), "seed": 42, "max_steps": cfg.max_steps,
            "timeout_seconds": cfg.timeout, "temperature_requested": None,
        }
        return EvaluationResult(tuple(runs), split=split, source=out.as_posix(), settings=settings)
