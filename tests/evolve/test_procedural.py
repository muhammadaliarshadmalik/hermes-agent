"""Behavior of externally seeded procedural evolution and its promotion gate."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from evolve.fakes import ScriptedModelClient
from evolve.ledger import TokenLedger
from evolve.lineage.store import LineageStore
from evolve.procedural import FixtureVerdict, ProceduralFixture, ProceduralSuite, refine_procedure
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
        (ProceduralFixture("development", lambda body: FixtureVerdict(
            not variation_improves or body == refined, "environment was never verified")),),
        (ProceduralFixture("sealed-promotion-id", lambda body: FixtureVerdict(
            promotion(body), "sealed promotion diagnosis")),),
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
        assert "sealed promotion diagnosis" not in client.calls[0][1]
        if variation_improves:
            assert "environment was never verified" in client.calls[0][1]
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
                                generations=1, promote=False) is None
        assert not (out / "promotion.json").exists()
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
        with pytest.raises(ValueError, match="cannot resume development"):
            refine_procedure(**args, agent=agent, generations=2, resume=True)
        assert trials == [original, rejected, refined]
        store = LineageStore(out / "state/lineage.jsonl")
        assert store.get("candidate-002")["decision_reason"] == "rejected_duplicate"
        assert "candidate-001: Reinstall" in second.calls[0][1]
    finally:
        for candidate in (out / "artifacts").iterdir():
            unseal_snapshot(candidate)


def test_sealed_promotion_after_resuming_in_a_fresh_process(tmp_path):
    script = """\
import json
import sys
from pathlib import Path
from evolve.fakes import ScriptedModelClient
from evolve.ledger import TokenLedger
from evolve.procedural import ProceduralFixture, ProceduralSuite, refine_procedure
from evolve.proposal import ProposalRules
from evolve.variation import VariationAgent

out, mode = Path(sys.argv[1]), sys.argv[2]
start = mode == 'start'
initial = 'Inspect the current schema.\\n'
first = initial + 'Preserve existing rows.\\n'
final = first + 'Verify the index definition.\\n'
suite = ProceduralSuite('cross-process', (
    ProceduralFixture('dev-rows-01', lambda body: 'Preserve' in body),
    ProceduralFixture('dev-index-02', lambda body: 'Verify' in body),
), (ProceduralFixture('sealed', lambda body: body == final),))
client = ScriptedModelClient([json.dumps({'policy': first if start else final,
                                          'description': 'Check rows' if start else 'Check index'})])
result = refine_procedure(original=initial, active='', artifact_id='sqlite', suite=suite,
                          agent=VariationAgent(client, ProposalRules(), TokenLedger()),
                          out=out, repeats=1, generations=1, resume=not start, promote=not start)
if start:
    assert result is None and not (out / '.promotion-started').exists()
else:
    assert result.candidate_id == 'candidate-002'
    assert 'candidate-001: Check rows' in client.calls[0][1]
"""
    out = tmp_path / "run"
    try:
        for phase in ("start", "resume"):
            process = subprocess.run(
                [sys.executable, "-c", script, str(out), phase],
                cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, timeout=30,
            )
            assert process.returncode == 0, process.stderr
        records = LineageStore(out / "state/lineage.jsonl").records()
        assert [row["score"] for row in records] == [0.0, 0.5, 1.0]
        assert all(row["accepted"] for row in records)
    finally:
        for candidate in (out / "artifacts").glob("candidate-*"):
            unseal_snapshot(candidate)


def test_bounded_repair_probes_only_development_before_outer_evaluation(tmp_path):
    original = "Inspect schema.\n"
    draft = "Inspect schema and write immediately.\n"
    repaired = "Inspect schema and check existing rows before writing.\n"
    calls = []

    def development(body):
        calls.append(("dev", body))
        return FixtureVerdict(body == repaired, "Existing rows changed unexpectedly.")

    def promotion(body):
        calls.append(("sealed-only", body))
        return body == repaired

    suite = ProceduralSuite("repair-v1", (ProceduralFixture("trial-dev", development),),
                            (ProceduralFixture("trial-sealed", promotion),))
    client = ScriptedModelClient([json.dumps({"policy": body, "description": "Refine procedure"})
                                  for body in (draft, repaired)])
    out = tmp_path / "run"
    try:
        finalist = refine_procedure(original=original, active="", artifact_id="procedure",
                                    suite=suite, agent=VariationAgent(client, ProposalRules(), TokenLedger()),
                                    out=out, repeats=1, generations=1, repair_steps=1)
        assert finalist.body == repaired
        assert calls == [("dev", original), ("dev", draft), ("dev", repaired),
                         ("sealed-only", ""), ("sealed-only", repaired)]
        assert "Existing rows changed" in client.calls[1][1]
        assert all("trial-sealed" not in prompt for call in client.calls for prompt in call)
    finally:
        for candidate in (out / "artifacts").glob("candidate-*"):
            unseal_snapshot(candidate)
