"""Learning token accounting from scripted usage values."""
import pytest

from evolve.fakes import ScriptedModelClient
from evolve.ledger import TokenLedger
from evolve.variation import ModelResponse


def test_ledger_sums_each_model_call_by_candidate_and_globally():
    client = ScriptedModelClient([
        ModelResponse("first", 10, 3),
        ModelResponse("retry", 20, 4),
        ModelResponse("other", 5, 2),
    ])
    ledger = TokenLedger()
    for candidate, purpose in (("candidate-001", "proposal"), ("candidate-001", "retry"),
                               ("candidate-002", "proposal")):
        response = client.complete("system", "user")
        ledger.add(candidate, purpose, response.prompt_tokens, response.completion_tokens)
    assert ledger.learning_tokens("candidate-001") == 37
    assert ledger.learning_tokens("candidate-002") == 7
    assert ledger.total() == 44
    assert len(ledger.entries()) == 3


@pytest.mark.parametrize("bad", [-1, True, 1.5])
def test_ledger_rejects_invalid_token_counts(bad):
    with pytest.raises(ValueError):
        TokenLedger().add("candidate-001", "proposal", bad, 0)
