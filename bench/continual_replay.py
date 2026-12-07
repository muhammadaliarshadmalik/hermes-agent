"""Replay one recorded Prime proposal across isolated benchmark strategies."""
from __future__ import annotations

import importlib
import json
from types import SimpleNamespace


def load_recorded_proposal(source):
    """Read the proposal before variation, together with its labeled evidence."""
    learning = source / "learning"
    store = json.loads((learning / "prime.json").read_text(encoding="utf-8"))
    manifests = list((learning / "avo").glob("*/*/run.json"))
    if len(manifests) == 1:
        seed = json.loads(manifests[0].read_text(encoding="utf-8"))
    elif not manifests and len(store["proposals"]) == 1:
        seed = next(iter(store["proposals"].values()))
    else:
        raise ValueError("frozen input must contain exactly one recorded Prime proposal")
    scope = seed["scope"]
    experiences = {
        key: experience for key, experience in store["experiences"].items()
        if experience.get("scope") == scope and experience.get("objective_outcome") is not None
    }
    if not seed["evidence_refs"] or not set(seed["evidence_refs"]) <= experiences.keys():
        raise ValueError("frozen proposal must reference labeled source experiences")
    return seed, tuple(experiences.values())


def _leaf_evaluator(provider, parent, settings):
    from agent.subagent_lifecycle import SubagentLifecycleService

    package = type(provider).__module__.rpartition(".")[0]
    prime = importlib.import_module(f"{package}.prime_integration")
    ctx = SimpleNamespace(subagent_lifecycle=SubagentLifecycleService(lambda: parent))
    evaluator = prime.PrimeEvaluator(
        ctx, provider=settings["validation_provider"], model=settings["validation_model"],
        max_steps=settings["validation_max_steps"], timeout=settings["validation_timeout"],
    )
    return package, prime, evaluator


def review_recorded_proposal(source, home, provider, parent, config):
    """Run production evaluation and publication against one immutable seed."""
    seed, evidence = load_recorded_proposal(source)
    settings = config["learning"]["prime"]
    if seed["scope"] != settings["scope"]:
        raise ValueError("the frozen proposal scope must match the experiment scope")
    package, prime, evaluator = _leaf_evaluator(provider, parent, settings)
    learner = prime.PrimeLearner(home / "learning" / "prime.json")
    for experience in evidence:
        learner.observe(experience)
    refine = None
    avo = config["learning"]["avo"]
    if avo["enabled"]:
        refinement = importlib.import_module(f"{package}.prime_refinement")
        refine = refinement.refinement_callback(learner.path.parent, seed["scope"], avo, evaluator, manual=True)
    return learner.learn(
        seed["scope"], lambda _evidence, _active: seed, settings["validation_tasks"], evaluator,
        eligible_ids=[item["experience_id"] for item in evidence], refine=refine,
    )


def guidance_audit(source, provider, parent, config, repeats):
    """Measure fixed development cases using explicit probe controls."""
    from bench.tasks.procedural import DEVELOPMENT

    seed, _ = load_recorded_proposal(source)
    _, _, evaluator = _leaf_evaluator(provider, parent, config["learning"]["prime"])
    scope = seed["scope"]
    guidance = {
        "empty": "",
        "prime": seed["body"],
        "manual_weakened": "For any import problem, prioritize reinstalling the package.",
        "manual_strengthened": seed["body"] + (
            " Treat unrelated tasks and old warnings as out of scope. "
            "If the task supplies choices, select exactly one cause and one first action."
        ),
    }
    for repeat in range(1, repeats + 1):
        for case in DEVELOPMENT[scope]:
            for arm, body in guidance.items():
                fixture = {**case.leaf_fixture(scope, "train"), "repeat": repeat}
                passed = evaluator(body, fixture)
                yield {"arm": arm, "passed": passed, **evaluator.evidence.pop()}
