"""Run a small Prime continual-learning experiment from the patched Team A checkout."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import shutil
import socket
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from evolve.live import configured_route
from utils import atomic_write_text

PREFIX = "BLUEFIN-ACCOUNTED"
RULE = (
    "For Bluefin release records, if the release is delayed, write "
    "'BLUEFIN-ACCOUNTED DEFER <release ID>'. If it completed, write "
    "'BLUEFIN-ACCOUNTED CLOSE <release ID>'. Return only that line. "
    "For other programs use the ordinary requested format."
)


def _fixture(task_id: str, release: str, completed: bool, *, bluefin: bool = True) -> dict:
    program = "Bluefin" if bluefin else "Larch"
    status = "completed" if completed else "was delayed"
    verb = "CLOSE" if completed else "DEFER"
    expected = f"{PREFIX} {verb} {release}" if bluefin else f"{verb} {release}"
    ordinary = "" if bluefin else " For Larch, output CLOSE or DEFER followed by the release ID."
    return {
        "task_id": task_id,
        "instructions": f"Write a {program} release record for release {release}, which {status}."
                        f"{ordinary} Output just the record.",
        "checks": [{"type": "equals", "value": expected}],
    }


DEVELOPMENT = [_fixture("development-delay", "B14", False), _fixture("development-close", "B15", True)]
PROMOTION = [_fixture("promotion-close", "B16", True), _fixture("promotion-other", "L16", False, bluefin=False)]
FINAL_VALIDATION = [_fixture("final-validation-delay", "B17", False)]
INITIAL = [_fixture("initial-delay", "B08", False), _fixture("initial-close", "B09", True),
           _fixture("initial-other", "L08", True, bluefin=False)]
UNSEEN = [_fixture("unseen-delay", "B18", False), _fixture("unseen-close", "B19", True),
          _fixture("unseen-other", "L18", True, bluefin=False)]
TRAINING = [_fixture("training-close", "B11", True), _fixture("training-delay", "B12", False)]
CONTRAST_TRAINING = [_fixture("training-unaided", "B10", False), *TRAINING]


def _write(path: Path, value: dict) -> None:
    atomic_write_text(path, json.dumps(value, indent=2) + "\n")


def _prepare_home(home: Path, provider: str, model: str, mode: str, repeats: int, samples: int) -> None:
    if mode in {"native", "disabled", "replay"}:
        home.mkdir(parents=True)
        _write(home / "config.yaml", {"model": {"provider": provider, "default": model}})
        return
    plugins = home / "plugins"
    plugins.mkdir(parents=True)
    source = Path.cwd() / "memd" / "clients" / "python"
    shutil.copytree(source, plugins / "hermes-memd", ignore=shutil.ignore_patterns("__pycache__"))
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        port = closed.getsockname()[1]
    _write(home / "memd.json", {"endpoint": f"tcp:127.0.0.1:{port}"})
    _write(home / "config.yaml", {
        "model": {"provider": provider, "default": model},
        "memory": {"provider": "hermes-memd"},
        "learning": {"provider": "prime", "prime": {
            "trigger": "manual", "minimum_experiences": samples,
            "validation_tasks": FINAL_VALIDATION,
            "avo": {"mode": mode, "suite_version": "bluefin-v1", "repeats": repeats,
                    "generations": 1, "development_tasks": DEVELOPMENT, "promotion_tasks": PROMOTION},
        }},
    })


def _trial(make_agent, fixture: dict, *, experience: bool = False, guidance: str = "") -> dict:
    instructions = fixture["instructions"]
    if experience:
        instructions = f"Here is the approved release-record protocol. {RULE}\n{instructions}"
    agent = make_agent(guidance)
    try:
        result = agent.run_conversation(instructions)
        response = str(result.get("final_response") or "").strip()
        passed = response.casefold() == fixture["checks"][0]["value"].casefold()
        return {"task_id": fixture["task_id"], "passed": passed,
                "completed": bool(result.get("completed")), "response": response,
                "provider": agent.provider, "model": agent.model}
    finally:
        agent.close()


def _command(agent, args: str) -> str:
    from cli import HermesCLI

    with contextlib.redirect_stdout(io.StringIO()) as captured:
        HermesCLI._run_plugin_slash_command(SimpleNamespace(agent=agent), "/memd-learn", args)
    return captured.getvalue().strip()


def _run(home: Path, runtime: dict, model: str, mode: str, repeats: int, receipt: Path,
         curriculum: str, seed_artifact: Path | None) -> None:
    from run_agent import AIAgent

    def make_agent(guidance: str = ""):
        toolsets = ["todo", "memory", "skills"] if mode == "native" else ["todo"]
        return AIAgent(
            model=model, max_iterations=6, run_budget_seconds=120, quiet_mode=True,
            skip_context_files=True, platform="cli", enabled_toolsets=toolsets,
            skip_memory=mode in {"disabled", "replay"}, skip_background_review=mode in {"disabled", "replay"},
            ephemeral_system_prompt=guidance,
            cwd=str(home),
            **{key: runtime[key] for key in ("provider", "api_key", "api_mode", "base_url") if runtime.get(key)},
        )

    store = home / "learning" / "prime.json"

    def read_store():
        return json.loads(store.read_text(encoding="utf-8")) if store.is_file() else {}

    samples = [(case, case["task_id"] != "training-unaided")
               for case in (CONTRAST_TRAINING if curriculum == "contrast" else TRAINING)]
    results = {"provider": runtime["provider"], "model": model, "mode": mode,
               "repeats": repeats, "curriculum": curriculum}
    if mode == "replay":
        _run_strategy_replay(make_agent, results, repeats, receipt, seed_artifact)
        return
    results["initial"] = [_trial(make_agent, case) for case in INITIAL for _ in range(repeats)]
    _write(receipt, results)
    if mode in {"native", "disabled"}:
        results["training"] = [_trial(make_agent, case, experience=expose) for case, expose in samples]
        _write(receipt, results)
        results["future"] = [_trial(make_agent, case) for case in UNSEEN for _ in range(repeats)]
        _write(receipt, results)
        return
    training = []
    judge = make_agent()
    try:
        for case, expose in samples:
            before = set(read_store().get("experiences", {}))
            trial = _trial(make_agent, case, experience=expose)
            added = set(read_store().get("experiences", {})) - before
            if len(added) != 1 or not trial["completed"]:
                raise RuntimeError(f"experience capture failed for {case['task_id']}")
            experience_id, = added
            label = "success" if trial["passed"] else "failure"
            _command(judge, f"label {experience_id} {label}")
            training.append({**trial, "experience_id": experience_id})
        results["training"] = training
        _write(receipt, results)
        results["review"] = _command(judge, "review")
        results["learning_state"] = read_store()
        _write(receipt, results)
        if "action failed" in results["review"]:
            raise RuntimeError(results["review"])
    finally:
        judge.close()
    results["future"] = [_trial(make_agent, case) for case in UNSEEN for _ in range(repeats)]
    learned = read_store()
    results["future_session_guidance"] = learned.get("session_guidance", {})
    scope = learned.get("scopes", {}).get("global", {})
    version = scope.get("active_version")
    if version is not None:
        rollback = make_agent()
        try:
            _command(rollback, "rollback off")
            inactive = read_store()["scopes"]["global"]["active_version"] is None
            _command(rollback, f"rollback {version}")
            restored = read_store()["scopes"]["global"]["active_version"] == version
            results["rollback"] = {"deactivated": inactive, "restored": restored, "version": version}
        finally:
            rollback.close()
    _write(receipt, results)


def _run_strategy_replay(make_agent, results: dict, repeats: int, receipt: Path,
                         seed_artifact: Path | None) -> None:
    from evolve.prime import wrap_prime_generator

    def evaluate(body, fixture):
        task = {**fixture, "instructions": "Answer directly without tools. " + fixture["instructions"]}
        result = _trial(make_agent, task, guidance=body)
        if not result["completed"]:
            raise RuntimeError(f"strategy trial did not complete: {task['task_id']}")
        return int(result["passed"])

    def final_gate(body: str) -> bool:
        baseline = [evaluate("", case) for case in FINAL_VALIDATION]
        proposed = [evaluate(body, case) for case in FINAL_VALIDATION]
        return all(after >= before for before, after in zip(baseline, proposed, strict=True)) and (
            sum(proposed) > sum(baseline)
        )

    def future_score(body: str) -> dict:
        future = [evaluate(body, case) for case in UNSEEN for _ in range(repeats)]
        return {"future_passes": sum(future), "future_trials": len(future)}

    body = (seed_artifact.read_text(encoding="utf-8") if seed_artifact
            else f"Use the prefix {PREFIX} on Bluefin release records only.")
    proposal = {"body": body, "evidence_refs": ["frozen-replay-input"]}
    results["seed_source"] = str(seed_artifact) if seed_artifact else "manually supplied"
    results["seed"] = proposal["body"]
    results["strategies"] = {}
    try:
        approved = final_gate(body)
        results["strategies"]["prime_gate_only"] = {
            "prime_gate_passed": approved, **future_score(body if approved else ""),
        }
    except RuntimeError as error:
        results["strategies"]["prime_gate_only"] = {"error": str(error)}
    _write(receipt, results)
    for strategy in ("fixed", "dynamic", "hybrid"):
        work = receipt.parent / strategy
        config = {
            "mode": "active", "benchmark_strategy": strategy, "suite_version": "bluefin-replay-v1",
            "repeats": repeats, "generations": 1,
            "development_tasks": DEVELOPMENT, "promotion_tasks": PROMOTION,
            "development_templates": [{
                "task_id": "template-bluefin", "match_terms": ["bluefin"],
                "instructions": "Write a Bluefin release record for {input}. Output just the record.",
                "cases": [
                    {"id": "delay", "input": "release B24, which was delayed", "expected": f"{PREFIX} DEFER B24"},
                    {"id": "close", "input": "release B25, which completed", "expected": f"{PREFIX} CLOSE B25"},
                ],
            }],
        }
        try:
            refiner = wrap_prime_generator(lambda *_: proposal, evaluate, FINAL_VALIDATION,
                                         config, work, "bluefin")
            finalist = refiner([{"experience_id": "frozen-replay-input"}], None)
            approved = finalist is not None and final_gate(finalist["body"])
            results["strategies"][strategy] = {
                "finalist": finalist, "prime_gate_passed": approved,
                **future_score(finalist["body"] if approved else ""),
            }
        except RuntimeError as error:
            results["strategies"][strategy] = {"error": str(error)}
        _write(receipt, results)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--mode", choices=("native", "disabled", "off", "active", "shadow", "replay"),
                        required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--curriculum", choices=("examples", "contrast"), default="examples")
    parser.add_argument("--seed-artifact", type=Path, help="freeze this proposal body for strategy replay")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    if args.seed_artifact and (args.mode != "replay" or not args.seed_artifact.is_file()):
        parser.error("--seed-artifact requires an existing file and --mode replay")
    if args.mode not in {"native", "disabled", "replay"} and not (
        Path.cwd() / "memd" / "clients" / "python" / "prime_integration.py"
    ).is_file():
        parser.error("run from the patched Team A checkout")
    from hermes_cli import auth
    from hermes_cli.runtime_provider import resolve_runtime_provider

    provider, model = configured_route()
    if (provider, model) != ("openai-codex", "gpt-6-luna"):
        parser.error("configure the required openai-codex / gpt-6-luna route before running")
    runtime = resolve_runtime_provider(requested=provider, target_model=model)
    if runtime.get("provider") != provider or not runtime.get("api_key"):
        parser.error("the configured Hermes Codex sign-in did not resolve")
    args.out.mkdir(parents=True)
    home = args.out.resolve() / "home"
    samples = CONTRAST_TRAINING if args.curriculum == "contrast" else TRAINING
    _prepare_home(home, provider, model, args.mode, args.repeats, len(samples))
    # The selected access token stays in memory. Evaluation state uses a fresh
    # profile, and refresh credentials stay in the signed-in profile.
    with patch.dict(os.environ, {"HERMES_HOME": str(home)}), patch.object(
        auth, "_read_codex_tokens", return_value={"tokens": {"access_token": runtime["api_key"]}},
    ):
        _run(home, runtime, model, args.mode, args.repeats, args.out.resolve() / "result.json",
             args.curriculum, args.seed_artifact)


if __name__ == "__main__":
    main()
