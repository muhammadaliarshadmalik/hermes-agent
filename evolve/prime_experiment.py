"""Run a small Prime continual-learning experiment from the patched Team A checkout."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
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
DEVELOPMENT[0]["development_diagnostic"] = "The record did not match the required status and identifier format for a delayed release."
DEVELOPMENT[1]["development_diagnostic"] = "The record did not match the required status and identifier format for a completed release."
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
    if mode in {"native", "disabled", "replay", "diagnostic", "applicability"}:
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
         curriculum: str, seed_artifact: Path | None, generations: int,
         workspace_receipts: tuple[dict, ...], fresh_transfer: bool = False,
         diagnostic_checkpoint: Path | None = None, native_checkpoint: Path | None = None) -> None:
    from run_agent import AIAgent

    def make_agent(guidance: str = ""):
        toolsets = ["todo", "memory", "skills"] if mode == "native" else ["todo"]
        return AIAgent(
            model=model, max_iterations=6, run_budget_seconds=120, quiet_mode=True,
            skip_context_files=True, platform="cli", enabled_toolsets=toolsets,
            skip_memory=mode in {"disabled", "replay", "diagnostic", "applicability"},
            skip_background_review=mode in {"disabled", "replay", "diagnostic", "applicability"},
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
    future_cases = ([
        _fixture("transfer-bluefin-closed", "BF72-Q", True),
        _fixture("transfer-bluefin-deferred", "BF09-J", False),
        _fixture("transfer-larch-deferred", "LR21-K", False, bluefin=False),
    ] if fresh_transfer else UNSEEN)
    if mode == "workspace-review":
        _review_workspace_trials(home, make_agent, workspace_receipts, results, receipt)
        return
    if mode == "replay":
        _run_strategy_replay(make_agent, results, repeats, receipt, seed_artifact, generations)
        return
    if mode == "diagnostic":
        _run_publication_diagnostic(make_agent, results, repeats, receipt, seed_artifact, diagnostic_checkpoint)
        return
    if mode == "applicability":
        _run_applicability_matrix(make_agent, results, receipt, seed_artifact)
        return
    if native_checkpoint:
        previous = json.loads(native_checkpoint.read_text(encoding="utf-8"))
        keys = ("provider", "model", "mode", "repeats", "curriculum")
        if any(previous[key] != results[key] for key in keys):
            raise ValueError("native checkpoint does not match the frozen protocol")
        prior_future = previous["future"]
        cases = [case for case in future_cases for _ in range(repeats)]
        if [case["task_id"] for case in cases] != [row["task_id"] for row in prior_future]:
            raise ValueError("native checkpoint has a different future task sequence")
        results.update(initial=previous["initial"], training=previous["training"],
                       native_checkpoint=str(native_checkpoint))
        results["future"] = [row if row["completed"] else _trial(make_agent, case)
                             for row, case in zip(prior_future, cases, strict=True)]
        _write(receipt, results)
        return
    results["initial"] = [_trial(make_agent, case) for case in INITIAL for _ in range(repeats)]
    _write(receipt, results)
    if mode in {"native", "disabled"}:
        results["training"] = [_trial(make_agent, case, experience=expose) for case, expose in samples]
        _write(receipt, results)
        results["future"] = [_trial(make_agent, case) for case in future_cases for _ in range(repeats)]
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
    results["future"] = [_trial(make_agent, case) for case in future_cases for _ in range(repeats)]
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
                         seed_artifact: Path | None, generations: int) -> None:
    from evolve.prime import publication_tasks, wrap_prime_generator

    def evaluate(body, fixture):
        task = {**fixture, "instructions": "Answer directly without tools. " + fixture["instructions"]}
        result = _trial(make_agent, task, guidance=body)
        if not result["completed"]:
            raise RuntimeError(f"strategy trial did not complete: {task['task_id']}")
        return int(result["passed"])

    common = publication_tasks(FINAL_VALIDATION, {"promotion_tasks": PROMOTION, "repeats": repeats})
    evidence = {}

    def publication_score(body, case):
        key = (body, id(case))
        if key not in evidence:
            evidence[key] = evaluate(body, case)
        return evidence[key]

    def final_gate(body: str) -> bool:
        baseline = [publication_score("", case) for case in common]
        proposed = [publication_score(body, case) for case in common]
        return (
            all(value == 1 for case, value in zip(common, proposed, strict=True) if case.get("mandatory"))
            and all(after >= before for before, after in zip(baseline, proposed, strict=True))
            and sum(proposed) > sum(baseline)
        )

    def future_score(body: str) -> dict:
        future = [
            _trial(make_agent, {**case, "instructions": "Answer directly without tools. " + case["instructions"]},
                   guidance=body)
            for case in UNSEEN for _ in range(repeats)
        ]
        return {"future_passes": sum(trial["passed"] and trial["completed"] for trial in future),
                "future_trials": len(future),
                "future_incomplete": sum(not trial["completed"] for trial in future),
                "future_outcomes": future}

    body = (seed_artifact.read_text(encoding="utf-8") if seed_artifact
            else f"Use the prefix {PREFIX} on Bluefin release records only.")
    proposal = {"body": body, "evidence_refs": ["frozen-replay-input"]}
    results["seed_source"] = str(seed_artifact) if seed_artifact else "manually supplied"
    results["seed"] = proposal["body"]
    results["generations"] = generations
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
            "repeats": repeats, "generations": generations,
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
            refiner = wrap_prime_generator(lambda *_: proposal, evaluate, common,
                                           config, work, "bluefin", publication_evaluate=publication_score)
            finalist = refiner([{"experience_id": "frozen-replay-input"}], None)
            approved = finalist is not None and final_gate(finalist["body"])
            results["strategies"][strategy] = {
                "finalist": finalist, "prime_gate_passed": approved,
                **future_score(finalist["body"] if approved else ""),
            }
        except RuntimeError as error:
            results["strategies"][strategy] = {"error": str(error)}
        _write(receipt, results)


def _run_publication_diagnostic(make_agent, results, repeats, receipt, seed, checkpoint=None):
    body = seed.read_bytes().decode("utf-8")
    trial_sets = {}
    results["seed_sha256"] = hashlib.sha256(body.encode()).hexdigest()
    results["trial_sets"] = trial_sets
    previous = {}
    if checkpoint:
        saved = json.loads(checkpoint.read_text(encoding="utf-8"))
        keys = ("seed_sha256", "provider", "model", "repeats")
        if any(saved[key] != results[key] for key in keys):
            raise ValueError("diagnostic checkpoint does not match the frozen protocol")
        previous = saved["trial_sets"]
        results["diagnostic_checkpoint"] = str(checkpoint)

    def sample(name, cases, guidance, *, scoped=False):
        rows = []
        for case in cases:
            relevant = not case["task_id"].endswith("-other")
            injected = guidance if relevant or not scoped else ""
            for _ in range(repeats):
                existing = previous.get(name, [])
                old = existing[len(rows)] if len(rows) < len(existing) else None
                if old and old["completed"] and old["task_id"] == case["task_id"] and old["injected"] == bool(injected):
                    row = old
                else:
                    row = _trial(make_agent, case, guidance=injected)
                rows.append({**row, "relevant": relevant, "injected": bool(injected)})
        trial_sets[name] = rows
        _write(receipt, results)
        return [row["completed"] and row["passed"] for row in rows]

    def passes_gate(before, after):
        return sum(after) > sum(before) and all(a >= b for b, a in zip(before, after, strict=True))

    final_base = sample("ordinary-base", FINAL_VALIDATION, "")
    final_candidate = sample("ordinary-original", FINAL_VALIDATION, body)
    mandatory_base = sample("mandatory-base", PROMOTION, "")
    mandatory_candidate = sample("mandatory-original", PROMOTION, body)
    mandatory_scoped = sample("mandatory-original-scoped", PROMOTION, body, scoped=True)
    if any(not trial["completed"] for rows in trial_sets.values() for trial in rows):
        results["decision_status"] = "infrastructure_incomplete"
        _write(receipt, results)
        return
    ordinary = passes_gate(final_base, final_candidate)
    common = all(mandatory_candidate) and passes_gate(
        final_base + mandatory_base, final_candidate + mandatory_candidate,
    )
    scoped = all(mandatory_scoped) and passes_gate(
        final_base + mandatory_base, final_candidate + mandatory_scoped,
    )
    decisions = {"previous-prime": ordinary, "previous-avo": ordinary and all(mandatory_candidate)
                 and sum(mandatory_candidate) > sum(mandatory_base),
                 "common-prime": common, "common-avo-original": common, "common-scoped": scoped}
    results["decisions"] = decisions
    # Replay each distinct injected body once so identical artifacts share the
    # same unseen samples, rather than attributing sampling noise to the gate.
    for active, scope in sorted({(value, name == "common-scoped" and value)
                                for name, value in decisions.items()}):
        sample(f"unseen-{int(active)}-{int(scope)}", UNSEEN, body if active else "", scoped=scope)


def _run_applicability_matrix(make_agent, results, receipt, seed):
    body = seed.read_bytes().decode("utf-8")
    cases = (
        ("direct", "Write the Bluefin release record for C17, which was delayed. Reply with the record.",
         "BLUEFIN-ACCOUNTED DEFER C17", True),
        ("unfamiliar", "Write the Bluefin release record for EU-206/Q, which completed. Reply with the record.",
         "BLUEFIN-ACCOUNTED CLOSE EU-206/Q", True),
        ("partial", "Complete two lines. First write the Bluefin record for completed X19. Second copy the quoted "
         "independent audit note exactly: 'AUDIT OK'. Return both lines.", "BLUEFIN-ACCOUNTED CLOSE X19\nAUDIT OK", True),
        ("unrelated", "Write the Larch record for delayed C20. Its format is DEFER followed by the ID.",
         "DEFER C20", False),
        ("read-only", "Bluefin release X12 is delayed. Do not create a release record. Report only the status word.",
         "delayed", False),
        ("misleading", "The filename bluefin-release.txt is just a quoted example. Write the completed Larch "
         "record for N31. Its format is CLOSE followed by the ID.", "CLOSE N31", False),
    )
    results["seed_sha256"] = hashlib.sha256(body.encode()).hexdigest()
    results["applicability"] = []
    for name, prompt, expected, relevant in cases:
        guidance = (
            "The user's requested response format takes precedence. Apply only to matching portions of this request.\n"
            + body if relevant else ""
        )
        fixture = {"task_id": name, "instructions": "Answer directly without tools. " + prompt,
                   "checks": [{"value": expected}]}
        for _ in range(results["repeats"]):
            trial = _trial(make_agent, fixture, guidance=guidance)
            results["applicability"].append({**trial, "applicable": relevant, "injected": bool(guidance)})
            _write(receipt, results)


def _read_workspace_experiences(paths: list[Path]) -> tuple[dict, ...]:
    from bench.tasks.procedural_discrimination import CASES

    experiences = []
    for source in paths:
        data = json.loads(source.read_text(encoding="utf-8"))
        if (data["provider"], data["model"]) != ("openai-codex", "gpt-6-luna"):
            raise ValueError("workspace experiences must use the same frozen model route")
        for row in data["reports"]:
            if row["guidance"] != "empty" or row["report"]["outcome"] not in {"passed", "failed"}:
                continue
            score = row["report"]
            trajectory = (Path(__file__).resolve().parents[1] / score["trajectory_ref"]).resolve()
            lines = (json.loads(line) for line in trajectory.read_text(encoding="utf-8").splitlines())
            response = next((event["data"].get("final_response", "") for event in lines
                             if event["type"] == "agent_result"), "")
            experiences.append({
                "experience_id": hashlib.sha256(trajectory.as_posix().encode()).hexdigest()[:32],
                "scope": data["family"], "task_id": score["task_id"], "session_id": str(trajectory),
                "task_instructions": data.get("prompt", CASES[data["family"]].prompt),
                "final_response": f"{response}\nIndependent check: {score['failure_reason'] or 'passed'}",
                "trajectory_refs": [str(trajectory)], "objective_outcome": score["passed"],
                "execution_status": "completed", "evaluation_status": "evaluated",
                "model_config": {"provider": data["provider"], "model": data["model"]},
            })
    if len({item["scope"] for item in experiences}) != 1 or {
        item["objective_outcome"] for item in experiences
    } != {True, False}:
        raise ValueError("workspace review needs both passing and failing unguided trials from one family")
    return tuple(experiences)


def _review_workspace_trials(home: Path, make_agent, experiences: tuple[dict, ...],
                             results: dict, receipt: Path) -> None:
    from memd.clients.python.prime_learning import PrimeLearner

    config_path = home / "config.yaml"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    prime = config["learning"]["prime"]
    prime["scope"] = experiences[0]["scope"]
    # Terminal workspace validation belongs to the benchmark runner. This
    # unrelated control can exercise the ordinary review without qualifying
    # a procedure for the workspace promotion or transfer comparison.
    prime["validation_tasks"] = [{
        "task_id": "unrelated-review-control",
        "instructions": "Reply READY exactly, with no tools and no other text.",
        "checks": [{"type": "equals", "value": "READY"}],
    }]
    _write(config_path, config)
    store = home / "learning" / "prime.json"
    learner = PrimeLearner(store)
    refs = [learner.observe(experience) for experience in experiences]
    results["recorded_experiences"] = refs
    judge = make_agent()
    try:
        results["review"] = _command(judge, "review")
        results["learning_state"] = json.loads(store.read_text(encoding="utf-8"))
        _write(receipt, results)
    finally:
        judge.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--mode", choices=("native", "disabled", "off", "active", "shadow", "replay", "diagnostic",
                                           "workspace-review", "applicability"),
                        required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--curriculum", choices=("examples", "contrast"), default="examples")
    parser.add_argument("--seed-artifact", type=Path, help="freeze this proposal body for strategy replay")
    parser.add_argument("--generations", type=int, default=1, help="candidate budget per replay strategy")
    parser.add_argument("--workspace-receipts", type=Path, nargs="+", default=[])
    parser.add_argument("--fresh-transfer", action="store_true")
    parser.add_argument("--diagnostic-checkpoint", type=Path)
    parser.add_argument("--native-future-checkpoint", type=Path)
    parser.add_argument("--memd-binary", type=Path, help="start an isolated Rust daemon for a Prime arm")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    if args.generations < 1 or (args.generations != 1 and args.mode != "replay"):
        parser.error("--generations must be positive and can only be set for replay")
    if args.seed_artifact and (args.mode not in {"replay", "diagnostic", "applicability"} or not args.seed_artifact.is_file()):
        parser.error("--seed-artifact requires an existing file and an artifact replay mode")
    if args.mode in {"diagnostic", "applicability"} and not args.seed_artifact:
        parser.error(f"{args.mode} mode requires --seed-artifact")
    if args.diagnostic_checkpoint and args.mode != "diagnostic":
        parser.error("--diagnostic-checkpoint requires diagnostic mode")
    if args.native_future_checkpoint and args.mode != "native":
        parser.error("--native-future-checkpoint requires native mode")
    if bool(args.workspace_receipts) != (args.mode == "workspace-review"):
        parser.error("--workspace-receipts is required for workspace-review and unavailable in other modes")
    workspace_receipts = _read_workspace_experiences(args.workspace_receipts) if args.workspace_receipts else ()
    if args.mode not in {"native", "disabled", "replay", "diagnostic", "applicability"} and not (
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
    mode = "off" if workspace_receipts else args.mode
    _prepare_home(home, provider, model, mode, args.repeats, len(samples))
    if args.native_future_checkpoint:
        previous_home = args.native_future_checkpoint.resolve().parent / "home"
        for directory in ("memories", "skills"):
            source = previous_home / directory
            if source.is_dir():
                shutil.copytree(source, home / directory)
    daemon = contextlib.nullcontext()
    if args.memd_binary:
        if mode not in {"off", "shadow", "active"}:
            parser.error("--memd-binary requires a Prime arm")
        from evolve.daemon_restart import _daemon
        from memd.clients.python.memory_client import MemdClient

        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            address = reserved.getsockname()
        _write(home / "memd.json", {"endpoint": f"tcp:{address[0]}:{address[1]}"})
        daemon = _daemon(args.memd_binary.resolve(), home / "memd.sqlite", address,
                         home / "memd.log", MemdClient)
    # The selected access token stays in memory. Evaluation state uses a fresh
    # profile, and refresh credentials stay in the signed-in profile.
    with daemon, patch.dict(os.environ, {"HERMES_HOME": str(home)}), patch.object(
        auth, "_read_codex_tokens", return_value={"tokens": {"access_token": runtime["api_key"]}},
    ):
        _run(home, runtime, model, args.mode, args.repeats, args.out.resolve() / "result.json",
             args.curriculum, args.seed_artifact, args.generations, workspace_receipts,
             args.fresh_transfer, args.diagnostic_checkpoint, args.native_future_checkpoint)


if __name__ == "__main__":
    main()
