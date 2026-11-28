"""Deterministic stand-ins for model and benchmark clients in B2 tests."""
from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from evolve.results import EvaluationResult, TaskRun
from evolve.variation import ModelResponse


class ScriptedModelClient:
    """Return scripted plain-text replies and predictable usage counts."""

    def __init__(self, replies: Iterable[str | ModelResponse], prompt_tokens: int = 100,
                 completion_tokens: int = 50) -> None:
        self.replies = list(replies)
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> ModelResponse:
        self.calls.append((system, user))
        if not self.replies:
            return ModelResponse("", self.prompt_tokens, self.completion_tokens)
        reply = self.replies.pop(0)
        if isinstance(reply, ModelResponse):
            return reply
        return ModelResponse(reply, self.prompt_tokens, self.completion_tokens)


class MockEvaluator:
    """Produce deterministic train reports from a fixture's candidate/task outcomes."""

    def __init__(self, fixture: dict[str, Any], repeats: int = 3) -> None:
        if isinstance(repeats, bool) or not isinstance(repeats, int) or repeats < 1:
            raise ValueError("repeats must be a positive integer")
        self.fixture = fixture
        self.repeats = repeats
        self.evaluations: list[str] = []
        self._tasks = [task for task in fixture.get("tasks", []) if task.get("split") == "train"]
        self._outcomes = fixture.get("scripted_outcomes", {})

    def evaluate(self, candidate_dir: Path, split: str) -> EvaluationResult:
        if split != "train":
            raise ValueError("MockEvaluator only exposes train results to the evolution loop")
        candidate_id = Path(candidate_dir).name
        self.evaluations.append(candidate_id)
        scripted = self._outcomes.get(candidate_id, {})
        runs = []
        for task in self._tasks:
            task_id = task["task_id"]
            outcome = scripted.get(task_id, "failed")
            for repeat in range(1, self.repeats + 1):
                passed = outcome == "passed"
                runs.append(TaskRun(
                    task_id=task_id,
                    repeat=repeat,
                    outcome=outcome,
                    passed=passed,
                    tokens=100,
                    steps=3,
                    time_seconds=0.1,
                    failure_reason=None if passed else f"mock {outcome} for {task_id}",
                ))
        if not runs:
            raise ValueError("mock fixture has no train tasks")
        return EvaluationResult(tuple(runs), split="train", source=f"mock://{candidate_id}/train")

    def rerun(self, candidate_dir: Path, runs: Iterable[TaskRun]) -> list[TaskRun]:
        candidate_id = Path(candidate_dir).name
        scripted = self._outcomes.get(candidate_id, {})
        fixed = []
        for original in runs:
            outcome = scripted.get(original.task_id, "failed")
            passed = outcome == "passed"
            fixed.append(TaskRun(
                original.task_id, original.repeat, outcome, passed, 100, 3, 0.1,
                None if passed else f"mock {outcome} for {original.task_id}",
            ))
        return fixed
