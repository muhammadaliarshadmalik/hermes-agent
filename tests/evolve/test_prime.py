"""Prime's proposal handoff through fixed and generated procedural suites."""
import json

import pytest

from evolve.fakes import ScriptedModelClient
from evolve.ledger import TokenLedger
from evolve.prime import wrap_prime_generator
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
        return int(body == refined)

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
        assert seen[-2:] == [("Use a transaction.", "promotion"), (refined, "promotion")]
        assert "promotion" not in client.calls[0][1]
    finally:
        for candidate in tmp_path.glob("*/artifacts/candidate-*"):
            unseal_snapshot(candidate)
