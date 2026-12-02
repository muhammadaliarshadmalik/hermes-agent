"""Contracts for the live adapters without making network calls."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from evolve.live import HermesModelClient, configured_route


def test_configured_route_uses_main_model(monkeypatch):
    monkeypatch.setattr("hermes_cli.config.load_config_readonly", lambda: {
        "model": {"provider": "openai-codex", "default": "example-model"}
    })
    assert configured_route() == ("openai-codex", "example-model")


def test_configured_route_requires_explicit_main_selection(monkeypatch):
    monkeypatch.setattr("hermes_cli.config.load_config_readonly", lambda: {"model": {}})
    with pytest.raises(ValueError, match="hermes model"):
        configured_route()


def test_model_client_sends_text_only_and_tracks_usage(monkeypatch):
    calls = []

    def fake_call_llm(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content='{"policy":"new","description":"edit"}'))],
            usage=SimpleNamespace(prompt_tokens=12, completion_tokens=8),
        )

    monkeypatch.setattr("agent.auxiliary_client.call_llm", fake_call_llm)
    result = HermesModelClient("openai-codex", "example-model").complete("system", "user")
    assert result.prompt_tokens == 12 and result.completion_tokens == 8
    assert calls[0]["provider"] == "openai-codex" and calls[0]["model"] == "example-model"
    assert calls[0]["tools"] is None
    assert calls[0]["messages"] == [
        {"role": "system", "content": "system"}, {"role": "user", "content": "user"},
    ]
