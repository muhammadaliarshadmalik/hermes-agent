"""Optional Team A Prime adapter for text-only procedural refinement."""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable
from functools import partial
from pathlib import Path
from uuid import uuid4

from evolve.candidate import policy_text
from evolve.ledger import TokenLedger
from evolve.lineage.store import LineageStore
from evolve.live import HermesModelClient, configured_route
from evolve.procedural import FixtureVerdict, ProceduralFixture, ProceduralSuite, refine_procedure
from evolve.proposal import ProposalRules
from evolve.variation import VariationAgent
from utils import atomic_write_text

logger = logging.getLogger(__name__)


def _verdict(evaluate: Callable, fixture: dict, body: str) -> FixtureVerdict:
    score = evaluate(body, fixture)
    if isinstance(score, FixtureVerdict):
        return score
    if score not in (0, 1):
        raise ValueError("Prime objective checks must yield a binary score")
    return FixtureVerdict(score == 1, fixture.get("development_diagnostic"))


def _fixture_group(rows: list[dict], evaluate: Callable) -> tuple[ProceduralFixture, ...]:
    return tuple(ProceduralFixture(row["task_id"], partial(_verdict, evaluate, row)) for row in rows)


def _generated_tasks(templates: list[dict], body: str) -> list[dict]:
    """Materialize matching trusted templates without consulting the variation model."""
    text = body.casefold()
    generated = []
    for template in templates:
        terms = template["match_terms"]
        if not terms or any(not isinstance(term, str) or not term.strip() for term in terms):
            raise ValueError("dynamic templates need nonempty applicability terms")
        if not any(term.casefold() in text for term in terms):
            continue
        pattern = template["instructions"]
        if pattern.count("{input}") != 1 or not template["cases"]:
            raise ValueError("dynamic templates need one input slot and curated cases")
        for case in template["cases"]:
            if not case["input"].strip() or not case["expected"].strip():
                raise ValueError("dynamic cases need an input and an exact expected answer")
            generated.append({
                "task_id": f"{template['task_id']}-{case['id']}",
                "instructions": pattern.replace("{input}", case["input"]),
                "checks": [{"type": "equals", "value": case["expected"]}],
            })
    return generated


def _suite(config: dict, body: str, evaluate: Callable, final_ids: set[str]) -> ProceduralSuite | None:
    strategy = config.get("benchmark_strategy", "fixed")
    if strategy not in {"fixed", "dynamic", "hybrid"}:
        raise ValueError("Prime AVO benchmark_strategy must be fixed, dynamic, or hybrid")
    development = list(config["development_tasks"]) if strategy in {"fixed", "hybrid"} else []
    if strategy in {"dynamic", "hybrid"}:
        development.extend(_generated_tasks(config["development_templates"], body))
    if not development and strategy == "dynamic":
        return None
    promotion = config.get("promotion_tasks", [])
    if final_ids & {task["task_id"] for task in development}:
        raise ValueError("Prime final validation requires distinct task identifiers")
    frozen = json.dumps([development, promotion], sort_keys=True).encode("utf-8")
    version = f"{config['suite_version']}:{strategy}:{hashlib.sha256(frozen).hexdigest()}"
    sealed = [{key: value for key, value in row.items() if key != "development_diagnostic"} for row in promotion]
    return ProceduralSuite(version, _fixture_group(development, evaluate),
                           _fixture_group(sealed, evaluate), development_only=True)


def publication_tasks(validation: list[dict], config: dict) -> list[dict]:
    """Use the same mandatory fixtures whether or not refinement is enabled."""
    promotion = config.get("promotion_tasks", [])
    ids = [task.get("task_id") for task in (*validation, *promotion)]
    if not all(ids) or len(ids) != len(set(ids)):
        raise ValueError("Prime publication tasks require distinct task identifiers")
    repeats = config.get("publication_repeats", config.get("repeats", 3))
    if type(repeats) is not int or repeats < 1:
        raise ValueError("Prime publication repeats must be a positive integer")
    combined = list(validation)
    for task in promotion:
        combined.extend({**task, "mandatory": True, "publication_repeat": repeat}
                        for repeat in range(1, repeats + 1))
    return combined


def _strictly_better(before: list[float], after: list[float]) -> bool:
    return all(new >= old for old, new in zip(before, after, strict=True)) and sum(after) > sum(before)


def wrap_prime_generator(
    generate: Callable,
    evaluate: Callable,
    validation_tasks: list[dict],
    config: dict,
    state_dir: Path,
    scope: str,
    *,
    make_agent: Callable[[], VariationAgent] | None = None,
    publication_evaluate: Callable | None = None,
) -> Callable:
    """Refine inside Prime's generation step and leave activation to Prime."""
    mode = config.get("mode", "off")
    if mode == "off":
        return generate
    if mode not in ("shadow", "active"):
        raise ValueError("Prime AVO mode must be off, shadow, or active")
    final_ids = {task.get("task_id") for task in validation_tasks}
    fixture_keys = {(task.get("task_id"), task.get("publication_repeat")) for task in validation_tasks}
    if not all(final_ids) or len(fixture_keys) != len(validation_tasks):
        raise ValueError("Prime final validation requires distinct task identifiers")
    min_evidence = config.get("minimum_evidence", 1)
    repeats = config.get("repeats", 3)
    generations = config.get("generations", 2)
    if type(min_evidence) is not int or min_evidence < 1:
        raise ValueError("Prime AVO minimum_evidence must be a positive integer")

    def refine(experiences: list[dict], active: dict | None) -> dict | None:
        proposal = generate(experiences, active)
        if proposal is None:
            return None
        eligible = {experience["experience_id"] for experience in experiences}
        refs = proposal.get("evidence_refs") or sorted(eligible)
        if not isinstance(refs, (list, tuple)) or not set(refs) <= eligible:
            raise ValueError("Prime proposal must cite eligible experience")
        if len(set(refs)) < min_evidence:
            return proposal
        suite = _suite(config, proposal["body"], evaluate, final_ids)
        if suite is None:
            return proposal
        run_id = uuid4().hex
        baseline = active["body"] if active else ""
        out = state_dir / run_id
        if mode == "active" and publication_evaluate is not None:
            for body in (baseline, proposal["body"]):
                for task in validation_tasks:
                    publication_evaluate(body, task)
        try:
            agent = make_agent() if make_agent is not None else VariationAgent(
                HermesModelClient(*configured_route()), ProposalRules(), TokenLedger(), procedural=True,
            )
            refine_procedure(
                original=proposal["body"], active=baseline, artifact_id=scope, suite=suite,
                agent=agent, out=out, repeats=repeats, generations=generations,
                evidence_refs=tuple(refs), promote=False, stop_at_ceiling=True,
                repair_steps=config.get("repair_steps", 0),
            )
        except Exception:
            logger.warning("Optional AVO development failed; sending original to Prime validation", exc_info=True)
            return proposal
        if mode == "shadow":
            return proposal
        winner = LineageStore(out / "state/lineage.jsonl").current_parent()["candidate_id"]
        if winner == "candidate-000":
            return proposal
        body = policy_text(out / "artifacts" / winner)
        judge = publication_evaluate if publication_evaluate is not None else evaluate
        # Draw original and active evidence first. A failure evaluating the
        # challenger cannot qualify it, but Prime can still judge the original.
        old_scores = [judge(baseline, task) for task in validation_tasks]
        original_scores = [judge(proposal["body"], task) for task in validation_tasks]
        try:
            challenger_scores = [judge(body, task) for task in validation_tasks]
        except Exception:
            logger.warning("Optional AVO challenger validation failed", exc_info=True)
            return proposal
        selected = (
            all(score == 1 for task, score in zip(validation_tasks, challenger_scores, strict=True)
                if task.get("mandatory"))
            and _strictly_better(old_scores, challenger_scores)
            and _strictly_better(original_scores, challenger_scores)
        )
        atomic_write_text(out / "publication-selection.json", json.dumps({
            "active": old_scores, "original": original_scores, "challenger": challenger_scores,
            "selected": winner if selected else "candidate-000",
        }, indent=2) + "\n")
        if not selected:
            return proposal
        return {**proposal, "body": body, "candidate_id": f"{run_id}/{winner}"}

    return refine
