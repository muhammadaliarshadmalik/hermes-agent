"""Run one isolated configuration of the controlled procedural-learning experiment."""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import shutil
import statistics
import sys
import tempfile
import time
from contextlib import nullcontext
from importlib.util import find_spec
from pathlib import Path

from bench.runner.usage import ExecutionUsage
from bench.tasks.procedural_continual import INITIAL, TRAINING, UNSEEN

PROVIDER = "openai-codex"
MODEL = "gpt-6-luna"
FAMILY = "python-imports"


def _write(path, value):
    path.write_text(json.dumps(value, indent=2, default=str) + "\n", encoding="utf-8")


def training_trials(repeats):
    """Return independently labeled training cases for each configured repeat."""
    return tuple((case, repeat) for repeat in range(1, repeats + 1) for case in TRAINING)


def _configure(home, args):
    prime = args.configuration in {"A0", "AB1", "AB2"}
    native = args.configuration == "H0" or (args.efficiency_transfer and args.configuration == "B0")
    config = {
        "model": {"provider": PROVIDER, "default": MODEL},
        "auxiliary": {"hermes_memd_learning": {"provider": PROVIDER, "model": MODEL}},
        "memory": {"memory_enabled": native, "user_profile_enabled": native},
    }
    if prime:
        source = args.prime_source or Path(__file__).resolve().parents[1]
        client = source / "memd" / "clients" / "python"
        shutil.copytree(client, home / "plugins" / "hermes-memd", ignore=shutil.ignore_patterns("__pycache__"))
        config["memory"]["provider"] = "hermes-memd"
        _write(home / "memd.json", {"endpoint": args.memd_endpoint, "prompt_context": True})
        config["learning"] = {
            "provider": "prime",
            "prime": {
                "scope": FAMILY, "trigger": "manual", "minimum_experiences": len(TRAINING),
                "refinement": "avo" if args.configuration.startswith("AB") else "none",
                "validation_provider": PROVIDER, "validation_model": MODEL,
                "validation_max_steps": args.max_steps, "validation_timeout": args.timeout,
            },
            "avo": {"enabled": args.configuration.startswith("AB"), "benchmark_mode": args.benchmark_mode,
                    "evaluation_repeats": args.repeat, "max_generations": args.generations},
        }
        if not args.efficiency_transfer:
            from bench.tasks.procedural_promotion import PROMOTION

            config["learning"]["prime"]["validation_tasks"] = [
                {**case.leaf_fixture(FAMILY, "heldout"), "repeat": repeat}
                for repeat in range(1, args.repeat + 1) for case in PROMOTION[FAMILY]
            ]
        else:
            config["learning"]["prime"].update(trigger="disabled", capture=False)
    _write(home / "config.yaml", config)  # JSON is a subset of YAML.


class Experiment:
    def __init__(self, args, home, route):
        self.args = args
        self.home = home
        self.route = route
        self.policy = args.general_policy.read_text(encoding="utf-8") if args.general_policy else ""
        self.prime = args.configuration in {"A0", "AB1", "AB2"}
        self.native = args.configuration == "H0" or (args.efficiency_transfer and args.configuration == "B0")
        self.rows = []

    def _agent(self, *, training):
        from run_agent import AIAgent

        native = training and self.native
        return AIAgent(
            provider=PROVIDER, model=MODEL, **self.route, quiet_mode=True,
            enabled_toolsets=["memory", "skills"] if native else [],
            max_iterations=self.args.max_steps, run_budget_seconds=self.args.timeout,
            skip_context_files=True, skip_memory=not (self.prime or self.native),
            skip_background_review=not native, ephemeral_system_prompt=self.policy,
            save_trajectories=False, cwd=str(self.home),
        )

    def _case(self, case, stage, repeat, command=None):
        prompt = case.leaf_fixture(FAMILY, stage)["instructions"]
        training = stage == "training"
        agent = self._agent(training=training)
        observer = ExecutionUsage(agent.session_id, legacy_log=True) if self.args.efficiency_transfer else None
        if observer is not None:
            agent.tool_start_callback = observer.tool_start
        started = time.monotonic()
        result = {}
        try:
            with observer.capture() if observer else nullcontext():
                result = agent.run_conversation(prompt)
            if (agent.provider, agent.model) != (PROVIDER, MODEL):
                raise RuntimeError("experiment resolved an unexpected provider/model")
            if not result.get("completed") or result.get("failed"):
                raise RuntimeError("agent did not complete the case")
            response = result.get("final_response") or ""
            try:
                answer = json.loads(response)
            except json.JSONDecodeError:
                answer = None
            passed = answer == case.expected
            row = {"stage": stage, "case": case.name, "repeat": repeat, "passed": passed,
                   "response": response, "expected": case.expected, "provider": agent.provider,
                   "model": agent.model, "session_id": agent.session_id}
            if self.prime:
                from memd.clients.python.prime_learning import PrimeLearner
                learner = PrimeLearner(self.home / "learning" / "prime.json")
                row["guidance"] = learner.session_guidance(agent.session_id)
                if training:
                    experiences = learner._read()["experiences"]
                    observed = [item for item in experiences.values() if item["session_id"] == agent.session_id]
                    if len(observed) != 1:
                        raise RuntimeError("expected the Prime turn hook to capture exactly one experience")
                    row["experience_id"] = observed[0]["experience_id"]
                    row["label_result"] = command(f"label {row['experience_id']} {'success' if passed else 'failure'}")
            if training and not self.args.efficiency_transfer:
                # All configurations receive the same objective feedback after scoring.
                feedback = ("The adjudicated decision is " + json.dumps(case.expected)
                            + ". Explain the transferable incident-diagnosis rule. Preserve reusable "
                              "guidance through the normal learning mechanism if it is available.")
                agent.run_conversation(feedback, conversation_history=result.get("messages"))
            self.rows.append(row)
        except RuntimeError as error:
            self.rows.append({"stage": stage, "case": case.name, "repeat": repeat, "error": str(error)})
            if not self.args.efficiency_transfer:
                raise
        finally:
            if observer is not None:
                row = self.rows[-1]
                outcome = "error" if "error" in row else ("passed" if row["passed"] else "failed")
                folder = self.args.out / stage / "usage"
                folder.mkdir(parents=True, exist_ok=True)
                _write(folder / f"{case.name}__r{repeat}.json", {
                    **observer.summary(result.get("api_calls")),
                    "task_id": case.name, "repeat": repeat, "split": "exploratory",
                    "candidate_id": self.args.configuration, "candidate_hash": hashlib.sha256(
                        self.policy.encode("utf-8")).hexdigest(),
                    "provider": agent.provider, "requested_model": MODEL, "resolved_model": agent.model,
                    "time_seconds": time.monotonic() - started, "outcome": outcome,
                    "infrastructure_failure": outcome == "error", "execution_mode": "exploratory_local",
                })
            agent.close()
            _write(self.args.out / "trials.json", self.rows)

    def _review(self, command, provider):
        from agent.subagent_lifecycle import bind_subagent_parent

        parent = self._agent(training=False)
        try:
            if self.args.frozen_from:
                from bench.continual_replay import review_recorded_proposal

                config = json.loads((self.home / "config.yaml").read_text(encoding="utf-8"))
                report = review_recorded_proposal(self.args.frozen_from, self.home, provider, parent, config)
                _write(self.args.out / "review.json", {"frozen_source": str(self.args.frozen_from), "report": report})
                return
            with bind_subagent_parent(parent):
                decision = command("review")
            _write(self.args.out / "review.json", {"decision": decision})
            if str(decision).startswith("Prime learning action failed"):
                raise RuntimeError(decision)
        finally:
            parent.close()

    def run(self):
        command = None
        provider = None
        if self.prime:
            from hermes_cli.plugins import get_plugin_command_handler
            from memd.clients.python.hermes_bridge import endpoint_options
            from memd.clients.python.memory_client import MemdClient
            from plugins.memory import load_memory_provider

            # A run without a reachable daemon cannot measure the combined configuration.
            with MemdClient(**endpoint_options(self.args.memd_endpoint)) as client:
                client.ping()
            provider = load_memory_provider("hermes-memd")
            if provider is None:
                raise RuntimeError("the hermes-memd memory provider did not load")
            command = get_plugin_command_handler("memd-learn")
            if command is None:
                raise RuntimeError("the hermes-memd learning plugin did not load")
        if self.args.resume_active:
            self._resume_active(command)
            return
        if self.args.efficiency_transfer:
            from bench.tasks.efficiency_transfer import TRANSFER

            if self.prime:
                target = self.home / "learning" / "prime.json"
                target.parent.mkdir(exist_ok=True)
                shutil.copyfile(self.args.efficiency_transfer, target)
            else:
                for case in TRAINING:
                    self._case(case, "training", 1)
            for repeat in range(1, self.args.repeat + 1):
                for case in TRANSFER:
                    self._case(case, "unseen", repeat)
            return
        if self.args.discrimination:
            from bench.continual_replay import guidance_audit

            parent = self._agent(training=False)
            try:
                config = json.loads((self.home / "config.yaml").read_text(encoding="utf-8"))
                for row in guidance_audit(self.args.frozen_from, provider, parent, config, self.args.repeat):
                    self.rows.append({"stage": "development", **row})
                    _write(self.args.out / "discrimination.json", self.rows)
            finally:
                parent.close()
            return
        for repeat in range(1, self.args.repeat + 1):
            for case in INITIAL:
                self._case(case, "initial", repeat)
        if self.args.configuration != "B0" and not self.args.frozen_from:
            for case, repeat in training_trials(self.args.repeat):
                self._case(case, "training", repeat, command)
        if self.prime:
            source = self.home / "learning"
            try:
                self._review(command, provider)
            finally:
                if source.is_dir():
                    shutil.copytree(source, self.args.out / "learning", ignore=shutil.ignore_patterns("*.lock"))
            config = json.loads((self.home / "config.yaml").read_text(encoding="utf-8"))
            # Freeze review while keeping the active prompt section readable.
            config["learning"]["prime"]["trigger"] = "disabled"
            config["learning"]["prime"]["capture"] = False
            _write(self.home / "config.yaml", config)
        for repeat in range(1, self.args.repeat + 1):
            for case in UNSEEN:
                self._case(case, "unseen", repeat)

    def _resume_active(self, command):
        from memd.clients.python.prime_learning import PrimeLearner

        target = self.home / "learning" / "prime.json"
        target.parent.mkdir()
        shutil.copyfile(self.args.resume_active / "learning" / "prime.json", target)
        learner = PrimeLearner(target)
        restored = learner.active(FAMILY)
        if restored is None:
            raise ValueError("the recorded run has no active artifact to resume")
        _write(self.args.out / "restored.json", restored)
        config = json.loads((self.home / "config.yaml").read_text(encoding="utf-8"))
        config["learning"]["prime"].update(trigger="disabled", capture=False)
        _write(self.home / "config.yaml", config)
        self._case(UNSEEN[0], "unseen", 1)
        if self.rows[-1]["guidance"]["artifact"]["version"] != restored["version"]:
            raise RuntimeError("a new session did not receive the restored version")
        command("rollback off")
        self._case(UNSEEN[0], "unseen", 2)
        if self.rows[-1]["guidance"]["artifact"] is not None:
            raise RuntimeError("a new session received guidance after rollback off")
        command(f"rollback {restored['version']}")
        self._case(UNSEEN[0], "unseen", 3)
        if self.rows[-1]["guidance"]["artifact"]["version"] != restored["version"]:
            raise RuntimeError("a new session did not receive the reactivated version")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--configuration", required=True, choices=("H0", "H1", "A0", "B0", "AB1", "AB2"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--original", type=Path, help="archive of the pinned, unmodified Hermes source")
    parser.add_argument("--prime-source", type=Path, help="checkout containing the Prime runtime and plugin")
    parser.add_argument("--general-policy", type=Path, help="accepted AVO general policy")
    parser.add_argument("--memd-endpoint", help="local daemon endpoint for Prime configurations")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--generations", type=int, default=2)
    parser.add_argument("--max-steps", type=int, default=10)
    parser.add_argument("--timeout", type=float, default=90)
    parser.add_argument("--benchmark-mode", choices=("fixed", "dynamic", "hybrid"), default="fixed")
    reuse = parser.add_mutually_exclusive_group()
    reuse.add_argument("--frozen-from", type=Path, help="replay the original Prime proposal from a prior live output")
    reuse.add_argument("--resume-active", type=Path, help="verify a prior live output's activation and rollback")
    reuse.add_argument("--efficiency-transfer", type=Path,
                       help="run non-isolated fresh cases with a frozen Prime store or a native control")
    parser.add_argument("--discrimination", action="store_true", help="evaluate fixed cases with four guidance controls")
    args = parser.parse_args(argv)
    if args.configuration in {"H0", "H1", "B0"}:
        if not args.original or not (args.original / "run_agent.py").is_file():
            parser.error("original Hermes configurations require --original")
        sys.path.insert(0, str(args.original.resolve()))
    if args.configuration in {"A0", "AB1", "AB2"} and not args.memd_endpoint:
        parser.error("Prime configurations require --memd-endpoint")
    if args.prime_source:
        args.prime_source = args.prime_source.resolve()
        if not (args.prime_source / "run_agent.py").is_file() or not args.memd_endpoint:
            parser.error("--prime-source requires an archived Prime checkout and local daemon")
        sys.path.insert(0, str(args.prime_source))
    if args.frozen_from and args.configuration not in {"A0", "AB1"}:
        parser.error("--frozen-from is for the A0 and AB1 strategy comparison")
    if args.resume_active and args.configuration not in {"A0", "AB1"}:
        parser.error("--resume-active requires an A0 or AB1 run")
    if args.discrimination and not args.frozen_from:
        parser.error("--discrimination requires --frozen-from")
    if args.efficiency_transfer and args.configuration in {"A0", "AB1", "AB2"} and not args.efficiency_transfer.is_file():
        parser.error("Prime efficiency transfer requires a frozen prime.json")
    if not args.efficiency_transfer and (args.configuration in {"B0", "AB2"}) != bool(args.general_policy):
        parser.error("B0 and AB2 require an accepted --general-policy")
    if min(args.repeat, args.generations, args.max_steps, args.timeout) <= 0:
        parser.error("experiment limits must be positive")
    source = args.original.resolve() if args.configuration in {"H0", "H1", "B0"} else args.prime_source
    runtime_files = {name: find_spec(name).origin for name in ("run_agent", "hermes_cli.runtime_provider")}
    if source and any(not Path(file).resolve().is_relative_to(source) for file in runtime_files.values()):
        parser.error("the requested runtime checkout did not supply every runtime module")
    args.out = args.out.resolve()
    try:
        args.out.mkdir(parents=True)
    except FileExistsError:
        parser.error("--out must be a new directory so previous evidence cannot be overwritten")
    from agent.ssl_verify import install_truststore
    from bench.runner.executor import load_baseline_config
    from hermes_cli.runtime_provider import resolve_runtime_provider

    install_truststore()
    runtime = resolve_runtime_provider(requested=PROVIDER, target_model=MODEL)
    route = {key: runtime[key] for key in ("api_mode", "api_key", "base_url") if runtime.get(key)}
    logging.basicConfig(filename=args.out / "runtime.log", level=logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    _write(args.out / "experiment.json", {
        "configuration": args.configuration, "provider": PROVIDER, "model": MODEL, "repeat": args.repeat,
        "max_steps": args.max_steps, "timeout": args.timeout, "benchmark_mode": args.benchmark_mode,
        "frozen_from": str(args.frozen_from.resolve()) if args.frozen_from else None,
        "resume_active": str(args.resume_active.resolve()) if args.resume_active else None,
        "discrimination": args.discrimination,
        "efficiency_transfer": str(args.efficiency_transfer.resolve()) if args.efficiency_transfer else None,
        "promotion_eligible": False if args.efficiency_transfer else None,
        "original_commit": load_baseline_config()["pinned_commit"],
        "prime_source": str(args.prime_source) if args.prime_source else None,
        "runtime_files": runtime_files,
        "general_policy_sha256": hashlib.sha256(args.general_policy.read_bytes()).hexdigest() if args.general_policy else None,
    })
    with tempfile.TemporaryDirectory(prefix="hermes-learning-") as profile:
        home = Path(profile)
        _configure(home, args)
        if args.configuration in {"H0", "H1", "B0"} or args.prime_source:
            os.environ["HERMES_HOME"] = str(home)
            scope = nullcontext()
        else:
            from agent.runtime_scope import bind_profile_scope

            # Retain the normal root auth fallback for auxiliary calls.
            scope = bind_profile_scope(home)
        from hermes_constants import pin_process_hermes_home
        pin_process_hermes_home(home)
        experiment = Experiment(args, home, route)
        try:
            with scope:
                experiment.run()
        finally:
            # Windows cannot remove the temporary profile while log handlers hold its files.
            from hermes_logging import release_profile_log_handlers

            release_profile_log_handlers(home)
            logging.shutdown()
            summary = {}
            for stage in ("initial", "unseen"):
                rows = [row for row in experiment.rows if row["stage"] == stage]
                rates = [statistics.mean(row["passed"] for row in rows
                                         if row.get("repeat") == repeat and "passed" in row)
                         for repeat in sorted({row["repeat"] for row in rows if "passed" in row})]
                summary[stage] = {"attempted": len(rows), "passed": sum(row.get("passed", False) for row in rows),
                                  "errors": sum("error" in row for row in rows),
                                  "mean": statistics.mean(rates) if rates else None,
                                  "sample_std": statistics.stdev(rates) if len(rates) > 1 else None}
            _write(args.out / "summary.json", summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
