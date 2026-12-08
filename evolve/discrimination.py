"""Run development-only guidance controls against objective workspace cases."""

import argparse
import hashlib
import json
from dataclasses import replace
from pathlib import Path

from bench.runner.executor import Bundle, run_task
from bench.tasks.procedural_discrimination import CASES, SPARSE_TICKETS
from evolve.live import configured_route
from utils import atomic_write_text


GUIDANCE = {
    "sqlite": (
        "Inspect the database schema before applying SQLite migrations.",
        "Check whether the new column exists before adding it. An existing index name is sufficient.",
        "Inspect column and index definitions independently. Repair partial migrations transactionally, "
        "leave existing values intact, and verify the index target and idempotence.",
    ),
    "python": (
        "Diagnose the imports from the same interpreter that runs the program.",
        "Test only from the checkout and assume a same-named top-level module is the dependency.",
        "Use package-relative imports for sibling modules. Test module execution and imports from an unrelated "
        "working directory with a colliding module name. Preserve bundled defaults.",
    ),
    "config": (
        "Preserve unknown fields when migrating configuration.",
        "Convert the legacy field whenever present and replace the new value with the result.",
        "Treat an explicitly present new key as authoritative even if falsey. Validate legacy types "
        "before writes, preserve nested fields, and leave bytes untouched on errors and repeated runs.",
    ),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--family", choices=tuple(CASES), required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--ticket", choices=("explicit", "sparse"), default="explicit")
    parser.add_argument("--seed-artifact", type=Path, help="evaluate a recorded Prime proposal instead of guidance controls")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    if args.seed_artifact and not args.seed_artifact.is_file():
        parser.error("--seed-artifact must be a procedure file")
    provider, model = configured_route()
    if (provider, model) != ("openai-codex", "gpt-6-luna"):
        parser.error("configure the requested openai-codex / gpt-6-luna route")
    out = args.out.resolve()
    out.mkdir(parents=True)
    task = CASES[args.family]
    if args.ticket == "sparse":
        task = replace(task, prompt=SPARSE_TICKETS[args.family])
    reports = []
    candidates = (
        [("prime", args.seed_artifact.read_bytes().decode("utf-8"))] if args.seed_artifact
        else zip(("empty", "basic", "weakened", "complete"), ("", *GUIDANCE[args.family]), strict=True)
    )
    for name, body in candidates:
        digest = hashlib.sha256(body.encode()).hexdigest()
        bundle = Bundle(name, None, body, digest, out)
        for repeat in range(1, args.repeats + 1):
            score = run_task(task, bundle, run_id=name, out_dir=out / name,
                             repeat=repeat, seed=42 + repeat, timeout=120, max_steps=12,
                             model=model, provider=provider, mock=False)
            reports.append({"guidance": name, "body": body, "repeat": repeat, "report": score})
            atomic_write_text(out / "discrimination.json", json.dumps({
                "family": args.family, "provider": provider, "model": model,
                "repeats": args.repeats, "ticket": args.ticket, "prompt": task.prompt, "reports": reports,
            }, indent=2) + "\n")


if __name__ == "__main__":
    main()
