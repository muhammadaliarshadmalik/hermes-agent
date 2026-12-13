"""Learning-token accounting for variation-model calls."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class TokenEntry:
    candidate_id: str
    purpose: str
    prompt_tokens: int | None
    completion_tokens: int | None

    @property
    def total_tokens(self) -> int:
        return (self.prompt_tokens or 0) + (self.completion_tokens or 0)


class TokenLedger:
    """In-memory append-only ledger; benchmark/task tokens are recorded elsewhere."""

    def __init__(self, receipt_path: Path | None = None) -> None:
        self._entries: list[TokenEntry] = []
        self.receipt_path = receipt_path

    def add(self, candidate_id: str, purpose: str, prompt_tokens: int | None, completion_tokens: int | None) -> None:
        for name, value in (("prompt_tokens", prompt_tokens), ("completion_tokens", completion_tokens)):
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError(f"{name} must be a non-negative integer or unavailable")
        if not isinstance(candidate_id, str) or not candidate_id:
            raise ValueError("candidate_id must be a non-empty string")
        if not isinstance(purpose, str) or not purpose:
            raise ValueError("purpose must be a non-empty string")
        entry = TokenEntry(candidate_id, purpose, prompt_tokens, completion_tokens)
        if self.receipt_path is not None:
            with self.receipt_path.open("a", encoding="utf-8", newline="\n") as receipt:
                receipt.write(json.dumps(asdict(entry)) + "\n")
        self._entries.append(entry)

    def record(self, candidate_id: str, purpose: str, prompt_tokens: int, completion_tokens: int) -> None:
        """Alias with an explicit name for callers that prefer record()."""
        self.add(candidate_id, purpose, prompt_tokens, completion_tokens)

    def entries(self) -> tuple[TokenEntry, ...]:
        return tuple(self._entries)

    def learning_tokens(self, candidate_id: str) -> int:
        return sum(entry.total_tokens for entry in self._entries if entry.candidate_id == candidate_id)

    def total(self) -> int:
        return sum(entry.total_tokens for entry in self._entries)
