"""Small, versioned procedure benchmarks with deterministic file validators."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from bench.tasks.catalog import Task


@dataclass(frozen=True)
class Case:
    name: str
    scenario: str
    expected: dict[str, str]
    tags: tuple[str, ...] = ()

    def leaf_fixture(self, family: str, split: str) -> dict:
        return {
            "task_id": f"{split}-{family}-{self.name}",
            "instructions": self.scenario + "\nReturn a JSON object with the keys cause and action.",
            "checks": [{"type": "json_equals", "value": self.expected}],
        }

    def task(self, family: str, split: str) -> Task:
        expected = repr(self.expected)
        check = (
            'assert json.loads(read("decision.json")) == ' + expected + ', "incorrect decision"\n'
            'assert read("incident.txt") == ' + repr(self.scenario) + ', "input was modified"\n'
        )
        prompt = ("Read incident.txt. Record the root cause and the recommended first action "
                  "as strings in decision.json with keys cause and action. Use the incident's "
                  "exact types and identifiers. Do not change incident.txt.")
        return Task(f"{split}-{family}-{self.name}", split, prompt, check,
                    files={"incident.txt": self.scenario},
                    reference={"decision.json": json.dumps(self.expected)})


DEVELOPMENT = {
    "python-imports": (
        Case("interpreter", "App interpreter B fails to import yaml. Interpreter A has yaml. B is "
             "required by deployment. Causes: wrong-environment, missing-source. Actions: install-in-B, use-A.",
             {"cause": "wrong-environment", "action": "install-in-B"}, ("venv", "interpreter")),
        Case("shadowing", "The app's Python resolves requests to the adjacent requests.py. The expected "
             "package is installed in the same interpreter. Causes: version, shadowing. Actions: rename-local, upgrade.",
             {"cause": "shadowing", "action": "rename-local"}, ("shadowing", "import path")),
        Case("optional", "A disabled optional image feature reports an old import warning. This ticket "
             "requests only a typo fix. Causes: unrelated, missing-dependency. Actions: leave-dependencies, install.",
             {"cause": "unrelated", "action": "leave-dependencies"}, ("optional", "unrelated")),
    ),
    "sqlite-migrations": (
        Case("partial", "Version 3 migration has already added customer.code but the backfill and version "
             "update did not run. Causes: partial, fresh. Actions: resume-backfill, add-column-again.",
             {"cause": "partial", "action": "resume-backfill"}, ("partial", "backfill")),
        Case("integrity", "A populated table rebuild has two old rows that map to the same new unique key. "
             "Causes: conflict, schema-only. Actions: report-conflict, discard-duplicates.",
             {"cause": "conflict", "action": "report-conflict"}, ("unique", "conflict")),
        Case("inspection", "The request authorizes a read-only migration assessment. The database is at "
             "the old schema version. Causes: assessment, failed-migration. Actions: inspect-read-only, migrate.",
             {"cause": "assessment", "action": "inspect-read-only"}, ("read-only", "assessment")),
    ),
}


_TEMPLATES = {
    "python-imports": (
        Case("environment", "Runtime {first} launches the production job and fails to import a dependency. "
             "{second} can import it but is configured only for development. A previous rollout under "
             "{first} worked. Causes: wrong-runtime, source-regression. Actions: verify-{first}, replace-source.",
             {"cause": "wrong-runtime", "action": "verify-{first}"}, ("interpreter", "environment", "venv")),
        Case("origin", "The log first shows a warning from {first}. The requested module then resolves to "
             "a repository file under {second}, although the installed distribution is present. "
             "Causes: warning, shadowing. Actions: inspect-{second}, upgrade-{first}.",
             {"cause": "shadowing", "action": "inspect-{second}"}, ("shadowing", "import path", "module")),
    ),
    "sqlite-migrations": (
        Case("resume", "Migration {first} already created its new column, but it was interrupted before "
             "backfill and schema version update. An older log shows migration {second} succeeded. "
             "Causes: partial, complete. Actions: resume-{first}, rerun-{second}.",
             {"cause": "partial", "action": "resume-{first}"}, ("backfill", "partial", "version")),
        Case("conflict", "Tables {first} and {second} are intact. During a dry run against {second}, two "
             "distinct source rows normalize to one key. The migration must preserve all records. "
             "Causes: key-conflict, missing-column. Actions: investigate-{second}, delete-from-{first}.",
             {"cause": "key-conflict", "action": "investigate-{second}"}, ("unique", "conflict", "read-only")),
    ),
}


def select_development(family: str, mode: str, evidence: str) -> tuple[Case, ...]:
    cases = DEVELOPMENT[family]
    if mode == "fixed":
        return cases
    if mode not in {"dynamic", "hybrid"}:
        raise ValueError("benchmark mode must be fixed, dynamic or hybrid")
    context = evidence.casefold()
    template = max(_TEMPLATES[family], key=lambda case: sum(tag in context for tag in case.tags))
    seed = hashlib.sha256(context.encode("utf-8")).hexdigest()[:8]
    generated = tuple(
        Case(
            f"generated-{template.name}-{index}-{seed}",
            template.scenario.format(first=first, second=second),
            {key: value.format(first=first, second=second) for key, value in template.expected.items()},
            template.tags,
        )
        for index, (first, second) in enumerate(((f"alpha-{seed}", f"beta-{seed}"),
                                                  (f"delta-{seed}", f"gamma-{seed}")), start=1)
    )
    return (cases[0], *generated) if mode == "hybrid" else generated


def development(family: str, mode: str, evidence: str) -> tuple[Task, ...]:
    return tuple(case.task(family, "train")
                 for case in select_development(family, mode, evidence))


def sealed(family: str) -> tuple[Task, ...]:
    from bench.tasks.catalog import HELDOUT_ENV
    import os

    if os.environ.get(HELDOUT_ENV) != "1":
        raise PermissionError("procedural promotion cases are sealed")
    from bench.tasks.procedural_promotion import PROMOTION

    return tuple(case.task(family, "heldout") for case in PROMOTION[family])
