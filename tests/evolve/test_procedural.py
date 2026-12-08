"""Behavior of externally seeded procedural evolution and its promotion gate."""
import json

import pytest

from evolve.fakes import ScriptedModelClient
from evolve.ledger import TokenLedger
from evolve.lineage.store import LineageStore
from evolve.procedural import ProceduralFixture, ProceduralSuite, refine_procedure
from evolve.proposal import ProposalRules
from evolve.variation import VariationAgent
from evolve.versioning import unseal_snapshot


@pytest.mark.parametrize("variation_improves,promotion_passes", [(True, True), (False, True), (True, False)])
def test_procedural_finalist(tmp_path, variation_improves, promotion_passes):
    original = "Check the interpreter.\n"
    refined = original + "Verify the environment.\n"
    active = "Check the package.\n"
    seen = []

    def promotion(body):
        seen.append(body)
        return promotion_passes and body != active

    suite = ProceduralSuite(
        "v1",
        (ProceduralFixture("development", lambda body: not variation_improves or body == refined),),
        (ProceduralFixture("sealed-promotion-id", promotion),),
    )
    client = ScriptedModelClient([json.dumps({"policy": refined, "description": "Add verification"})])
    agent = VariationAgent(client, ProposalRules(), TokenLedger())
    out = tmp_path / "run"
    try:
        result = refine_procedure(original=original, active=active, artifact_id="python-import",
                                  suite=suite, agent=agent, out=out, repeats=1, generations=1)
        winner = refined if variation_improves else original
        assert seen == [active, winner]
        assert all("sealed-promotion-id" not in prompt for prompt in client.calls[0])
        assert (out / "artifacts/candidate-000/procedure.md").read_bytes() == original.encode()
        store = LineageStore(out / "state/lineage.jsonl")
        assert len(store) == 2
        if promotion_passes:
            assert result.body == winner
            assert result.candidate_id == ("candidate-001" if variation_improves else "candidate-000")
        else:
            assert result is None
        report = json.loads((out / "promotion.json").read_text(encoding="utf-8"))
        assert report["approved"] is promotion_passes
        assert report["artifact_id"] == "python-import"
    finally:
        for candidate in (out / "artifacts").iterdir():
            unseal_snapshot(candidate)


def test_failed_promotion_trial_cannot_issue_an_approval(tmp_path):
    def unavailable(_body):
        raise RuntimeError("validation worker unavailable")

    suite = ProceduralSuite(
        "v1",
        (ProceduralFixture("development", lambda body: bool(body)),),
        (ProceduralFixture("promotion", unavailable),),
    )
    agent = VariationAgent(ScriptedModelClient([]), ProposalRules(), TokenLedger())
    out = tmp_path / "run"
    try:
        with pytest.raises(RuntimeError, match="validation worker unavailable"):
            refine_procedure(original="Check the interpreter.", active="", artifact_id="python-import",
                             suite=suite, agent=agent, out=out, repeats=1, generations=0)
        assert not (out / "promotion.json").exists()
    finally:
        unseal_snapshot(out / "artifacts/candidate-000")


def test_resume_keeps_lineage_and_reuses_saved_parent_evaluation(tmp_path):
    original = "Check the interpreter.\n"
    rejected = original + "Reinstall everything.\n"
    refined = original + "Verify the environment.\n"
    trials = []

    def development(body):
        trials.append(body)
        return body == refined

    suite = ProceduralSuite(
        "v1", (ProceduralFixture("development", development),),
        (ProceduralFixture("promotion", lambda body: body == refined),),
    )
    out = tmp_path / "run"
    args = dict(original=original, active="", artifact_id="python-import",
                suite=suite, out=out, repeats=1)
    try:
        first = ScriptedModelClient([json.dumps({"policy": rejected, "description": "Reinstall"})])
        assert refine_procedure(**args, agent=VariationAgent(first, ProposalRules(), TokenLedger()),
                                generations=1) is None
        previous_report = (out / "promotion.json").read_bytes()
        second = ScriptedModelClient([
            json.dumps({"policy": rejected, "description": "Repeat"}),
            json.dumps({"policy": refined, "description": "Verify"}),
        ])
        agent = VariationAgent(second, ProposalRules(), TokenLedger())
        with pytest.raises(ValueError, match="active guidance"):
            refine_procedure(**{**args, "active": "Changed"}, agent=agent, resume=True)
        finalist = refine_procedure(**args, agent=agent, generations=2, resume=True)
        assert finalist.candidate_id == "candidate-003"
        assert finalist.body == refined
        assert finalist.promotion_report.is_file()
        assert (out / "promotion.json").read_bytes() == previous_report
        assert trials == [original, rejected, refined]
        store = LineageStore(out / "state/lineage.jsonl")
        assert store.get("candidate-002")["decision_reason"] == "rejected_duplicate"
        assert "candidate-001: previous attempt" in second.calls[0][1]
    finally:
        for candidate in (out / "artifacts").iterdir():
            unseal_snapshot(candidate)
