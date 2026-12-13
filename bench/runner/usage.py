"""Capture the top-level model responses and tool starts observed in one trial."""
from __future__ import annotations

import logging
from threading import get_ident
from collections.abc import Mapping
from contextlib import contextmanager


def _field(value, name):
    return value.get(name) if isinstance(value, Mapping) else getattr(value, name, None)


def _reported(value) -> bool:
    return type(value) is int and value >= 0


class ExecutionUsage(logging.Handler):
    def __init__(self, session_id, *, legacy_log=False):
        super().__init__(logging.INFO)
        self.session_id = session_id
        self.legacy_log = legacy_log
        self.thread_id = get_ident()
        self.responses = []
        self.tools = []

    def emit(self, record):
        if getattr(record, "response_session", None) != self.session_id:
            if self.legacy_log and record.thread == self.thread_id:
                self._read_legacy_record(record)
            return
        usage = record.response_usage
        wire = getattr(record, "response_usage_wire", None)
        prompt = _field(wire, "input_tokens")
        completion = _field(wire, "output_tokens")
        details = _field(wire, "input_tokens_details")
        if prompt is None:
            prompt = _field(wire, "prompt_tokens")
            completion = _field(wire, "completion_tokens")
            details = _field(wire, "prompt_tokens_details")
        cached = _field(details, "cached_tokens")
        if cached is None:
            cached = _field(wire, "cache_read_input_tokens")
        self.responses.append({
            "model": getattr(record, "response_model", None),
            "input_tokens": usage.prompt_tokens if usage and _reported(prompt) else None,
            "output_tokens": usage.output_tokens if usage and _reported(completion) else None,
            "cached_input_tokens": usage.cache_read_tokens if usage and _reported(cached) else None,
        })

    def _read_legacy_record(self, record):
        # The pinned, unmodified runtime exposes normalized counts in this API-call log.
        if not isinstance(record.msg, str) or not record.msg.startswith("API call #%d: model="):
            return
        args = record.args
        prompt, completion = args[3:5] if "in=%d out=%d" in record.msg else (None, None)
        self.responses.append({
            "model": None, "input_tokens": prompt, "output_tokens": completion,
            "cached_input_tokens": None,
        })

    def tool_start(self, call_id, name, args):
        self.tools.append((name, args))

    @contextmanager
    def capture(self):
        logger = logging.getLogger("agent.conversation_loop")
        previous_level = logger.level
        logger.addHandler(self)
        logger.setLevel(min(logging.INFO, logger.getEffectiveLevel()))
        try:
            yield
        finally:
            logger.removeHandler(self)
            logger.setLevel(previous_level)

    def summary(self, steps):
        totals = {}
        for name in ("input_tokens", "output_tokens", "cached_input_tokens"):
            values = [response[name] for response in self.responses]
            totals[name] = sum(values) if values and None not in values else None
        prompt, completion = totals["input_tokens"], totals["output_tokens"]
        total = prompt + completion if prompt is not None and completion is not None else None
        duplicate_tools = sum(
            self.tools[index] == self.tools[index - 1] for index in range(1, len(self.tools))
        )
        models = {response["model"] for response in self.responses}
        return {
            **totals, "total_execution_tokens": total, "provider_responses": self.responses,
            "usage_source": "provider_reported" if total is not None else "unavailable",
            "actual_model": next(iter(models)) if len(models) == 1 else None,
            "model_calls": len(self.responses), "tool_calls": len(self.tools),
            "agent_steps": steps, "consecutive_duplicate_tool_calls": duplicate_tools,
        }
