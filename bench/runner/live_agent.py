"""Live Hermes execution shared by isolated Docker and exploratory local trials."""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from bench.runner.executor import Bundle
from bench.runner.usage import ExecutionUsage
from bench.trajectories.capture import TrajectoryWriter


_TERMINAL_KEYS = (
    "TERMINAL_ENV", "TERMINAL_DOCKER_MOUNT_CWD_TO_WORKSPACE", "TERMINAL_CONTAINER_PERSISTENT",
    "TERMINAL_DOCKER_PERSIST_ACROSS_PROCESSES", "TERMINAL_DOCKER_ORPHAN_REAPER",
    "TERMINAL_DOCKER_NETWORK", "TERMINAL_DOCKER_VOLUMES", "TERMINAL_DOCKER_FORWARD_ENV",
    "TERMINAL_DOCKER_ENV", "TERMINAL_DOCKER_EXTRA_ARGS", "TERMINAL_DOCKER_IMAGE", "DOCKER_CONFIG",
)

_MODE_ENV = {
    "isolated_docker": {
        "TERMINAL_ENV": "docker", "TERMINAL_DOCKER_MOUNT_CWD_TO_WORKSPACE": "true",
    },
    "exploratory_local": {
        "TERMINAL_ENV": "local", "TERMINAL_DOCKER_MOUNT_CWD_TO_WORKSPACE": "false",
    },
}


def _prepare_agent_environment(workspace: Path, mode: str) -> tuple[str, dict[str, str | None]]:
    from hermes_cli.config_defaults import DEFAULT_SANDBOX_IMAGE

    if mode not in _MODE_ENV:
        raise ValueError(f"unknown benchmark execution mode: {mode}")
    previous = {key: os.environ.get(key) for key in _TERMINAL_KEYS}
    isolated_home = tempfile.mkdtemp(prefix="benchhome_")
    os.environ["HERMES_HOME"] = isolated_home
    settings = {
        "TERMINAL_CONTAINER_PERSISTENT": "false",
        "TERMINAL_DOCKER_PERSIST_ACROSS_PROCESSES": "false",
        "TERMINAL_DOCKER_ORPHAN_REAPER": "false",
        "TERMINAL_DOCKER_NETWORK": "false",
        "TERMINAL_DOCKER_VOLUMES": "[]",
        "TERMINAL_DOCKER_FORWARD_ENV": "[]",
        "TERMINAL_DOCKER_ENV": "{}",
        "TERMINAL_DOCKER_EXTRA_ARGS": "[]",
        "TERMINAL_DOCKER_IMAGE": DEFAULT_SANDBOX_IMAGE,
        **_MODE_ENV[mode],
    }
    if mode == "isolated_docker":
        docker_config = Path(isolated_home) / "docker-cli"
        docker_config.mkdir()
        settings["DOCKER_CONFIG"] = str(docker_config)
    for key, value in settings.items():
        os.environ[key] = value
    os.environ["TERMINAL_CWD"] = str(workspace)
    os.chdir(workspace)
    return isolated_home, previous


def _restore_agent_environment(home: str, previous: dict[str, str | None], old_home: str | None,
                               old_cwd: str | None, old_session_key: str | None,
                               process_cwd: Path) -> None:
    if old_session_key is None:
        os.environ.pop("HERMES_SESSION_KEY", None)
    else:
        os.environ["HERMES_SESSION_KEY"] = old_session_key
    os.chdir(process_cwd)
    if old_home is None:
        os.environ.pop("HERMES_HOME", None)
    else:
        os.environ["HERMES_HOME"] = old_home
    if old_cwd is None:
        os.environ.pop("TERMINAL_CWD", None)
    else:
        os.environ["TERMINAL_CWD"] = old_cwd
    for key, value in previous.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    shutil.rmtree(home, ignore_errors=True)


def _agent_kwargs(bundle: Bundle, workspace: Path, mode: str, model: str, provider: str | None,
                  runtime: dict[str, Any] | None, timeout: float, max_steps: int,
                  temperature: float | None) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "model": model, "max_iterations": max_steps, "run_budget_seconds": timeout,
        "quiet_mode": True, "save_trajectories": False,
        "ephemeral_system_prompt": bundle.policy_text,
        "skip_context_files": True, "skip_memory": True, "skip_background_review": True,
        "cwd": str(workspace),
    }
    if mode == "exploratory_local":
        kwargs["enabled_toolsets"] = ["file", "terminal"]
    if provider:
        kwargs["provider"] = provider
    if runtime:
        kwargs.update({key: runtime[key] for key in ("base_url", "api_key", "api_mode") if runtime.get(key)})
    if temperature is not None:
        kwargs["request_overrides"] = {"temperature": temperature}
    return kwargs


def _bind_session(agent: Any, workspace: Path, mode: str) -> tuple[str, str | None]:
    from tools.terminal_tool import (
        get_session_cwd, record_session_cwd, register_task_env_overrides,
    )

    session_id = str(getattr(agent, "session_id", "") or "default")
    old_cwd = get_session_cwd(session_id)
    record_session_cwd(session_id, str(workspace))
    overrides = {"cwd": str(workspace)}
    if mode == "isolated_docker":
        from hermes_cli.config_defaults import DEFAULT_SANDBOX_IMAGE

        overrides.update({"docker_image": DEFAULT_SANDBOX_IMAGE, "sandbox_workspace_only": True})
    register_task_env_overrides(session_id, overrides)
    os.environ["HERMES_SESSION_KEY"] = session_id
    return session_id, old_cwd


def _check_route(agent: Any, model: str, provider: str | None, bundle: Bundle,
                 mode: str, trajectory: TrajectoryWriter) -> None:
    resolved_provider = getattr(agent, "provider", provider)
    resolved_model = getattr(agent, "model", model)
    trajectory.event("resolved_route", provider=resolved_provider, model=resolved_model,
                     execution_mode=mode, policy_sha256=bundle.policy_sha256)
    if (provider and resolved_provider != provider) or resolved_model != model:
        raise RuntimeError("benchmark resolved a route other than the requested provider/model")


def _audit_messages(messages: list[Any], workspace: Path, repo_root: Path,
                    trajectory: TrajectoryWriter) -> dict[str, Any]:
    from bench.runner.exploratory_audit import audit_messages

    audit = audit_messages(messages, workspace, repo_root)
    trajectory.event("exploratory_audit", tool_call_count=audit["tool_call_count"],
                     findings=audit["findings"], audit_complete=False,
                     classification=audit["classification"], limitation=audit["limitation"])
    return audit


def _cleanup_live_agent(agent: Any, session_id: str | None, old_session_cwd: str | None,
                        isolated_home: str, previous_terminal: dict[str, str | None],
                        previous_home: str | None, previous_terminal_cwd: str | None,
                        previous_session: str | None, previous_process_cwd: Path) -> None:
    try:
        if agent is not None:
            agent.close()
    finally:
        try:
            if session_id is not None:
                from tools.terminal_tool import clear_task_env_overrides, record_session_cwd
                from tools.terminal_tool_lifecycle import cleanup_vm

                try:
                    cleanup_vm(session_id, force_remove=True)
                finally:
                    clear_task_env_overrides(session_id)
                    if old_session_cwd is not None:
                        record_session_cwd(session_id, old_session_cwd)
        finally:
            _restore_agent_environment(isolated_home, previous_terminal, previous_home,
                                       previous_terminal_cwd, previous_session, previous_process_cwd)


def run_live_agent(task, bundle: Bundle, workspace: Path, model: str, provider: str | None,
                   timeout: float, max_steps: int, trajectory: TrajectoryWriter,
                   temperature: float | None, execution_mode: str, repo_root: Path) -> dict[str, Any]:
    from agent.ssl_verify import install_truststore

    install_truststore()
    runtime = None
    if provider:
        from hermes_cli.runtime_provider import resolve_runtime_provider

        runtime = resolve_runtime_provider(requested=provider, target_model=model)
    previous_home = os.environ.get("HERMES_HOME")
    previous_terminal_cwd = os.environ.get("TERMINAL_CWD")
    previous_session = os.environ.get("HERMES_SESSION_KEY")
    previous_process_cwd = Path.cwd()
    isolated_home, previous_terminal = _prepare_agent_environment(workspace, execution_mode)
    agent = None
    session_id = None
    old_session_cwd = None
    observer = None
    steps = None
    try:
        from run_agent import AIAgent

        agent = AIAgent(**_agent_kwargs(bundle, workspace, execution_mode, model, provider,
                                        runtime, timeout, max_steps, temperature))
        session_id, old_session_cwd = _bind_session(agent, workspace, execution_mode)
        observer = ExecutionUsage(session_id)
        agent.tool_start_callback = observer.tool_start
        from tools.terminal_tool import check_terminal_requirements, terminal_backend_unavailable_reason

        if not check_terminal_requirements():
            raise RuntimeError(f"{execution_mode} terminal backend unavailable: {terminal_backend_unavailable_reason()}")
        _check_route(agent, model, provider, bundle, execution_mode, trajectory)
        trajectory.event("model_run_started", model=model, provider=provider)
        with observer.capture():
            result = agent.run_conversation(task.prompt)
        steps = result.get("api_calls")
        messages = result.get("messages", [])
        for message in messages:
            trajectory.event("message", message=message)
        audit = _audit_messages(messages, workspace, repo_root, trajectory) if execution_mode == "exploratory_local" else None
        trajectory.event("agent_result", completed=result.get("completed"), api_calls=result.get("api_calls"),
                         final_response=result.get("final_response"))
        tokens = getattr(agent, "session_total_tokens", 0) or (
            getattr(agent, "session_input_tokens", 0) + getattr(agent, "session_output_tokens", 0))
        steps = result.get("api_calls") or getattr(agent, "session_api_calls", 0) or 0
        usage = {"tokens": int(tokens), "steps": int(steps), "api_calls": int(result.get("api_calls") or 0),
                 "_execution": observer.summary(steps)}
        if audit is not None:
            audit["model_api_calls"] = usage["api_calls"]
            usage["_audit"] = audit
        return usage
    finally:
        if observer is not None:
            trajectory.event("execution_usage", **observer.summary(steps))
        _cleanup_live_agent(agent, session_id, old_session_cwd, isolated_home, previous_terminal,
                            previous_home, previous_terminal_cwd, previous_session, previous_process_cwd)
