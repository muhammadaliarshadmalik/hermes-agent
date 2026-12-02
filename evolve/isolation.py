"""Runner process isolation helpers for held-out environment protection."""
from __future__ import annotations

import os
import subprocess
import threading
from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

HELDOUT_ENV = "HERMES_BENCH_ALLOW_HELDOUT"
_ENV_LOCK = threading.RLock()


def clean_runner_env(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Copy an environment while removing the held-out gate in any key casing."""
    source = os.environ if env is None else env
    return {key: value for key, value in source.items() if key.casefold() != HELDOUT_ENV.casefold()}


@contextmanager
def sanitized_runner_environment() -> Iterator[None]:
    """Temporarily sanitize the process environment inherited by evaluator subprocesses."""
    with _ENV_LOCK:
        original = dict(os.environ)
        for key in tuple(os.environ):
            if key.casefold() == HELDOUT_ENV.casefold():
                os.environ.pop(key, None)
        try:
            yield
        finally:
            os.environ.clear()
            os.environ.update(original)


def run_runner(
    command: Sequence[str],
    *,
    cwd: str | Path,
    env: Mapping[str, str] | None = None,
    **kwargs: Any,
) -> subprocess.CompletedProcess:
    """Run a runner command without a shell and without the held-out gate."""
    if isinstance(command, (str, bytes)) or not command or any(not isinstance(arg, str) for arg in command):
        raise ValueError("command must be a non-empty sequence of argument strings")
    if kwargs.pop("shell", False):
        raise ValueError("shell execution is prohibited for the evolution runner")
    check = kwargs.pop("check", False)
    return subprocess.run(
        list(command), cwd=Path(cwd), env=clean_runner_env(env), shell=False, check=check, **kwargs
    )
