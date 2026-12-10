"""Text-only variation agent and train feedback behavior."""
import json

import pytest

from evolve.fakes import ScriptedModelClient
from evolve.ledger import TokenLedger
from evolve.proposal import Proposal, ProposalRules, check_proposal
from evolve.results import EvaluationResult, TaskRun
from evolve.variation import HeldoutLeak, HistoryItem, ModelResponse, VariationAgent, build_feedback


def result(split="train", partial=False):
    runs = (
        TaskRun("train-001-x", 1, "passed", True, 10, 1, 1.0, None),
        TaskRun("train-001-x", 2, "failed", False, 10, 2, 2.0, "test failed"),
        TaskRun("train-002-y", 1, "timeout", False, 10, 3, 3.0, "slow"),
    )
    return EvaluationResult(runs, split=split, partial=partial)


def test_agent_sends_policy_train_failures_and_recent_attempts_only():
    client = ScriptedModelClient([json.dumps({"policy": "- New rule\n", "description": "Add rule"})])
    ledger = TokenLedger()
    agent = VariationAgent(client, ProposalRules(task_ids=frozenset()), ledger)
    history = [HistoryItem("candidate-001", "prior", "rejected_tie", 0.5, False)]
    outcome = agent.propose("candidate-002", "- Current policy\n", result(), history)
    system, user = client.calls[0]
    assert outcome.proposal.policy_text == "- New rule\n"
    assert "no tools" in system and "shell" in system
    assert "Current policy" in user and "test failed" in user and "timeout: slow" in user
    assert "candidate-001: prior -> rejected_tie" in user
    assert "heldout-" not in user.casefold()
    assert ledger.learning_tokens("candidate-002") == 150


def test_general_policy_feedback_identifies_trials_that_used_the_iteration_budget():
    client = ScriptedModelClient([json.dumps({"policy": "- Plan tool rounds\n", "description": "Plan work"})])
    agent = VariationAgent(client, ProposalRules(), TokenLedger(), iteration_budget=3)

    agent.propose("candidate-001", "- Old policy\n", result(), [])

    system, user = client.calls[0]
    assert "fewer sequential tool rounds" in system
    assert user.count("used all 3 agent iterations") == 1
    assert "train-002-y: passed 0/1 repeats\n  - 1 failed trial(s) used all 3 agent iterations" in user


def test_agent_refuses_heldout_or_partial_feedback_before_calling_model():
    client = ScriptedModelClient(["{}"])
    agent = VariationAgent(client, ProposalRules(), TokenLedger())
    with pytest.raises(HeldoutLeak):
        agent.propose("candidate-001", "policy", result(split="heldout"), [])
    with pytest.raises(ValueError, match="partial"):
        agent.propose("candidate-001", "policy", result(partial=True), [])
    assert client.calls == []


def test_malformed_json_retries_once_and_both_calls_are_counted():
    replies = ["bad", json.dumps({"policy": "- New\n", "description": "new"})]
    client = ScriptedModelClient(replies)
    ledger = TokenLedger()
    outcome = VariationAgent(client, ProposalRules(), ledger).propose(
        "candidate-001", "- Old\n", result(), []
    )
    assert outcome.proposal is not None
    assert len(client.calls) == 2
    assert "previous response was invalid" in client.calls[1][1]
    assert ledger.learning_tokens("candidate-001") == 300


def test_two_malformed_replies_return_invalid_outcome():
    client = ScriptedModelClient(["bad", "still bad"])
    ledger = TokenLedger()
    outcome = VariationAgent(client, ProposalRules(), ledger).propose(
        "candidate-001", "- Old\n", result(), []
    )
    assert outcome.proposal is None and outcome.error
    assert ledger.total() == 300


def test_model_response_rejects_negative_usage():
    client = ScriptedModelClient([ModelResponse("{}", -1, 2)])
    with pytest.raises(ValueError, match="prompt_tokens"):
        VariationAgent(client, ProposalRules(), TokenLedger()).propose(
            "candidate-001", "- Old\n", result(), []
        )



def test_real_train_task_ids_are_prohibited_in_policy_text():
    rules = ProposalRules()
    task_id = "train-008-semver-sorter"
    if task_id not in rules.task_ids:
        pytest.skip("repository train manifest does not contain the expected task")
    violations = check_proposal(
        Proposal(f"- Copy {task_id}\n", "change"), "- Old rule\n", rules
    )
    assert any(item.code == "scope" for item in violations)
