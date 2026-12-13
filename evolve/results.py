"""Read and summarize B1's evaluation output (week 3, B2).

Layout confirmed by B1 for one run directory:

    reports/<task_id>__rN.json   one ScoreReport per task run; repeat N is only in the file name
    reports/<task_id>.json       a ``--repeat 1`` run has NO suffix; no suffix means repeat 1
    summary.json                 written last; has ``finished_at`` when the run completed

No task id contains ``__`` (B1 checked all of them), so the file name parses unambiguously.

A run with no summary.json (killed mid-run, exit code 2) is NO EVIDENCE: ``complete`` is False.
A run with ``partial: true`` in summary.json (only a ``--task-id`` subset was run) is also no
evidence for accept/reject decisions: ``partial`` is True. ``error_or_timeout`` in summary.json
is the number of reports with outcome error or timeout, and is cross-checked against the reports.
Everything is computed from ``outcome``, never by averaging ``score``, because error and
timeout reports have score 0.0.

Standard library only.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

OUTCOMES = ("passed", "failed", "error", "timeout")
INFRA_OUTCOMES = ("error", "timeout")
SPLITS = ("train", "heldout", "exploratory")
REPORT_SUFFIX = re.compile(r"^(?P<task>.*)__r(?P<repeat>\d+)$")


class ResultsError(ValueError):
    """A report, run directory or result set is malformed or inconsistent."""


@dataclass(frozen=True)
class TaskRun:
    """One task in one repeat."""

    task_id: str
    repeat: int
    outcome: str
    passed: bool
    tokens: int
    steps: int
    time_seconds: float
    failure_reason: str | None
    usage: dict[str, Any] | None = None

    @property
    def infra(self) -> bool:
        return self.outcome in INFRA_OUTCOMES

    @property
    def key(self) -> tuple[str, int]:
        return (self.task_id, self.repeat)


@dataclass(frozen=True)
class EvaluationResult:
    """All task runs of one evaluation of one candidate on one split."""

    runs: tuple[TaskRun, ...]
    split: str = "train"
    complete: bool = True
    source: str = ""
    partial: bool = False  # True when only a --task-id subset of the split was run
    settings: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.split not in SPLITS:
            raise ResultsError(f"split must be one of {SPLITS}, got {self.split!r}")
        if not self.runs and self.complete:
            raise ResultsError("a complete evaluation must contain task runs")
        keys = [run.key for run in self.runs]
        if len(keys) != len(set(keys)):
            raise ResultsError("duplicate (task_id, repeat) in evaluation")

    @property
    def n_runs(self) -> int:
        return len(self.runs)

    @property
    def task_ids(self) -> tuple[str, ...]:
        return tuple(sorted({run.task_id for run in self.runs}))

    @property
    def total_passes(self) -> int:
        return sum(1 for run in self.runs if run.passed)

    @property
    def pass_rate(self) -> float:
        """Passed task runs over ALL task runs (errors and timeouts count as failures)."""
        return self.total_passes / self.n_runs

    @property
    def completed_pass_rate(self) -> float | None:
        """Passed over passed plus failed (errors and timeouts excluded); None if none."""
        completed = [run for run in self.runs if not run.infra]
        if not completed:
            return None
        return sum(1 for run in completed if run.passed) / len(completed)

    @property
    def infra_runs(self) -> tuple[TaskRun, ...]:
        """Runs with outcome error or timeout (the count B1 reports as error_or_timeout)."""
        return tuple(run for run in self.runs if run.infra)

    @property
    def error_runs(self) -> tuple[TaskRun, ...]:
        """Runs with outcome error: rerun once, then the candidate is recorded as crashed."""
        return tuple(run for run in self.runs if run.outcome == "error")

    @property
    def timeout_runs(self) -> tuple[TaskRun, ...]:
        """Runs with outcome timeout: these count as ordinary failures against a candidate."""
        return tuple(run for run in self.runs if run.outcome == "timeout")

    @property
    def task_tokens(self) -> int:
        """Task execution tokens only. Learning tokens are tracked separately."""
        return sum(run.tokens for run in self.runs)

    def passes_by_task(self) -> dict[str, int]:
        counts = {task_id: 0 for task_id in self.task_ids}
        for run in self.runs:
            counts[run.task_id] += 1 if run.passed else 0
        return counts

    def runs_by_task(self) -> dict[str, list[TaskRun]]:
        grouped: dict[str, list[TaskRun]] = {task_id: [] for task_id in self.task_ids}
        for run in self.runs:
            grouped[run.task_id].append(run)
        for runs in grouped.values():
            runs.sort(key=lambda run: run.repeat)
        return grouped

    def repeats(self) -> int:
        """Number of repeats per task. Raises if tasks have different numbers of runs."""
        sizes = {len(runs) for runs in self.runs_by_task().values()}
        if len(sizes) != 1:
            raise ResultsError("tasks have different numbers of repeats")
        return sizes.pop()


def parse_report_name(filename: str) -> tuple[str, int]:
    """Return (task_id, repeat) from ``<task_id>__rN.json`` or ``<task_id>.json`` (repeat 1)."""
    if not filename.endswith(".json"):
        raise ResultsError(f"not a report file name: {filename!r}")
    stem = filename[: -len(".json")]
    match = REPORT_SUFFIX.match(stem)
    task_id, repeat = (match.group("task"), int(match.group("repeat"))) if match else (stem, 1)
    if not task_id or "__" in task_id:
        raise ResultsError(f"not a report file name: {filename!r}")
    return task_id, repeat


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def task_run_from_report(report: Any, repeat: int) -> tuple[TaskRun, str]:
    """Validate the fields B2 relies on and return the task run and its split."""
    if not isinstance(report, dict):
        raise ResultsError("report must be a JSON object")
    task_id = report.get("task_id")
    if not isinstance(task_id, str) or not task_id:
        raise ResultsError("report needs a non-empty string task_id")
    split = report.get("split")
    if split not in SPLITS:
        raise ResultsError(f"{task_id}: split must be one of {SPLITS}")
    outcome = report.get("outcome")
    if outcome not in OUTCOMES:
        raise ResultsError(f"{task_id}: outcome must be one of {OUTCOMES}")
    passed = report.get("passed")
    if not isinstance(passed, bool) or passed != (outcome == "passed"):
        raise ResultsError(f"{task_id}: passed must be true only when outcome is 'passed'")
    for field in ("tokens", "steps"):
        if not _is_int(report.get(field)) or report[field] < 0:
            raise ResultsError(f"{task_id}: {field} must be a non-negative integer")
    seconds = report.get("time_seconds")
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or seconds < 0:
        raise ResultsError(f"{task_id}: time_seconds must be a non-negative number")
    reason = report.get("failure_reason")
    if passed and reason is not None:
        raise ResultsError(f"{task_id}: failure_reason must be null when passed")
    if not passed and (not isinstance(reason, str) or not reason):
        raise ResultsError(f"{task_id}: failure_reason is required when not passed")
    run = TaskRun(
        task_id=task_id,
        repeat=repeat,
        outcome=outcome,
        passed=passed,
        tokens=report["tokens"],
        steps=report["steps"],
        time_seconds=float(seconds),
        failure_reason=reason,
    )
    return run, split


def result_from_reports(
    reports: Iterable[dict[str, Any]],
    repeat: int,
    source: str = "",
    complete: bool = True,
) -> EvaluationResult:
    """Build a one-repeat result from in-memory reports (for example MockScorer output)."""
    runs = []
    splits = set()
    for report in reports:
        run, split = task_run_from_report(report, repeat)
        runs.append(run)
        splits.add(split)
    if len(splits) > 1:
        raise ResultsError("reports mix splits")
    return EvaluationResult(tuple(runs), splits.pop() if splits else "train", complete, source)


def combine_repeats(results: Iterable[EvaluationResult], source: str = "") -> EvaluationResult:
    """Merge several one-repeat results into one multi-repeat result."""
    parts = list(results)
    if not parts:
        raise ResultsError("nothing to combine")
    splits = {part.split for part in parts}
    if len(splits) > 1:
        raise ResultsError("results mix splits")
    runs = tuple(run for part in parts for run in part.runs)
    return EvaluationResult(runs, splits.pop(), all(p.complete for p in parts), source)


def load_run_dir(run_dir: str | Path) -> EvaluationResult:
    """Read ``reports/`` and ``summary.json`` from one run directory."""
    root = Path(run_dir)
    reports_dir = root / "reports"
    if not reports_dir.is_dir():
        raise ResultsError(f"no reports folder in {root}")

    runs = []
    splits = set()
    for path in sorted(reports_dir.glob("*.json")):
        task_id, repeat = parse_report_name(path.name)
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ResultsError(f"{path.name} is not valid UTF-8 JSON: {error}") from error
        run, split = task_run_from_report(report, repeat)
        if run.task_id != task_id:
            raise ResultsError(f"{path.name}: task_id {run.task_id!r} does not match file name")
        receipt_path = root / "usage" / path.name
        if receipt_path.is_file():
            receipt = _read_summary(receipt_path)
            expected = {key: report[key] for key in ("task_id", "candidate_id", "run_id", "outcome")}
            expected["repeat"] = repeat
            if receipt is None or any(receipt.get(key) != value for key, value in expected.items()):
                raise ResultsError(f"{path.name}: execution usage does not match the score report")
            run = replace(run, usage=receipt)
        runs.append(run)
        splits.add(split)
    if len(splits) > 1:
        raise ResultsError("reports mix splits")

    summary = _read_summary(root / "summary.json")
    complete = bool(runs) and summary is not None and bool(summary.get("finished_at"))
    partial = summary is not None and summary.get("partial") is True
    counted = summary.get("error_or_timeout") if summary else None
    if complete:
        if not _is_int(counted):
            raise ResultsError("completed summary.json needs integer error_or_timeout")
        actual = sum(1 for run in runs if run.infra)
        if counted != actual:
            raise ResultsError(
                f"summary.json says error_or_timeout={counted} but the reports show {actual}"
            )
    settings = None
    if complete and summary.get("task_suite_sha256") and not summary.get("mock"):
        fields = ("provider", "model", "seed", "max_steps", "timeout_seconds", "temperature_requested",
                  "execution_mode", "execution_image", "task_suite_sha256", "workers", "platform", "python")
        settings = {field: summary.get(field) for field in fields}
        expected = {(task, repeat) for task in summary["task_ids"] for repeat in range(1, summary["repeat"] + 1)}
        if expected != {run.key for run in runs} or any(
            run.usage
            and run.usage.get("candidate_hash") != summary.get("candidate_hash", summary.get("candidate_bundle_hash"))
            for run in runs
        ):
            raise ResultsError("execution usage differs from the scheduled suite or candidate")
    return EvaluationResult(
        runs=tuple(runs),
        split=splits.pop() if splits else "train",
        complete=complete,
        source=root.as_posix(),
        partial=partial,
        settings=settings,
    )


def _read_summary(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        summary = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return summary if isinstance(summary, dict) else None


def merge_reruns(result: EvaluationResult, replacements: Iterable[TaskRun]) -> EvaluationResult:
    """Replace task runs by (task_id, repeat) with their rerun outcomes."""
    new = {run.key: run for run in replacements}
    known = {run.key for run in result.runs}
    unknown = set(new) - known
    if unknown:
        raise ResultsError(f"rerun for unknown task runs: {sorted(unknown)}")
    merged = tuple(new.get(run.key, run) for run in result.runs)
    return replace(result, runs=merged)
