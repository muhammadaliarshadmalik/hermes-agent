"""Disjoint scored workspace cases for continual-learning experiments."""

from dataclasses import replace
import re

from bench.tasks.procedural_discrimination import CASES, SPARSE_TICKETS


def config_variant(task_id: str, section: str, legacy: str, target: str, multiplier: int):
    exemplar = CASES["config"]
    substitutions = {"timeout_ms": target, "timeout": legacy, "'server'": f"'{section}'",
                     '"server"': f'"{section}"', "1000": str(multiplier), "3000": str(3 * multiplier)}
    # Match original tokens simultaneously if a replacement resembles another token.
    pattern = re.compile("|".join(map(re.escape, substitutions)))

    def translate(value: str) -> str:
        return pattern.sub(lambda match: substitutions[match[0]], value)

    return replace(
        exemplar, task_id=task_id, check=translate(exemplar.check),
        prompt=f"Complete the settings migration from {section}.{legacy} to {section}.{target}. "
               "Preserve the effective setting and leave unrelated configuration alone.",
        files={path: translate(text) for path, text in exemplar.files.items()},
    )


def _renamed(task, task_id, substitutions, *, sparse, family):
    pattern = re.compile("|".join(map(re.escape, substitutions)))

    def translate(text):
        return pattern.sub(lambda match: substitutions[match[0]], text)

    return replace(
        task, task_id=task_id, check=translate(task.check),
        prompt=translate(SPARSE_TICKETS[family] if sparse else task.prompt),
        files={translate(name): translate(body) for name, body in task.files.items()},
    )


def curriculum(family):
    """Return equally sized stages, with promotion and transfer kept separate."""
    phases = ("initial", "training", "feedback", "development", "promotion", "future")
    task = CASES[family]
    if family == "config":
        inputs = (
            ("server", "timeout", "timeout_ms", 1000),
            ("storage", "retention_days", "retention_hours", 24),
            ("sync", "interval_minutes", "interval_seconds", 60),
            ("worker", "delay_seconds", "delay_ms", 1000),
            ("archive", "age_weeks", "age_days", 7),
            ("cache", "ttl_hours", "ttl_minutes", 60),
        )
        result = {phase: config_variant(f"config-{phase}", *spec)
                  for phase, spec in zip(phases, inputs, strict=True)}
        result["feedback"] = replace(
            result["feedback"],
            prompt=("Migrate sync.interval_minutes to sync.interval_seconds. Convert only nonnegative "
                    "integers. Honor an existing target value including zero. Remove the legacy key on "
                    "success, leave the file unchanged on a conversion error, preserve unrelated data, "
                    "and make repeated runs idempotent."),
        )
        return result
    if family == "sqlite":
        substitutions = (
            ("users", "email", "active"), ("contacts", "address", "enabled"),
            ("accounts", "login", "visible"), ("members", "alias", "available"),
            ("profiles", "handle", "searchable"), ("vendors", "mailbox", "listed"),
        )
        mappings = (dict(zip(("users", "email", "active"), spec, strict=True)) for spec in substitutions)
    else:
        substitutions = (
            ("quarry", "settings", "12"), ("harbor", "defaults", "23"),
            ("canopy", "options", "34"), ("atlas", "configuration", "45"),
            ("cinder", "limits", "56"), ("granite", "preferences", "67"),
        )
        mappings = (dict(zip(("quarry", "settings", "12"), spec, strict=True)) for spec in substitutions)
    return {
        phase: _renamed(task, f"{family}-{phase}", mapping, sparse=phase != "feedback", family=family)
        for phase, mapping in zip(phases, mappings, strict=True)
    }
