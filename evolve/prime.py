"""Optional Team A Prime adapter for text-only procedural refinement."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from functools import partial
from pathlib import Path
from uuid import uuid4

from evolve.ledger import TokenLedger
from evolve.live import HermesModelClient, configured_route
from evolve.procedural import ProceduralFixture, ProceduralSuite, refine_procedure
from evolve.proposal import ProposalRules
from evolve.variation import VariationAgent


def _verdict(evaluate: Callable, fixture: dict, body: str) -> bool:
    score = evaluate(body, fixture)
    if score not in (0, 1):
        raise ValueError("Prime objective checks must yield a binary score")
    return score == 1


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
    promotion = config["promotion_tasks"]
    if final_ids & {task["task_id"] for task in (*development, *promotion)}:
        raise ValueError("Prime final validation requires distinct task identifiers")
    frozen = json.dumps([development, promotion], sort_keys=True).encode("utf-8")
    version = f"{config['suite_version']}:{strategy}:{hashlib.sha256(frozen).hexdigest()}"
    return ProceduralSuite(version, _fixture_group(development, evaluate), _fixture_group(promotion, evaluate))


def wrap_prime_generator(
    generate: Callable,
    evaluate: Callable,
    validation_tasks: list[dict],
    config: dict,
    state_dir: Path,
    scope: str,
    *,
    make_agent: Callable[[], VariationAgent] | None = None,
) -> Callable:
    """Refine inside Prime's generation step and leave activation to Prime."""
    mode = config.get("mode", "off")
    if mode == "off":
        return generate
    if mode not in ("shadow", "active"):
        raise ValueError("Prime AVO mode must be off, shadow, or active")
    final_ids = {task.get("task_id") for task in validation_tasks}
    if not all(final_ids) or len(final_ids) != len(validation_tasks):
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
        agent = make_agent() if make_agent is not None else VariationAgent(
            HermesModelClient(*configured_route()), ProposalRules(), TokenLedger(), procedural=True,
        )
        run_id = uuid4().hex
        result = refine_procedure(
            original=proposal["body"], active=active["body"] if active else "",
            artifact_id=scope, suite=suite, agent=agent, out=state_dir / run_id,
            repeats=repeats, generations=generations, evidence_refs=tuple(refs),
        )
        if mode == "shadow":
            return proposal
        if result is None:
            return None
        return {**proposal, "body": result.body, "candidate_id": f"{run_id}/{result.candidate_id}"}

    return refine
