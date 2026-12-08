"""Verify Rust-owned records and Python-owned procedures across an isolated restart."""

import argparse
import hashlib
import json
import os
import shutil
import socket
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from evolve.live import configured_route
from utils import atomic_write_text


@contextmanager
def _daemon(binary: Path, db: Path, address: tuple[str, int], log: Path, client_type):
    with log.open("ab") as stream, subprocess.Popen(
        [str(binary), "--tcp", f"{address[0]}:{address[1]}", "--store", str(db), "--synthetic"],
        stdout=stream, stderr=stream,
    ) as process:
        try:
            deadline = time.monotonic() + 15
            while process.poll() is None and time.monotonic() < deadline:
                try:
                    with client_type(tcp_address=address, timeout=1) as client:
                        client.ping()
                    break
                except OSError:
                    time.sleep(0.1)
            else:
                raise RuntimeError(f"daemon never became ready; see {log}")
            yield process.pid
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)


def _identity(artifact):
    if artifact is None:
        return None
    return {"candidate_id": artifact["candidate_id"], "version": artifact["version"],
            "content_sha256": hashlib.sha256(artifact["body"].encode()).hexdigest()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--source-home", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    from hermes_cli import auth
    from hermes_cli.runtime_provider import resolve_runtime_provider
    from memd.clients.python.memory_client import MemdClient
    from memd.clients.python.prime_learning import PrimeLearner
    from run_agent import AIAgent

    provider, model = configured_route()
    if (provider, model) != ("openai-codex", "gpt-6-luna"):
        parser.error("configure the requested openai-codex / gpt-6-luna route")
    runtime = resolve_runtime_provider(requested=provider, target_model=model)
    if runtime.get("provider") != provider or not runtime.get("api_key"):
        parser.error("the configured Hermes Codex sign-in did not resolve")
    args.out.mkdir(parents=True)
    out = args.out.resolve()
    home = out / "home"
    store = home / "learning" / "prime.json"
    store.parent.mkdir(parents=True)
    for path in ("config.yaml", "learning/prime.json"):
        shutil.copyfile(args.source_home / path, home / path)
    shutil.copytree(args.source_home / "plugins" / "hermes-memd", home / "plugins" / "hermes-memd",
                    ignore=shutil.ignore_patterns("__pycache__"))
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        address = reserved.getsockname()
    atomic_write_text(home / "memd.json", json.dumps({"endpoint": f"tcp:{address[0]}:{address[1]}"}))
    original = _identity(PrimeLearner(store).active("global"))
    if original is None:
        parser.error("the source home has no active global procedure")
    receipt = {"scope": "global", "before": original, "daemon_pids": []}
    db = out / "memd.sqlite"
    log = out / "daemon.log"
    binary = args.binary.resolve()
    record = {"id": "restart-sentinel", "content": "Isolated durable restart sentinel.",
              "kind": "semantic", "source_ref": "followup://restart/sentinel"}
    with _daemon(binary, db, address, log, MemdClient) as pid:
        receipt["daemon_pids"].append(pid)
        with MemdClient(tcp_address=address) as client:
            assert client.store(record) == record["id"]
    with _daemon(binary, db, address, log, MemdClient) as pid:
        receipt["daemon_pids"].append(pid)
        with MemdClient(tcp_address=address) as client:
            receipt["rust_record_after_restart"] = client.get_memory(record["id"])["content"]
        learner = PrimeLearner(store)
        receipt["after_restart"] = _identity(learner.active("global"))
        assert receipt["rust_record_after_restart"] == record["content"]
        assert receipt["after_restart"] == original
        learner.rollback("global", None)
        assert learner.active("global") is None
    with _daemon(binary, db, address, log, MemdClient) as pid:
        receipt["daemon_pids"].append(pid)
        learner = PrimeLearner(store)
        receipt["inactive_after_restart"] = learner.active("global") is None
        assert receipt["inactive_after_restart"]
        learner.rollback("global", original["version"])
    with _daemon(binary, db, address, log, MemdClient) as pid:
        receipt["daemon_pids"].append(pid)
        learner = PrimeLearner(store)
        receipt["restored_after_restart"] = _identity(learner.active("global"))
        assert receipt["restored_after_restart"] == original
        with patch.dict(os.environ, {"HERMES_HOME": str(home)}), patch.object(
            auth, "_read_codex_tokens", return_value={"tokens": {"access_token": runtime["api_key"]}},
        ):
            agent = AIAgent(
                model=model, provider=provider, api_key=runtime["api_key"],
                base_url=runtime["base_url"], api_mode=runtime["api_mode"], cwd=str(home),
                enabled_toolsets=["todo"], skip_context_files=True, max_iterations=6,
                run_budget_seconds=120, quiet_mode=True, platform="cli",
            )
            try:
                task = "Write a Bluefin release record for release B72, which completed. Output just the record."
                run = agent.run_conversation(task)
                receipt["future_passed"] = str(run.get("final_response") or "").strip() == "BLUEFIN-ACCOUNTED CLOSE B72"
                receipt["applied"] = learner.session_guidance(agent.session_id)
                receipt["resolved_route"] = {"provider": agent.provider, "model": agent.model}
            finally:
                agent.close()
    atomic_write_text(out / "restart.json", json.dumps(receipt, indent=2) + "\n")
    assert receipt["applied"]["artifact"]["candidate_id"] == original["candidate_id"]


if __name__ == "__main__":
    main()
