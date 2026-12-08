"""Live model and benchmark adapters for the standalone evolution loop."""
from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

from evolve.isolation import run_runner
from evolve.results import EvaluationResult, TaskRun, load_run_dir
from evolve.variation import ModelResponse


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
            int(getattr(usage, "prompt_tokens", 0) or 0),
            int(getattr(usage, "completion_tokens", 0) or 0),
        )


class BenchmarkEvaluator:
    """Run B1's benchmark with the same route used by the variation agent."""

    def __init__(self, root: Path, output_dir: Path, provider: str, model: str,
                 repeat: int = 3, timeout: float = 120, max_steps: int = 15,
                 *, development_tasks: tuple[str, ...] = ()) -> None:
        self.root = root
        self.output_dir = output_dir
        self.provider = provider
        self.model = model
        self.repeat = repeat
        self.timeout = timeout
        self.max_steps = max_steps
        self.development_tasks = development_tasks
        self._number = 0

    def evaluate(self, candidate_dir: Path, split: str) -> EvaluationResult:
        if split != "train":
            raise ValueError("evolution may evaluate only the train split")
        self._number += 1
        out = self.output_dir / f"{candidate_dir.name}-eval-{self._number:03d}"
        command = [sys.executable, "-m", "bench", "run", "--candidate", str(candidate_dir.resolve()),
                   "--split", "train", "--repeat", str(self.repeat), "--out", str(out.resolve()),
                   "--timeout", str(self.timeout), "--max-steps", str(self.max_steps),
                   "--provider", self.provider, "--model", self.model]
        for task_id in self.development_tasks:
            command.extend(("--task-id", task_id))
        result = run_runner(command, cwd=self.root, capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
        if result.returncode not in (0, 1, 2):
            raise RuntimeError(f"benchmark exited {result.returncode}: {result.stderr[-500:]}")
        if result.returncode == 2:
            raise RuntimeError(f"benchmark rejected the run: {result.stderr[-500:]}")
        evaluation = load_run_dir(out)
        if self.development_tasks and evaluation.complete:
            expected = {(task_id, repeat) for task_id in self.development_tasks
                        for repeat in range(1, self.repeat + 1)}
            if {run.key for run in evaluation.runs} != expected or evaluation.split != "train":
                raise ValueError("development report does not cover the selected family suite")
            # The runner marks subsets partial relative to the general suite. The exact
            # matrix above makes this report complete for the selected procedural suite.
            evaluation = replace(evaluation, partial=False)
        return evaluation

    def rerun(self, candidate_dir: Path, runs: list[TaskRun]) -> list[TaskRun]:
        # A per-task rerun is explicitly a partial run. Its reports replace errors in the
        # original full run; the partial summary is never passed to the acceptance gate.
        replacements = []
        for run in runs:
            self._number += 1
            out = self.output_dir / f"{candidate_dir.name}-retry-{self._number:03d}"
            command = [sys.executable, "-m", "bench", "run", "--candidate", str(candidate_dir.resolve()),
                       "--split", "train", "--repeat", "1", "--task-id", run.task_id,
                       "--out", str(out.resolve()), "--timeout", str(self.timeout),
                       "--max-steps", str(self.max_steps), "--provider", self.provider,
                       "--model", self.model]
            result = run_runner(command, cwd=self.root, capture_output=True, text=True,
                                encoding="utf-8", errors="replace")
            if result.returncode == 2:
                raise RuntimeError(f"benchmark rejected retry: {result.stderr[-500:]}")
            retry = load_run_dir(out).runs[0]
            replacements.append(TaskRun(run.task_id, run.repeat, retry.outcome, retry.passed,
                                        retry.tokens, retry.steps, retry.time_seconds,
                                        retry.failure_reason))
        return replacements
