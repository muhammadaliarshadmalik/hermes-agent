"""Evidence and gate behavior in the paired publication diagnostic."""

import json

from evolve.prime_experiment import _run_publication_diagnostic


def test_checkpoint_retries_only_incomplete_trials_and_shares_common_gate(tmp_path, monkeypatch):
    seed = tmp_path / "seed.md"
    seed.write_text("Use Bluefin conventions only.", encoding="utf-8")
    inputs = {"provider": "provider", "model": "model", "repeats": 1}
    calls = []
    incomplete = True

    def trial(_make_agent, fixture, *, guidance):
        task_id = fixture["task_id"]
        calls.append((task_id, bool(guidance)))
        is_other = task_id.endswith("-other")
        completed = not (incomplete and task_id == "promotion-other" and not guidance)
        # The unguided Larch baseline succeeds. Injecting the Bluefin body
        # causes a genuine failure and both common-policy arms should abstain.
        return {"task_id": task_id, "completed": completed,
                "passed": completed and (not guidance if is_other else bool(guidance))}

    monkeypatch.setattr("evolve.prime_experiment._trial", trial)
    first = tmp_path / "first.json"
    _run_publication_diagnostic(None, dict(inputs), 1, first, seed)
    receipt = json.loads(first.read_text(encoding="utf-8"))
    assert receipt["decision_status"] == "infrastructure_incomplete"
    assert "decisions" not in receipt

    incomplete = False
    calls.clear()
    final = tmp_path / "retry.json"
    _run_publication_diagnostic(None, dict(inputs), 1, final, seed, first)
    receipt = json.loads(final.read_text(encoding="utf-8"))
    assert receipt["decisions"] == {
        "previous-prime": True, "previous-avo": False, "common-prime": False,
        "common-avo-original": False, "common-scoped": True,
    }
    assert [item for item in calls if not item[0].startswith("unseen-")] == [
        ("promotion-other", False), ("promotion-other", False),
    ]
