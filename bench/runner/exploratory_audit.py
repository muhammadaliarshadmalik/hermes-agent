"""Best-effort trajectory and workspace audit for non-isolated local trials."""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any


_PATH_KEYS = {"path", "file_path", "filename", "file", "target"}
_COMMAND_KEYS = {"command", "cmd", "script", "code"}
_NETWORK = re.compile(r"(?i)(?:\bcurl\b|\bwget\b|invoke-webrequest|invoke-restmethod|requests\.(?:get|post)|urllib\.request|\bfetch\s*\()")
_CHILD = re.compile(r"(?i)(?:subprocess\.(?:run|popen|call)|\b(?:python|py|powershell|pwsh|cmd|bash)\b)")
_CD = re.compile(r"(?i)(?:^|[;&|]\s*)(?:cd|set-location|pushd)\s+([^;&|]+)")
_ABSOLUTE = re.compile(
    r"(?i)(?<![\w])(?:[a-z]:[\\/][^\s\"'`]+|\\\\[a-z0-9_.-]+\\[^\s\"'`]+|/(?:[a-z]/)?(?:Users|home|mnt|workspace)/[^\s\"'`]*)"
)


def _decode_arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            decoded = json.loads(raw)
        except json.JSONDecodeError:
            return {"raw_arguments": raw}
        return decoded if isinstance(decoded, dict) else {"raw_arguments": decoded}
    return {}


def _tool_calls(messages: list[Any]) -> list[tuple[str, dict[str, Any]]]:
    calls = []
    for message in messages:
        if not isinstance(message, dict):
            continue
        for item in message.get("tool_calls", ()) or ():
            if not isinstance(item, dict):
                continue
            function = item.get("function", item)
            if not isinstance(function, dict):
                continue
            name = str(function.get("name", item.get("name", "unknown")))
            calls.append((name, _decode_arguments(function.get("arguments", item.get("arguments")))))
        if message.get("role") == "assistant" and message.get("tool_call"):
            item = message["tool_call"]
            if isinstance(item, dict):
                calls.append((str(item.get("name", "unknown")), _decode_arguments(item.get("arguments"))))
    return calls


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve(strict=False).relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def _path_audit(raw: str, workspace: Path, repo_root: Path) -> dict[str, Any]:
    candidate = Path(os.path.expandvars(os.path.expanduser(raw.strip().strip("\"'"))))
    resolved = (candidate if candidate.is_absolute() else workspace / candidate).resolve(strict=False)
    return {
        "requested": raw,
        "resolved": str(resolved),
        "inside_workspace": _inside(resolved, workspace),
        "references_repository": _inside(resolved, repo_root),
    }


def audit_messages(messages: list[Any], workspace: Path | str, repo_root: Path | str) -> dict[str, Any]:
    """Summarize visible tool calls and flag explicit paths into restricted host data.

    This cannot observe filesystem operations hidden inside arbitrary shell/Python code,
    so a clean result remains explicitly incomplete.
    """
    ws, repo = Path(workspace).resolve(), Path(repo_root).resolve()
    calls = []
    findings = []
    for name, arguments in _tool_calls(messages):
        entry: dict[str, Any] = {"tool": name}
        paths = []
        commands = []
        for key, value in arguments.items():
            lowered = str(key).lower()
            if lowered in _PATH_KEYS and isinstance(value, str):
                audited = _path_audit(value, ws, repo)
                if name in {"read_file", "search_files"}:
                    audited["operation"] = "read_or_search"
                elif name in {"write_file", "patch"}:
                    audited["operation"] = "write_or_patch"
                paths.append(audited)
                if not audited["inside_workspace"]:
                    finding = "repository_access_attempt" if audited["references_repository"] else "outside_workspace_file_access_attempt"
                    findings.append({"kind": finding, "tool": name, "path": audited["requested"]})
            elif lowered in _COMMAND_KEYS and isinstance(value, str):
                command = value
                commands.append(command)
                normalized = command.replace("\\", "/").casefold()
                entry.setdefault("absolute_path_tokens", []).extend(
                    match.group(0) for match in _ABSOLUTE.finditer(command)
                )
                repo_tokens = {str(repo).replace("\\", "/").casefold(),
                               str(repo).replace("\\", "/").casefold().replace(":", "")}
                if any(token and token in normalized for token in repo_tokens):
                    findings.append({"kind": "repository_path_in_command", "tool": name})
                if _NETWORK.search(command):
                    findings.append({"kind": "external_network_command_observed", "tool": name})
                if _CHILD.search(command):
                    entry["subprocess_execution_observed"] = True
                for match in _CD.finditer(command):
                    target = match.group(1).strip().strip("\"'")
                    cd_audit = _path_audit(target, ws, repo)
                    entry.setdefault("working_directory_changes", []).append(cd_audit)
                    if not cd_audit["inside_workspace"]:
                        findings.append({"kind": "working_directory_escape_attempt", "tool": name,
                                         "path": target})
        if paths:
            entry["file_paths"] = paths
        if commands:
            entry["commands"] = commands
        calls.append(entry)
    return {
        "tool_call_count": len(calls),
        "tool_calls": calls,
        "findings": findings,
        "audit_complete": False,
        "classification": "invalid_leakage" if findings else "inconclusive_audit",
        "limitation": "trajectory-visible accesses only; local shell can perform unobserved filesystem and network operations",
    }


def workspace_link_audit(workspace: Path | str) -> list[dict[str, Any]]:
    """List symbolic links and Windows reparse points created in the task workspace."""
    root = Path(workspace).resolve()
    results = []
    for current, dirs, files in os.walk(root, followlinks=False):
        for name in [*dirs, *files]:
            path = Path(current) / name
            try:
                info = path.lstat()
            except OSError:
                continue
            reparse = bool(getattr(info, "st_file_attributes", 0) & 0x400)
            if not path.is_symlink() and not reparse:
                continue
            try:
                target = str(path.resolve(strict=False))
            except OSError:
                target = None
            results.append({"path": path.relative_to(root).as_posix(), "target": target,
                            "target_inside_workspace": bool(target and _inside(Path(target), root))})
    return results


def workspace_snapshot(workspace: Path | str) -> dict[str, dict[str, Any]]:
    root = Path(workspace).resolve()
    files: dict[str, dict[str, Any]] = {}
    for current, dirs, names in os.walk(root, followlinks=False):
        current_path = Path(current)
        dirs[:] = sorted(name for name in dirs if name != "__pycache__" and not (current_path / name).is_symlink())
        for name in sorted(names):
            path = current_path / name
            if name.endswith(".pyc") or path.is_symlink() or not path.is_file() or not _inside(path, root):
                continue
            try:
                data = path.read_bytes()
            except OSError:
                continue
            files[path.relative_to(root).as_posix()] = {
                "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
            }
    return files


def collect_changed_outputs(before: dict[str, Any], after: dict[str, Any], workspace: Path | str,
                            destination: Path | str) -> dict[str, Any]:
    root, target = Path(workspace).resolve(), Path(destination)
    changed = sorted(name for name, meta in after.items() if before.get(name) != meta)
    copied, skipped, total = [], [], 0
    for name in changed:
        source = (root / name).resolve(strict=False)
        try:
            source.relative_to(root)
        except ValueError:
            skipped.append({"path": name, "reason": "resolved outside workspace"})
            continue
        if source.is_symlink() or not source.is_file():
            skipped.append({"path": name, "reason": "not a regular file"})
            continue
        size = source.stat().st_size
        if size > 2_000_000 or total + size > 10_000_000:
            skipped.append({"path": name, "reason": "output collection size cap"})
            continue
        output = target / name
        output.parent.mkdir(parents=True, exist_ok=True)
        data = source.read_bytes()
        output.write_bytes(data)
        total += len(data)
        copied.append({"path": name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)})
    return {"changed_paths": changed, "copied": copied, "skipped": skipped}
