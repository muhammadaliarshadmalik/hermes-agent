"""The propose -> check -> evaluate -> decide -> record loop (B2).

One generation:
  1. the variation agent proposes one policy change from TRAIN feedback and past attempts;
  2. proposal checks run before anything is created (scope, size, changed lines, duplicates);
  3. the child candidate is created from the parent, checked against its parent, sealed;
  4. it is evaluated on the train split (an incomplete run is redone once; outcome=error runs
     are rerun once, while timeouts count as failures and are not rerun);
  5. ``decide`` accepts or rejects it, and a lineage record is written for EVERY outcome;
  6. an accepted candidate becomes the parent.

Candidate ids are allocated for every proposal, so lineage ids are unique even when a proposal
is rejected before a folder exists. The evaluator is any object with
``evaluate(candidate_dir, split) -> EvaluationResult`` and, optionally,
``rerun(candidate_dir, task_runs) -> list[TaskRun]``. Held-out data is never touched here.

Standard library only.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol

from evolve.acceptance import AcceptanceParams, decide, required_gain
from evolve.efficiency import CORRECTNESS
from evolve.candidate import (
    create_child_candidate,
    normalize_policy_text,
    policy_text,
    policy_text_hash,
    validate_candidate,
)
from evolve.guard.scope import ScopeRules, check_child_changes
from evolve.ledger import TokenLedger
from evolve.isolation import sanitized_runner_environment
from evolve.patching import make_unified_diff
from evolve.proposal import ProposalRules, check_proposal, primary_reason
from evolve.records import (
    baseline_record,
    evaluated_record,
    not_evaluated_record,
    utc_now,
)
from evolve.results import EvaluationResult, merge_reruns
from evolve.variation import HistoryItem, VariationAgent
from evolve.versioning import hash_directory, seal_snapshot

CANDIDATE_NUMBER = re.compile(r"^candidate-(\d{3,})$")


class LoopError(RuntimeError):
    """The loop cannot run (for example, the baseline evaluation is unusable)."""


class LineageSink(Protocol):
    def append(self, record: dict[str, Any]) -> None: ...


class Evaluator(Protocol):
    def evaluate(self, candidate_dir: Path, split: str) -> EvaluationResult: ...


@dataclass(frozen=True)
class LoopConfig:
    max_generations: int = 5
    max_consecutive_rejections: int | None = 3
    max_learning_tokens: int | None = None
    history_window: int = 5
    acceptance: AcceptanceParams = field(default_factory=AcceptanceParams)
    proposal_rules: ProposalRules = field(default_factory=ProposalRules)
    seal_baseline: bool = False  # sealing makes files read-only, which can annoy git on Windows
    stop_at_ceiling: bool = False
    abort_on_infrastructure: bool = False


@dataclass
class LoopSummary:
    records: list[dict[str, Any]]
    stop_reason: str
    current_parent_id: str
    finalist_result: EvaluationResult


@dataclass
class _State:
    """What the loop carries from one generation to the next."""

    parent_id: str
    parent_policy: str
    parent_result: EvaluationResult
    known_hashes: set[str]
    history: list[HistoryItem] = field(default_factory=list)
    consecutive_rejections: int = 0


class EvolutionLoop:
    def __init__(
        self,
        artifacts_dir: str | Path,
        state_dir: str | Path,
        evaluator: Evaluator,
        agent: VariationAgent,
        sink: LineageSink,
        ledger: TokenLedger | None = None,
        config: LoopConfig | None = None,
        clock: Callable[[], str] = utc_now,
        *,
        initial_history: tuple[HistoryItem, ...] = (),
        body_validator: Callable[[str], None] | None = None,
    ) -> None:
        self.artifacts_dir = Path(artifacts_dir)
        self.state_dir = Path(state_dir)
        self.evaluator = evaluator
        self.agent = agent
        self.sink = sink
        self.ledger = ledger if ledger is not None else agent.ledger
        self.config = config or LoopConfig()
        self.clock = clock
        self.initial_history = initial_history
        self.body_validator = body_validator
        self.scope = ScopeRules(max_bytes=self.config.proposal_rules.max_policy_bytes)
        self._records: list[dict[str, Any]] = []

    # --- small helpers ---------------------------------------------------------

    def _emit(self, record: dict[str, Any]) -> None:
        self.sink.append(record)
        self._records.append(record)

    def _next_number(self) -> int:
        numbers = [0]
        if self.artifacts_dir.is_dir():
            for entry in self.artifacts_dir.iterdir():
                match = CANDIDATE_NUMBER.match(entry.name)
                if match:
                    numbers.append(int(match.group(1)) + 1)
        return max(numbers)

    def _evaluate(self, candidate_dir: Path) -> EvaluationResult:
        """Evaluate on train; redo an incomplete run once; rerun outcome=error runs once.

        Timeouts are NOT rerun: they count as failures (agreed with B1), and rerunning only
        some outcomes would hide noise. Errors that remain after the rerun make the candidate
        crashed instead of judged.
        """
        with sanitized_runner_environment():
            result = self.evaluator.evaluate(candidate_dir, "train")
        if not result.complete:
            with sanitized_runner_environment():
                result = self.evaluator.evaluate(candidate_dir, "train")
        rerun = getattr(self.evaluator, "rerun", None)
        errors = result.error_runs
        if result.complete and errors and rerun is not None:
            with sanitized_runner_environment():
                replacements = rerun(candidate_dir, errors)
            result = merge_reruns(result, replacements)
        return result

    def _write_diff(self, child_id: str, diff: str) -> str:
        folder = self.state_dir / "diffs"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{child_id}.patch").write_text(diff, encoding="utf-8", newline="\n")
        return f"diffs/{child_id}.patch"

    def _stop_reason(self, state: _State) -> str | None:
        if self.config.stop_at_ceiling and self.config.acceptance.objective == CORRECTNESS:
            result = state.parent_result
            headroom = result.n_runs - result.total_passes
            if headroom < required_gain(self.config.acceptance.min_gain_tasks, result.repeats()):
                return "development_ceiling"
        limit = self.config.max_consecutive_rejections
        if limit is not None and state.consecutive_rejections >= limit:
            return "max_consecutive_rejections"
        budget = self.config.max_learning_tokens
        if budget is not None and self.ledger.total() >= budget:
            return "max_learning_tokens"
        return None

    def _baseline_is_unusable(self, result: EvaluationResult) -> bool:
        return not result.complete or result.partial or bool(result.error_runs)

    # --- one generation --------------------------------------------------------

    def _reject_early(
        self,
        state: _State,
        child_id: str,
        description: str,
        reason: str,
        **fields: Any,
    ) -> None:
        """Record a candidate that was never evaluated."""
        self._emit(
            not_evaluated_record(
                child_id,
                state.parent_id,
                reason,
                learning_tokens=self.ledger.learning_tokens(child_id),
                created_at=self.clock(),
                **fields,
            )
        )
        state.history.append(HistoryItem(child_id, description, reason, None, False))
        state.consecutive_rejections += 1

    def _generation(self, state: _State, child_id: str) -> None:
        rules = self.config.proposal_rules
        window = state.history[-self.config.history_window :]
        with sanitized_runner_environment():
            outcome = self.agent.propose(child_id, state.parent_policy, state.parent_result, window)

        if outcome.proposal is None:
            self._reject_early(
                state, child_id, f"unusable reply: {outcome.error}", "rejected_invalid_patch"
            )
            return

        proposal = outcome.proposal
        text = normalize_policy_text(proposal.policy_text)
        text_hash = policy_text_hash(text)
        violations = check_proposal(proposal, state.parent_policy, rules, state.known_hashes)
        state.known_hashes.add(text_hash)
        if violations:
            self._reject_early(
                state, child_id, proposal.description, primary_reason(violations),
                policy_hash=text_hash,
            )
            return

        if self.body_validator is not None:
            try:
                self.body_validator(text)
            except ValueError as error:
                self._reject_early(state, child_id, str(error), "rejected_scope_violation",
                                   policy_hash=text_hash)
                return

        diff_ref = self._write_diff(child_id, make_unified_diff(state.parent_policy, text))
        child_dir = create_child_candidate(
            self.artifacts_dir, state.parent_id, text, proposal.description, child_id,
            rules.max_policy_bytes,
        )
        parent_dir = self.artifacts_dir / state.parent_id
        if check_child_changes(parent_dir, child_dir, self.scope):
            shutil.rmtree(child_dir, ignore_errors=True)
            self._reject_early(
                state, child_id, proposal.description, "rejected_scope_violation",
                policy_hash=text_hash, diff_ref=diff_ref,
            )
            return

        artifact_hash = seal_snapshot(child_dir)
        result = self._evaluate(child_dir)
        if self.config.abort_on_infrastructure and result.infra_runs:
            result = EvaluationResult(result.runs, split=result.split, complete=False,
                                      source=result.source, partial=result.partial)
        decision = decide(state.parent_result, result, self.config.acceptance)
        if self.config.acceptance.objective != CORRECTNESS:
            folder = self.state_dir / "decisions"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{child_id}.json").write_text(
                json.dumps(asdict(decision), indent=2) + "\n", encoding="utf-8"
            )
        self._emit(
            evaluated_record(
                child_id, state.parent_id, artifact_hash, text_hash, diff_ref, result, decision,
                self.ledger.learning_tokens(child_id), self.clock(),
            )
        )
        if self.config.abort_on_infrastructure and not result.complete:
            raise LoopError("candidate evaluation was inconclusive")
        state.history.append(
            HistoryItem(
                child_id, proposal.description, decision.decision_reason,
                decision.score, decision.accepted,
            )
        )
        if decision.accepted:
            state.parent_id, state.parent_policy, state.parent_result = child_id, text, result
            state.consecutive_rejections = 0
        else:
            state.consecutive_rejections += 1

    # --- the loop --------------------------------------------------------------

    def run(self, baseline_id: str = "candidate-000", *, baseline_result: EvaluationResult | None = None) -> LoopSummary:
        baseline_dir = self.artifacts_dir / baseline_id
        validate_candidate(baseline_dir, self.config.proposal_rules.max_policy_bytes)
        if baseline_result is None:
            baseline_result = self._evaluate(baseline_dir)
        if self._baseline_is_unusable(baseline_result) or (
            self.config.abort_on_infrastructure and baseline_result.infra_runs
        ):
            raise LoopError("the baseline evaluation is incomplete, partial or has error outcomes")

        baseline_policy = policy_text(baseline_dir)
        if self.config.seal_baseline:
            baseline_hash = seal_snapshot(baseline_dir)
        else:
            baseline_hash = hash_directory(baseline_dir)
        self._emit(
            baseline_record(
                baseline_id, baseline_hash, policy_text_hash(baseline_policy),
                baseline_result, self.clock(),
            )
        )

        state = _State(
            parent_id=baseline_id,
            parent_policy=baseline_policy,
            parent_result=baseline_result,
            known_hashes={policy_text_hash(baseline_policy)},
            history=list(self.initial_history),
        )
        number = self._next_number()
        stop = "max_generations"
        for _ in range(self.config.max_generations):
            reason = self._stop_reason(state)
            if reason:
                stop = reason
                break
            self._generation(state, f"candidate-{number:03d}")
            number += 1
        else:
            stop = self._stop_reason(state) or "max_generations"
        return LoopSummary(list(self._records), stop, state.parent_id, state.parent_result)
