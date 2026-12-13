"""Live model and benchmark adapters for the standalone evolution loop."""
from __future__ import annotations

import json
import platform
import sys
from dataclasses import replace
from pathlib import Path

from bench.tasks.catalog import train_manifest_path
from evolve.candidate import validate_candidate
from evolve.isolation import run_runner
from evolve.proposal import train_task_ids_from_manifest
from evolve.results import EvaluationResult, TaskRun, load_run_dir
from evolve.variation import ModelResponse
from evolve.versioning import hash_directory


def load_baseline(run_dir: Path, candidate: Path, *, provider: str, model: str,
                  repeat: int, timeout: float, max_steps: int, train_suite: str = "classic",
                  workers: int = 1, exploratory_local: bool = False) -> EvaluationResult:
    """Reuse only complete live training evidence for this artifact and run settings."""
    from bench.runner.executor import load_baseline_config

    run_dir = run_dir.resolve()
    bundle = validate_candidate(candidate)
    defaults = load_baseline_config()
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    if not isinstance(summary, dict):
        raise ValueError("baseline summary must be a JSON object")
    if summary.get("train_suite", "classic") != train_suite:
        raise ValueError("baseline settings differ: train_suite")
    if summary.get("workers", 1) != min(repeat, workers):
        raise ValueError("baseline settings differ: workers")
    if summary.get("execution_mode", "isolated_docker") != (
            "exploratory_local" if exploratory_local else "isolated_docker"):
        raise ValueError("baseline settings differ: execution_mode")
    expected = {
        "split": "train", "mock": False, "partial": False,
        "provider": provider, "model": model, "repeat": repeat, "timeout_seconds": timeout,
        "max_steps": max_steps, "temperature_requested": None, "seed": defaults["default_seed"],
        "candidate_id": bundle["candidate_id"], "candidate_hash": hash_directory(candidate),
        "pinned_commit": defaults["pinned_commit"], "platform": platform.platform(),
        "python": sys.version.split()[0],
    }
    mismatches = [name for name, value in expected.items() if name not in summary or summary[name] != value]
    if mismatches:
        raise ValueError("baseline settings differ: " + ", ".join(mismatches))
    result = load_run_dir(run_dir)
    task_ids = train_task_ids_from_manifest(train_manifest_path(train_suite))
    reported_tasks = summary.get("task_ids")
    expected_runs = {(task_id, index) for task_id in task_ids for index in range(1, repeat + 1)}
    if (not result.complete or result.split != "train" or result.error_runs
            or not isinstance(reported_tasks, list) or sorted(task_ids) != sorted(map(str, reported_tasks))
            or {run.key for run in result.runs} != expected_runs):
        raise ValueError("baseline must cover every training task and repeat without task errors")
    return result


def configured_route() -> tuple[str, str]:
    """Use the same explicit provider and model configured for the main Hermes agent."""
    from hermes_cli.config import load_config_readonly

    model = load_config_readonly().get("model") or {}
    if isinstance(model, str):
        raise ValueError("Hermes has no selected main model. Run 'hermes model' to choose and sign in to a provider")
    provider = str(model.get("provider") or "").strip()
    name = str(model.get("default") or "").strip()
    if not provider or not name:
        raise ValueError("Hermes has no selected main model. Run 'hermes model' to choose and sign in to a provider")
    return provider, name


class HermesModelClient:
    """Text-only variation call through Hermes' existing provider routing and credentials."""

    def __init__(self, provider: str, model: str) -> None:
        self.provider = provider
        self.model = model

    def complete(self, system: str, user: str) -> ModelResponse:
        from agent.auxiliary_client import call_llm

        response = call_llm(
            task="evolution_proposal", provider=self.provider, model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            tools=None, timeout=120,
        )
        text = response.choices[0].message.content
        if not isinstance(text, str):
            raise RuntimeError("variation model returned no text")
        usage = getattr(response, "usage", None)
        return ModelResponse(
            text,
            getattr(usage, "prompt_tokens", None),
            getattr(usage, "completion_tokens", None),
        )


class BenchmarkEvaluator:
    """Run B1's benchmark with the same route used by the variation agent."""

    def __init__(self, root: Path, output_dir: Path, provider: str, model: str,
                 repeat: int = 3, timeout: float = 120, max_steps: int = 15,
                 train_suite: str = "classic", workers: int = 1, exploratory_local: bool = False) -> None:
        self.root = root
        self.output_dir = output_dir
        self.provider = provider
        self.model = model
        self.repeat = repeat
        self.timeout = timeout
        self.max_steps = max_steps
        self.train_suite = train_suite
        self.workers = workers
        self.mode_args = ["--confirm-non-isolated"] if exploratory_local else []
        self._number = 0

    def evaluate(self, candidate_dir: Path, split: str) -> EvaluationResult:
        if split != "train":
            raise ValueError("evolution may evaluate only the train split")
        self._number += 1
        out = self.output_dir / f"{candidate_dir.name}-eval-{self._number:03d}"
        command = [sys.executable, "-m", "bench", "run", "--candidate", str(candidate_dir.resolve()),
                   "--split", "train", "--train-suite", self.train_suite, "--repeat", str(self.repeat), "--out", str(out.resolve()),
                   "--workers", str(self.workers),
                   "--timeout", str(self.timeout), "--max-steps", str(self.max_steps),
                   "--provider", self.provider, "--model", self.model, *self.mode_args]
        result = run_runner(command, cwd=self.root, capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
        if result.returncode == 2:
            raise RuntimeError(f"benchmark rejected the run: {result.stderr[-500:]}")
        if result.returncode not in (0, 1) or not (out / "summary.json").is_file():
            return EvaluationResult((), complete=False, source=out.as_posix())
        return load_run_dir(out)

    def rerun(self, candidate_dir: Path, runs: list[TaskRun]) -> list[TaskRun]:
        # A per-task rerun is explicitly a partial run. Its reports replace errors in the
        # original full run; the partial summary is never passed to the acceptance gate.
        replacements = []
        from bench.runner.executor import load_baseline_config

        default_seed = load_baseline_config()["default_seed"]
        for run in runs:
            self._number += 1
            out = self.output_dir / f"{candidate_dir.name}-retry-{self._number:03d}"
            command = [sys.executable, "-m", "bench", "run", "--candidate", str(candidate_dir.resolve()),
                       "--split", "train", "--train-suite", self.train_suite, "--repeat", "1", "--task-id", run.task_id,
                       "--seed", str(default_seed + run.repeat - 1),
                       "--out", str(out.resolve()), "--timeout", str(self.timeout),
                       "--max-steps", str(self.max_steps), "--provider", self.provider,
                       "--model", self.model]
            command.extend(self.mode_args)
            result = run_runner(command, cwd=self.root, capture_output=True, text=True,
                                encoding="utf-8", errors="replace")
            if result.returncode == 2:
                raise RuntimeError(f"benchmark rejected retry: {result.stderr[-500:]}")
            if result.returncode not in (0, 1) or not (out / "summary.json").is_file():
                continue
            retry = load_run_dir(out)
            if retry.complete and retry.partial and len(retry.runs) == 1 and retry.runs[0].task_id == run.task_id:
                replacements.append(replace(retry.runs[0], repeat=run.repeat))
        return replacements
