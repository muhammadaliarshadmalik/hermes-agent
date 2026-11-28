"""Learning-token accounting for variation-model calls."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TokenEntry:
    candidate_id: str
    purpose: str
    prompt_tokens: int
    completion_tokens: int

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class TokenLedger:
    """In-memory append-only ledger; benchmark/task tokens are recorded elsewhere."""

    def __init__(self) -> None:
        self._entries: list[TokenEntry] = []

    def add(self, candidate_id: str, purpose: str, prompt_tokens: int, completion_tokens: int) -> None:
        for name, value in (("prompt_tokens", prompt_tokens), ("completion_tokens", completion_tokens)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if not isinstance(candidate_id, str) or not candidate_id:
            raise ValueError("candidate_id must be a non-empty string")
        if not isinstance(purpose, str) or not purpose:
            raise ValueError("purpose must be a non-empty string")
        self._entries.append(TokenEntry(candidate_id, purpose, prompt_tokens, completion_tokens))

    def record(self, candidate_id: str, purpose: str, prompt_tokens: int, completion_tokens: int) -> None:
        """Alias with an explicit name for callers that prefer record()."""
        self.add(candidate_id, purpose, prompt_tokens, completion_tokens)

    def entries(self) -> tuple[TokenEntry, ...]:
        return tuple(self._entries)

    def learning_tokens(self, candidate_id: str) -> int:
        return sum(entry.total_tokens for entry in self._entries if entry.candidate_id == candidate_id)

    def total(self) -> int:
        return sum(entry.total_tokens for entry in self._entries)
