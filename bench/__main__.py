"""CLI: python -m bench run --candidate <dir> --split train|heldout [options]"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from bench.tasks.catalog import HELDOUT_ENV, TRAIN_SUITES


def main(argv=None) -> int:
    from bench.runner.executor import BundleError, UnknownTaskError, load_baseline_config, run_split

    cfg = load_baseline_config()
    ap = argparse.ArgumentParser(prog="python -m bench")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a candidate bundle on a task split")
    r.add_argument("--candidate", required=True, help="path to candidate bundle directory")
    r.add_argument("--split", required=True, choices=["train", "heldout"])
    r.add_argument("--train-suite", choices=TRAIN_SUITES, default="classic")
    r.add_argument("--repeat", type=int, default=cfg["default_repeat"])
    r.add_argument("--workers", type=int, default=1, help="run repeat arms in separate processes")
    r.add_argument("--seed", type=int, default=cfg["default_seed"])
    r.add_argument("--out", default=None, help="output directory (default bench/runs/<run_id>)")
    r.add_argument("--timeout", type=float, default=cfg["default_timeout_seconds"])
    r.add_argument("--max-steps", type=int, default=cfg["default_max_steps"])
    r.add_argument("--model", default=None)
    r.add_argument("--provider", default=None)
    r.add_argument("--temperature", type=float, default=None,
                   help="requested via AIAgent request_overrides (default: provider default); range 0-2")
    r.add_argument("--task-id", action="append", default=None, metavar="ID",
                   help="run only this task (repeatable); must belong to --split")
    r.add_argument("--mock", action="store_true", help="offline deterministic run, no model")
    r.add_argument("--confirm-non-isolated", action="store_true",
                   help="run live training cases with the exploratory local backend")
    e = sub.add_parser("explore", help="run an explicitly non-isolated local policy comparison")
    e.add_argument("--mode", required=True, choices=["exploratory_local"])
    e.add_argument("--confirm-non-isolated", action="store_true",
                   help="required opt-in: local agents can access host files and network")
    e.add_argument("--incumbent", required=True, help="incumbent candidate bundle")
    e.add_argument("--optimized", required=True, help="optimized candidate bundle")
    e.add_argument("--out-root", required=True, type=Path,
                   help="new output directory (must not already exist)")
    e.add_argument("--repeat", type=int, default=3)
    e.add_argument("--seed", type=int, default=42)
    e.add_argument("--timeout", type=float, default=180)
    e.add_argument("--max-steps", type=int, default=10)
    e.add_argument("--model", required=True)
    e.add_argument("--provider", required=True)
    e.add_argument("--temperature", type=float, default=None)
    e.add_argument("--smoke-policy", choices=["incumbent", "optimized"],
                   help="run only one synthetic smoke trial before the full comparison")
    a = ap.parse_args(argv)
    if a.cmd == "explore":
        if not a.confirm_non_isolated:
            e.error("exploratory local mode requires explicit --confirm-non-isolated opt-in")
        if a.repeat < 1 or a.timeout <= 0 or a.max_steps < 1:
            e.error("repeat, timeout and max-steps must be positive")
        if a.temperature is not None and not (0.0 <= a.temperature <= 2.0):
            e.error("temperature must be between 0 and 2")
        from bench.runner.exploratory import run_comparison

        try:
            result = run_comparison(
                incumbent_path=Path(a.incumbent),
                optimized_path=Path(a.optimized),
                out_root=a.out_root, repeat=a.repeat, seed=a.seed, timeout=a.timeout,
                max_steps=a.max_steps, model=a.model, provider=a.provider,
                temperature=a.temperature, smoke_policy=a.smoke_policy,
            )
        except (OSError, ValueError, BundleError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        print(json.dumps(result, indent=2))
        return 1 if result.get("smoke", {}).get("outcome") in ("error", "timeout") else 0
    if a.split != "train" and a.train_suite != "classic":
        r.error("--train-suite applies only to the train split")
    if a.confirm_non_isolated and (a.split != "train" or a.mock):
        r.error("non-isolated execution requires live development cases")

    if a.repeat < 1:
        print("error: --repeat must be >= 1", file=sys.stderr)
        return 2
    if a.workers < 1:
        r.error("--workers must be >= 1")
    if a.temperature is not None and not (0.0 <= a.temperature <= 2.0):
        print("error: --temperature must be between 0 and 2", file=sys.stderr)
        return 2
    if a.split == "heldout" and os.environ.get(HELDOUT_ENV) != "1":
        print(f"error: held-out split is sealed; set {HELDOUT_ENV}=1 (final evaluation only)", file=sys.stderr)
        return 2
    if not a.mock and not a.model:
        print("error: --model is required for live runs (no silent default); use --mock for offline", file=sys.stderr)
        return 2
    try:
        s = run_split(a.candidate, a.split, repeat=a.repeat, seed=a.seed, out=a.out, timeout=a.timeout,
                      max_steps=a.max_steps, model=a.model, provider=a.provider, mock=a.mock,
                      task_ids=a.task_id, temperature=a.temperature, train_suite=a.train_suite, workers=a.workers,
                      exploratory_local=a.confirm_non_isolated)
    except PermissionError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except UnknownTaskError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except BundleError as e:
        print(f"error: invalid candidate bundle: {e}", file=sys.stderr)
        return 2
    suite = s["aggregate"]["suite"]["pass_rate"]
    print(f"run_id={s['run_id']} candidate={s['candidate_id']} split={s['split']} repeat={s['repeat']} mock={s['mock']}")
    print(f"pass_rate mean={suite['mean']:.3f} std={suite['std']:.3f}")
    flaky = [t for t, v in s["aggregate"]["per_task"].items() if v["flaky"]]
    print(f"flaky_tasks={flaky}")
    print(f"error_or_timeout={s['error_or_timeout']}")
    print(f"out={s['out_dir']}")
    return 1 if s["error_or_timeout"] else 0


if __name__ == "__main__":
    sys.exit(main())
