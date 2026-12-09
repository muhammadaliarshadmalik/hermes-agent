"""Prime's proposal handoff through fixed and generated procedural suites."""
import json

import pytest

from evolve.fakes import ScriptedModelClient
from evolve.ledger import TokenLedger
from evolve.prime import publication_tasks, wrap_prime_generator
from evolve.procedural import FixtureVerdict
from evolve.proposal import ProposalRules
from evolve.variation import VariationAgent
from evolve.versioning import unseal_snapshot


@pytest.mark.parametrize(("strategy", "mode"), [
    ("fixed", "active"), ("dynamic", "active"), ("hybrid", "shadow"),
])
def test_prime_handoff_preserves_source_evidence(tmp_path, strategy, mode):
    original = {"body": "Inspect the SQLite schema.\n", "evidence_refs": ["experience-1"]}
    refined = original["body"] + "Verify existing rows after migration.\n"
    fixed = {"task_id": "fixed"}
    heldout = {"task_id": "promotion"}
    seen = []

    def evaluate(body, fixture):
        seen.append((body, fixture["task_id"]))
        if fixture["task_id"] == "final":
            return int(body == refined)
        return FixtureVerdict(body == refined, "Existing rows changed during migration.")

    client = ScriptedModelClient([json.dumps({"policy": refined, "description": "Verify rows"})])
    agent = VariationAgent(client, ProposalRules(), TokenLedger())
    config = {
        "mode": mode, "benchmark_strategy": strategy, "suite_version": "sqlite-v1",
        "generations": 1, "repeats": 1, "development_tasks": [fixed], "promotion_tasks": [heldout],
        "development_templates": [{
            "task_id": "generated", "match_terms": ["sqlite"],
            "instructions": "Read the expected row count from {input}",
            "cases": [{"id": "one", "input": "rows=[7]", "expected": "1"}],
        }],
    }
    wrap = wrap_prime_generator(lambda _experiences, _active: original, evaluate, [{"task_id": "final"}],
                               config, tmp_path, "sqlite-migration", make_agent=lambda: agent)
    try:
        proposal = wrap([{"experience_id": "experience-1"}], {"body": "Use a transaction."})
        assert proposal["evidence_refs"] == original["evidence_refs"]
        assert proposal["body"] == (original["body"] if mode == "shadow" else refined)
        assert original["body"] == "Inspect the SQLite schema.\n"
        manifest, = tmp_path.glob("*/procedure.json")
        metadata = json.loads(manifest.read_text(encoding="utf-8"))
        expected = {"fixed": ["fixed"], "dynamic": ["generated-one"],
                    "hybrid": ["fixed", "generated-one"]}
        assert metadata["development_ids"] == expected[strategy]
        assert metadata["evidence_refs"] == ["experience-1"]
        if mode == "active":
            assert seen[-3:] == [("Use a transaction.", "final"), (original["body"], "final"), (refined, "final")]
        assert all(task != "promotion" for _, task in seen)
        assert "promotion" not in client.calls[0][1]
        assert "Existing rows changed during migration." in client.calls[0][1]
    finally:
        for candidate in tmp_path.glob("*/artifacts/candidate-*"):
            unseal_snapshot(candidate)


@pytest.mark.parametrize("failure", ["ceiling", "tie", "mandatory", "infrastructure"])
def test_optional_refinement_preserves_original_for_common_validation(tmp_path, failure):
    original = {"body": "Check state.\n", "evidence_refs": ["experience"]}
    improved = "Check state and verify schema.\n"
    common = publication_tasks([{"task_id": "independent"}], {
        "promotion_tasks": [{"task_id": "mandatory"}], "publication_repeats": 1,
    })
    assert common[-1]["mandatory"]
    config = {"mode": "active", "suite_version": "fallback", "repeats": 1, "generations": 1,
              "development_tasks": [{"task_id": "development"}]}
    client = ScriptedModelClient([json.dumps({"policy": improved, "description": "Verify schema"})])

    def evaluate(body, task):
        if task["task_id"] == "development":
            return int(failure == "ceiling" or body == improved)
        if body == improved and task.get("mandatory"):
            if failure == "infrastructure":
                raise RuntimeError("evaluator unavailable")
            return int(failure != "mandatory")
        return int(bool(body))

    wrap = wrap_prime_generator(lambda *_: original, evaluate, common, config, tmp_path, "scope",
                                 make_agent=lambda: VariationAgent(client, ProposalRules(), TokenLedger()))
    try:
        assert wrap([{"experience_id": "experience"}], None) is original
        assert len(client.calls) == (0 if failure == "ceiling" else 1)
    finally:
        for candidate in tmp_path.glob("*/artifacts/candidate-*"):
            unseal_snapshot(candidate)
