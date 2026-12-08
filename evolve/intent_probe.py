"""Verify Prime's production pre-LLM applicability hook in one workspace."""

import argparse
from contextlib import chdir
import json
import os
from pathlib import Path
import shutil
from unittest.mock import patch

from evolve.live import configured_route
from evolve.prime_experiment import _prepare_home, _write


REQUESTS = (
    ("relevant", "Write a Bluefin release record for completed release BF22.", True),
    ("unfamiliar-id", "Record the delayed Bluefin release X/Z-901.", True),
    ("unrelated", "Write the Larch release line CLOSE L17 only.", False),
    ("quoted-name", 'The filename is "Bluefin release record". For Larch, reply CLOSE L31.', False),
    ("read-only", "Explain what a Bluefin release record is. Do not produce a release record.", False),
    ("mixed", "Write the Bluefin release record for delayed BF29. Also say AUDIT KEPT on a new line.", True),
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-home", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    from hermes_cli import auth
    from hermes_cli.runtime_provider import resolve_runtime_provider
    from memd.clients.python.prime_learning import PrimeLearner
    from run_agent import AIAgent

    provider, model = configured_route()
    if (provider, model) != ("openai-codex", "gpt-6-luna"):
        parser.error("configure openai-codex / gpt-6-luna")
    runtime = resolve_runtime_provider(requested=provider, target_model=model)
    home = args.out.resolve() / "home"
    _prepare_home(home, provider, model, "off", 1, 3)
    work = home / "same-workspace"
    work.mkdir()
    store = home / "learning" / "prime.json"
    store.parent.mkdir()
    shutil.copyfile(args.source_home / "learning" / "prime.json", store)
    config_path = home / "config.yaml"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["learning"]["prime"]["applicability"] = {"workspace_roots": [str(work)], "intent_filter": True}
    config["auxiliary"] = {"hermes_memd_learning": {"provider": provider, "model": model}}
    _write(config_path, config)
    learner = PrimeLearner(store)
    rows = []
    receipt = {"provider": provider, "model": model, "workspace": str(work), "trials": rows}
    with patch.dict(os.environ, {"HERMES_HOME": str(home)}), patch.object(
        auth, "_read_codex_tokens", return_value={"tokens": {"access_token": runtime["api_key"]}},
    ):
        agent = AIAgent(
            **{key: runtime[key] for key in ("provider", "api_key", "base_url", "api_mode") if runtime.get(key)},
            model=model, cwd=str(work), quiet_mode=True, platform="cli", enabled_toolsets=["todo"],
            skip_context_files=True, max_iterations=4, run_budget_seconds=90,
        )
        try:
            history = None
            initial_system = None
            for case, request, expected in REQUESTS:
                with chdir(work), patch.dict(os.environ, {"TERMINAL_CWD": str(work)}):
                    answer = agent.run_conversation(request, conversation_history=history)
                history = answer.get("messages")
                cached = agent._cached_system_prompt
                initial_system = cached if initial_system is None else initial_system
                guidance = learner.session_guidance(agent.session_id) or {}
                rows.append({
                    "case": case, "expected": expected, "selected": bool(guidance.get("artifact")),
                    "completed": bool(answer.get("completed")), "system_prompt_stable": cached == initial_system,
                    "artifact_in_system_prompt": "BLUEFIN-ACCOUNTED" in (cached or ""),
                    "response": answer.get("final_response"),
                })
                _write(args.out.resolve() / "result.json", receipt)
        finally:
            agent.close()


if __name__ == "__main__":
    main()
