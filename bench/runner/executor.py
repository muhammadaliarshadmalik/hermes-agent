"""Candidate runner: loads a policy bundle, runs tasks in isolated workspaces, writes ScoreReports.

Bundle layout (policy-only): <candidate>/bundle.json + <candidate>/<policy_file>.
`skills_dir` in bundle.json, if present, is ignored.

Live mode calls run_agent.AIAgent (signature verified against the pinned run_agent.py) with an
isolated per-task HERMES_HOME (set before AIAgent, restored in finally, deleted after) so runs
never read or write the user's global ~/.hermes. Mock mode runs offline: no model, deterministic
from --seed.
"""
from __future__ import annotations

import hashlib
import inspect
import json
import os
import platform
import random
import shutil
import struct
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone, UTC
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from typing import Any, Dict, List, Optional

from bench.scorer.report import aggregate, build_score_report, write_score_report
from bench.tasks.catalog import (Task, apply_reference, list_tasks_for_split,
                                 prepare_workspace)
from bench.tasks.validators import validate_task
from bench.trajectories.capture import TrajectoryWriter, read_trajectory, trajectory_ref
from hermes_cli.config_defaults import DEFAULT_SANDBOX_IMAGE

REPO_ROOT = Path(__file__).resolve().parents[2]
BASELINE_CFG = REPO_ROOT / "bench" / "config" / "baseline.json"
MAX_POLICY_BYTES = 64 * 1024
_TEXT_EXTS = {".yaml", ".yml", ".md", ".txt", ".json"}


class BundleError(ValueError):
    pass


class UnknownTaskError(ValueError):
    pass


@dataclass(frozen=True)
class Bundle:
    candidate_id: str
    parent_id: Optional[str]
    policy_text: str
    policy_sha256: str
    path: Path
    content_hash: str | None = None


def load_baseline_config() -> dict[str, Any]:
    with open(BASELINE_CFG, encoding="utf-8") as f:
        return json.load(f)


def load_bundle(path: Path | str) -> Bundle:
    root = Path(path).resolve()
    meta_path = root / "bundle.json"
    if not meta_path.is_file():
        raise BundleError(f"bundle.json not found in {root}")
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise BundleError(f"bundle.json is not valid JSON: {e}") from e
    cid = meta.get("candidate_id")
    pf = meta.get("policy_file")
    if not isinstance(cid, str) or not cid.strip():
        raise BundleError("bundle.json: candidate_id must be a non-empty string")
    if not isinstance(pf, str) or not pf.strip():
        raise BundleError("bundle.json: policy_file must be a non-empty string")
    policy_path = (root / pf).resolve()
    if root not in policy_path.parents:
        raise BundleError("bundle.json: policy_file must be inside the bundle directory")
    if not policy_path.is_file():
        raise BundleError(f"policy file not found: {pf}")
    raw = policy_path.read_bytes().replace(bytes([13, 10]), bytes([10]))
    if len(raw) > MAX_POLICY_BYTES:
        raise BundleError(f"policy file exceeds {MAX_POLICY_BYTES} bytes")
    return Bundle(cid, meta.get("parent_id"), raw.decode("utf-8"), hashlib.sha256(raw).hexdigest(),
                  root, hash_directory(root))


def hash_directory(path: Path | str) -> str:
    """B2-compatible candidate hash: 'sha256:<hex>'.

    Algorithm (agreed with B2): sorted POSIX relative paths; for each regular file,
    an 8-byte big-endian path length, the path bytes, an 8-byte big-endian content
    length, and the content bytes. CRLF is normalized to LF inside .yaml/.yml/.md/
    .txt/.json files. Symlinks and empty directories are rejected.
    """
    root = Path(path).resolve()
    h = hashlib.sha256()
    for p in sorted(root.rglob("*"), key=lambda q: q.relative_to(root).as_posix()):
        rel = p.relative_to(root).as_posix()
        if p.is_symlink():
            raise BundleError(f"symlink not allowed in candidate: {rel}")
        if p.is_dir():
            if not any(p.iterdir()):
                raise BundleError(f"empty directory not allowed in candidate: {rel}")
            continue
        if not p.is_file():
            continue
        data = p.read_bytes()
        if p.suffix.lower() in _TEXT_EXTS:
            data = data.replace(b"\r\n", b"\n")
        rel_b = rel.encode("utf-8")
        h.update(struct.pack(">Q", len(rel_b)))
        h.update(rel_b)
        h.update(struct.pack(">Q", len(data)))
        h.update(data)
    return "sha256:" + h.hexdigest()


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def task_suite_hash(tasks: list[Task] | tuple[Task, ...]) -> str:
    fixtures = []
    for task in tasks:
        fixture = asdict(task)
        fixture["setup"] = inspect.getsource(task.setup) if task.setup else None
        fixtures.append(fixture)
    return hashlib.sha256(json.dumps(fixtures, sort_keys=True).encode("utf-8")).hexdigest()


def _external_workspace_parent() -> Path:
    """Choose a temp root outside the checkout so discovery cannot reveal its source tree."""
    repo = REPO_ROOT.resolve()
    candidates = [Path(tempfile.gettempdir())]
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(Path(local_app_data) / "Temp")
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
            resolved.relative_to(repo)
        except ValueError:
            try:
                resolved.mkdir(parents=True, exist_ok=True)
            except OSError:
                continue
            return resolved
        except OSError:
            continue
    raise RuntimeError("benchmark task workspace temp root must be outside the repository checkout")


def make_run_id(candidate_id: str, split: str) -> str:
    return f"{candidate_id}-{split}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S')}"


def _ref(out_dir: Path, run_id: str, name: str) -> str:
    """trajectory_ref: POSIX path relative to repo root when out_dir is inside it, else the default layout."""
    target = out_dir.resolve() / "trajectories" / f"{name}.jsonl"
    try:
        return target.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return trajectory_ref(run_id, name)


def _mock_agent(task: Task, ws: Path, seed: int, repeat: int, traj: TrajectoryWriter) -> dict[str, int]:
    h = int(hashlib.sha256(f"{seed}:{task.task_id}:{repeat}".encode()).hexdigest(), 16)
    solves = h % 4 != 0  # ~75% solve rate, deterministic
    if solves:
        apply_reference(task, ws)
    traj.event("mock_agent", solved=solves)
    return {"tokens": 1000 + h % 500, "steps": 3 + h % 5}


def _live_agent(task: Task, bundle: Bundle, ws: Path, model: str, provider: Optional[str],
                timeout: float, max_steps: int, traj: TrajectoryWriter,
                temperature: Optional[float] = None,
                execution_mode: str = "isolated_docker") -> dict[str, Any]:
    from bench.runner.live_agent import run_live_agent

    return run_live_agent(task, bundle, ws, model, provider, timeout, max_steps, traj,
                          temperature, execution_mode, REPO_ROOT)

def run_task(task: Task, bundle: Bundle, *, run_id: str, out_dir: Path, repeat: Optional[int],
             seed: int, timeout: float, max_steps: int, model: Optional[str],
             provider: Optional[str], mock: bool,
             temperature: Optional[float] = None,
             execution_mode: str = "isolated_docker") -> dict[str, Any]:
    name = task.task_id if repeat is None else f"{task.task_id}__r{repeat}"
    traj_path = out_dir / "trajectories" / f"{name}.jsonl"
    outcome, reason, usage = "failed", None, {"tokens": 0, "steps": 0}
    audit: dict[str, Any] = {"classification": "not_applicable", "audit_complete": False}
    t0 = time.monotonic()
    with TrajectoryWriter(traj_path) as traj, tempfile.TemporaryDirectory(
            prefix="benchws_", dir=_external_workspace_parent(), ignore_cleanup_errors=True) as td:
        ws = prepare_workspace(task, Path(td) / "ws")
        try:
            ws.resolve().relative_to(REPO_ROOT.resolve())
        except ValueError:
            pass
        else:
            raise RuntimeError("benchmark task workspace resolved inside the repository checkout")
        traj.event("task_start", task_id=task.task_id, split=task.split, candidate_id=bundle.candidate_id,
                   policy_sha256=bundle.policy_sha256, model=model, provider=provider, mock=mock,
                   seed=seed, timeout=timeout, max_steps=max_steps, temperature_requested=temperature)
        stage = "harness"
        before_files: dict[str, Any] = {}
        if execution_mode == "exploratory_local":
            from bench.runner.exploratory_audit import workspace_snapshot

            before_files = workspace_snapshot(ws)
        try:
            stage = "mock" if mock else "hermes"
            if mock:
                usage = _mock_agent(task, ws, seed, repeat or 1, traj)
            else:
                usage = _live_agent(task, bundle, ws, model, provider, timeout, max_steps, traj, temperature,
                                    execution_mode=execution_mode)
            if execution_mode == "exploratory_local":
                from bench.runner.exploratory_audit import (
                    collect_changed_outputs, workspace_link_audit, workspace_snapshot,
                )

                audit = usage.pop("_audit", {"classification": "inconclusive_audit", "audit_complete": False,
                                               "findings": [], "tool_calls": [], "tool_call_count": 0})
                audit["model_api_calls"] = int(usage.pop("api_calls", 0))
                after_files = workspace_snapshot(ws)
                audit["workspace_files"] = {"initial": sorted(before_files), "final": sorted(after_files)}
                links = workspace_link_audit(ws)
                audit["workspace_links"] = links
                for link in links:
                    if not link["target_inside_workspace"]:
                        audit.setdefault("findings", []).append({
                            "kind": "workspace_link_escape", "path": link["path"], "target": link["target"],
                        })
                        audit["classification"] = "invalid_leakage"
                audit["outputs"] = collect_changed_outputs(
                    before_files, after_files, ws, out_dir / "outputs" / name)
                if audit.get("classification") == "invalid_leakage":
                    outcome, reason = "failed", "invalid_leakage: trajectory showed an access outside permitted task data"
                    traj.event("leakage_invalidated", findings=audit.get("findings", []))
                else:
                    stage = "harness"
                    res = validate_task(task, ws)
                    traj.event("validation", passed=res.passed, reason=res.reason)
                    elapsed = time.monotonic() - t0
                    if res.passed:
                        outcome, reason = "passed", None
                    elif elapsed >= timeout:
                        outcome, reason = "timeout", f"time budget {timeout:.0f}s exhausted; validator: {res.reason}"
                    else:
                        outcome, reason = "failed", res.reason or "validator failed"
            else:
                stage = "harness"
                res = validate_task(task, ws)
                traj.event("validation", passed=res.passed, reason=res.reason)
                elapsed = time.monotonic() - t0
                if res.passed:
                    outcome, reason = "passed", None
                elif elapsed >= timeout:
                    outcome, reason = "timeout", f"time budget {timeout:.0f}s exhausted; validator: {res.reason}"
                else:
                    outcome, reason = "failed", res.reason or "validator failed"
        except Exception as e:  # agent/infra error, not a task failure
            outcome, reason = "error", f"[{stage}] {type(e).__name__}: {e}"[:300]
            traj.event("error", error=reason)
        if execution_mode == "exploratory_local":
            audit["trial_classification"] = (
                "infrastructure_failed" if outcome in ("error", "timeout")
                else "invalid_leakage" if audit.get("classification") == "invalid_leakage"
                else "completed_exploratory" if outcome == "passed" else "task_failed"
            )
            (out_dir / "audits").mkdir(parents=True, exist_ok=True)
            (out_dir / "audits" / f"{name}.json").write_text(
                json.dumps(audit, indent=2) + "\n", encoding="utf-8")
        elapsed = time.monotonic() - t0
        execution = usage.pop("_execution", {})
        traj.event("task_end", outcome=outcome, time_seconds=round(elapsed, 3), **usage)
    if outcome == "error" and not execution:
        execution = next((entry["data"] for entry in reversed(read_trajectory(traj_path))
                          if entry["type"] == "execution_usage"), {})
    if outcome in ("error", "timeout") and execution.get("total_execution_tokens") is not None:
        execution["observed_execution_tokens"] = execution.pop("total_execution_tokens")
        execution["usage_source"] = "partial_provider_usage"
    receipt = {
        "task_id": task.task_id, "repeat": repeat or 1, "run_id": run_id, "split": task.split,
        "candidate_id": bundle.candidate_id, "candidate_hash": bundle.content_hash,
        "policy_sha256": bundle.policy_sha256, "artifact_bytes": len(bundle.policy_text.encode("utf-8")),
        "provider": provider, "requested_model": model, "actual_model": None,
        "input_tokens": None, "output_tokens": None, "cached_input_tokens": None,
        "total_execution_tokens": None, "model_calls": None, "tool_calls": None, "agent_steps": None,
        "usage_source": "mock" if mock else "unavailable", **execution,
        "execution_mode": "mock" if mock else execution_mode,
        "time_seconds": elapsed, "outcome": outcome,
        "infrastructure_failure": outcome in ("error", "timeout"), "failure_reason": reason,
    }
    receipt_folder = out_dir / "usage"
    receipt_folder.mkdir(parents=True, exist_ok=True)
    (receipt_folder / f"{name}.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    report = build_score_report(
        run_id=run_id, task_id=task.task_id, candidate_id=bundle.candidate_id, split=task.split,
        outcome=outcome, tokens=usage["tokens"], steps=usage["steps"], time_seconds=elapsed,
        trajectory_ref=_ref(out_dir, run_id, name), failure_reason=reason)
    write_score_report(report, out_dir / "reports" / f"{name}.json")
    return report


def _run_repeat(index: int, *, tasks: list[Task], total: int, seed: int, run_one):
    report_repeat = None if total == 1 else index
    return [run_one(task, repeat=report_repeat, seed=seed + index - 1) for task in tasks]


def run_split(candidate_path: Path | str, split: str, *, repeat: int, seed: int,
              out: Optional[Path | str], timeout: float, max_steps: int,
              model: Optional[str], provider: Optional[str], mock: bool,
              task_ids: Optional[list[str]] = None,
              temperature: Optional[float] = None, train_suite: str = "classic", workers: int = 1,
              exploratory_local: bool = False) -> dict[str, Any]:
    """Run every task of `split` (or only `task_ids`) `repeat` times.

    Raises PermissionError for sealed heldout, UnknownTaskError for ids not in the split.
    """
    if exploratory_local and (split != "train" or mock):
        raise ValueError("local exploratory execution is available only for live training")
    tasks = list_tasks_for_split(split, suite=train_suite)  # enforces the held-out gate
    if task_ids:
        wanted = list(dict.fromkeys(task_ids))
        known = {t.task_id for t in tasks}
        unknown = [i for i in wanted if i not in known]
        if unknown:
            raise UnknownTaskError(f"not in split {split!r}: {unknown}")
        tasks = [t for t in tasks if t.task_id in set(wanted)]  # manifest order
    bundle = load_bundle(candidate_path)
    candidate_hash = hash_directory(candidate_path)
    run_id = make_run_id(bundle.candidate_id, split)
    out_dir = Path(out) if out else REPO_ROOT / "bench" / "runs" / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    started = _utc_now()
    run_one = partial(run_task, bundle=bundle, run_id=run_id, out_dir=out_dir, timeout=timeout,
                      max_steps=max_steps, model=model, provider=provider, mock=mock, temperature=temperature,
                      execution_mode="exploratory_local" if exploratory_local else "isolated_docker")
    run_repeat = partial(_run_repeat, tasks=tasks, total=repeat, seed=seed, run_one=run_one)
    indices = range(1, repeat + 1)
    if workers > 1 and repeat > 1:
        # Live trials bind process-wide cwd and home, so repeats need separate processes.
        # The agent can leave service threads running after sending a repeat's results.
        # Pool's context manager terminates the finished workers before returning.
        with get_context("spawn").Pool(processes=min(repeat, workers)) as pool:
            per_repeat = pool.map(run_repeat, indices)
    else:
        per_repeat = [run_repeat(index) for index in indices]
    error_or_timeout = sum(1 for rs in per_repeat for r in rs if r["outcome"] in ("error", "timeout"))
    summary = {
        "run_id": run_id, "candidate_id": bundle.candidate_id, "parent_id": bundle.parent_id,
        "policy_sha256": bundle.policy_sha256, "candidate_hash": candidate_hash,
        "split": split, "repeat": repeat, "seed": seed,
        "timeout_seconds": timeout, "max_steps": max_steps, "model": model, "provider": provider,
        "temperature_requested": temperature,
        "mock": mock, "started_at": started, "finished_at": _utc_now(),
        "python": sys.version.split()[0], "platform": platform.platform(),
        "execution_backend": "mock" if mock else ("local" if exploratory_local else "docker"),
        "execution_image": None if mock or exploratory_local else DEFAULT_SANDBOX_IMAGE,
        "execution_mode": "mock" if mock else ("exploratory_local" if exploratory_local else "isolated_docker"),
        "isolation_enforced": not mock and not exploratory_local,
        "promotion_eligible": split == "heldout" and not mock and not exploratory_local,
        "pinned_commit": load_baseline_config().get("pinned_commit"),
        "task_ids": [t.task_id for t in tasks],
        "task_suite_sha256": task_suite_hash(tasks),
        "train_suite": train_suite if split == "train" else None,
        "workers": min(repeat, workers),
        "partial": bool(task_ids),
        "error_or_timeout": error_or_timeout,
        "aggregate": aggregate(per_repeat),
    }
    with open(out_dir / "summary.json", "w", encoding="utf-8", newline="\n") as f:
        json.dump(summary, f, indent=2)
        f.write("\n")
    summary["out_dir"] = str(out_dir)
    return summary
