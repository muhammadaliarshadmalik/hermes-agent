"""Text-only variation agent; model calls have no tool or filesystem interface."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Protocol

from evolve.ledger import TokenLedger
from evolve.proposal import Proposal, ProposalRules, parse_proposal
from evolve.results import EvaluationResult


class HeldoutLeak(ValueError):
    """Raised when non-train evaluation data is supplied to the variation agent."""


@dataclass(frozen=True)
class ModelResponse:
    text: str
    prompt_tokens: int | None = 0
    completion_tokens: int | None = 0


class ModelClient(Protocol):
    """Minimal text-completion contract. It exposes no tools, shell, or file operations."""

    def complete(self, system: str, user: str) -> ModelResponse: ...


@dataclass(frozen=True)
class HistoryItem:
    candidate_id: str
    description: str
    decision_reason: str
    score: float | None
    accepted: bool


@dataclass(frozen=True)
class ProposalOutcome:
    proposal: Proposal | None
    error: str | None = None


def build_feedback(result: EvaluationResult, *, iteration_budget: int | None = None) -> str:
    """Summarize only train runs; passing tasks are omitted unless not all repeats passed."""
    if result.split != "train":
        raise HeldoutLeak("variation feedback must come from the train split")
    if result.partial:
        raise ValueError("partial task-subset runs cannot be used as variation feedback")
    by_task: dict[str, list] = result.runs_by_task()
    lines = []
    for task_id, runs in sorted(by_task.items()):
        passes = sum(run.passed for run in runs)
        if passes == len(runs):
            continue
        lines.append(f"{task_id}: passed {passes}/{len(runs)} repeats")
        if iteration_budget is not None:
            exhausted = sum(not run.passed and run.steps >= iteration_budget for run in runs)
            if exhausted:
                lines.append(f"  - {exhausted} failed trial(s) used all {iteration_budget} agent iterations")
        reasons = []
        for run in runs:
            if run.passed:
                continue
            label = run.outcome
            reason = (run.failure_reason or "no failure reason")[:300]
            item = f"{label}: {reason}"
            if item not in reasons:
                reasons.append(item)
            if len(reasons) == 2:
                break
        lines.extend(f"  - {reason}" for reason in reasons)
    return "\n".join(lines) if lines else "All observed train tasks passed in every repeat."


class VariationAgent:
    """Ask a text-only ModelClient for one full replacement policy and its description."""

    def __init__(self, client: ModelClient, rules: ProposalRules, ledger: TokenLedger,
                 *, procedure_scope: str | None = None, iteration_budget: int | None = None,
                 efficiency_metric: str | None = None) -> None:
        self.client = client
        self.rules = rules
        self.ledger = ledger
        self.procedure_scope = procedure_scope
        self.iteration_budget = iteration_budget
        self.efficiency_metric = efficiency_metric

    def _prompt(
        self,
        candidate_id: str,
        current_policy: str,
        result: EvaluationResult,
        history: list[HistoryItem],
    ) -> tuple[str, str]:
        feedback = build_feedback(result, iteration_budget=self.iteration_budget)
        attempts = history[-5:]
        history_text = "\n".join(
            f"{item.candidate_id}: {item.description} -> {item.decision_reason}; "
            f"score={item.score if item.score is not None else 'not evaluated'}"
            for item in attempts
        ) or "No earlier attempts."
        forbidden = sorted(set(self.rules.forbidden_terms) | set(self.rules.task_ids))
        system = (
            "You propose one bounded improvement to an instruction policy. You have no tools, "
            "shell, or file access. Use only the supplied TRAIN feedback and attempt history. "
            "Return exactly one JSON object with string keys policy and description; policy "
            "must be the complete replacement text. Do not mention held-out data, benchmark "
            "internals, or forbidden terms/task identifiers."
        )
        if self.procedure_scope is not None:
            system += (" Refine only the supplied procedure. Preserve its applicability and "
                       "improve prerequisites, ordering, verification, recovery or boundary cases.")
        elif self.iteration_budget is not None:
            system += (" When failed trials used the iteration budget, consider how the agent can complete "
                       "all deliverables and verification with fewer sequential tool rounds.")
        user = (
            f"Candidate id: {candidate_id}\n\nCurrent complete policy:\n{current_policy}\n"
            f"\nTRAIN failure feedback only:\n{feedback}\n\nLast attempts:\n{history_text}\n"
            f"\nLimits: at most {self.rules.max_policy_bytes} UTF-8 bytes; at most "
            f"{self.rules.max_changed_lines} added/removed lines; description "
            f"{self.rules.min_description_chars}-{self.rules.max_description_chars} chars.\n"
            f"Forbidden strings: {json.dumps(forbidden, ensure_ascii=False)}"
        )
        if self.procedure_scope is not None:
            user = f"Procedure scope: {self.procedure_scope}\n\n" + user
        if self.efficiency_metric is not None:
            system += (
                " Preserve every task requirement, scope, output schema, error recovery and required "
                "verification. Target observed redundant operations and unnecessary sequential calls. "
                "Use targeted verification and stop after completing the task."
            )
            evidence = [
                {"task_id": run.task_id, "repeat": run.repeat, "outcome": run.outcome,
                 **{key: run.usage.get(key) for key in (
                     self.efficiency_metric, "input_tokens", "output_tokens", "model_calls",
                     "tool_calls", "agent_steps", "consecutive_duplicate_tool_calls")}}
                for run in result.runs if run.usage
            ]
            user += f"\nDevelopment efficiency evidence ({self.efficiency_metric}):\n"
            user += json.dumps(evidence)
        return system, user

    def propose(
        self,
        candidate_id: str,
        current_policy: str,
        result: EvaluationResult,
        history: list[HistoryItem],
    ) -> ProposalOutcome:
        system, user = self._prompt(candidate_id, current_policy, result, history)
        last_error = None
        for attempt in range(2):
            purpose = "proposal_retry" if attempt else "proposal"
            try:
                response = self.client.complete(system, user)
            except Exception:
                self.ledger.add(candidate_id, purpose, None, None)
                raise
            if not isinstance(response, ModelResponse):
                raise TypeError("ModelClient.complete must return ModelResponse")
            self.ledger.add(candidate_id, purpose, response.prompt_tokens, response.completion_tokens)
            try:
                return ProposalOutcome(parse_proposal(response.text))
            except ValueError as error:
                last_error = str(error)
                if attempt == 0:
                    user += f"\n\nYour previous response was invalid: {last_error}. Retry with exactly the required JSON."
        return ProposalOutcome(None, last_error)
