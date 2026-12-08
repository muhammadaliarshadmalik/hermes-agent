"""A bounded development-only repair operator for procedural guidance."""

from collections.abc import Callable

from evolve.candidate import policy_text_hash
from evolve.proposal import check_proposal
from evolve.results import EvaluationResult
from evolve.variation import HistoryItem, VariationAgent


class DevelopmentRepairAgent(VariationAgent):
    def __init__(self, client, rules, ledger, probe: Callable, steps: int) -> None:
        super().__init__(client, rules, ledger, procedural=True)
        self.probe = probe
        self.steps = steps

    def propose(self, candidate_id, current_policy, result, history):
        proposal = super().propose(candidate_id, current_policy, result, history)
        failed = tuple(task_id for task_id, runs in result.runs_by_task().items()
                       if not all(run.passed for run in runs))
        seen = {policy_text_hash(current_policy)}
        draft_history = list(history)
        for step in range(self.steps):
            if not failed or proposal.proposal is None:
                break
            draft = proposal.proposal
            if check_proposal(draft, current_policy, self.rules, seen):
                break
            seen.add(policy_text_hash(draft.policy_text))
            feedback: EvaluationResult = self.probe(candidate_id, step, failed[0], draft.policy_text)
            if feedback.split != "train" or not feedback.complete or feedback.partial or feedback.error_runs:
                raise ValueError("repair requires usable development evidence")
            if feedback.pass_rate == 1.0:
                break
            draft_history.append(HistoryItem(candidate_id, draft.description, "development probe failed",
                                             feedback.pass_rate, False))
            repaired = super().propose(candidate_id, draft.policy_text, feedback, draft_history)
            if repaired.proposal is None or check_proposal(repaired.proposal, current_policy, self.rules, seen):
                break
            proposal = repaired
        return proposal
