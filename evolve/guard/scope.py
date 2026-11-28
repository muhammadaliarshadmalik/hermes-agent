"""Scope guard for B2: what a candidate change is allowed to touch.

The artifact is policy-only: a candidate directory holds ``bundle.json`` (written by the
system) and one policy ``.md`` file (the only thing the variation agent may change).

Rules enforced here:
- only the policy file named in bundle.json may change; never bundle.json itself;
- no new files, deletions, nested paths, absolute paths, ``..``, drive letters or backslashes;
- the policy file must be ``.md`` (configurable), at most ``max_bytes`` (default 8192, a B2
  proposal not yet confirmed by B1), valid UTF-8 and free of NUL characters.

Standard library only.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

BUNDLE_FILE = "bundle.json"
# bundle.json keys the system may change when it creates a child candidate.
SYSTEM_BUNDLE_KEYS = ("candidate_id", "parent_id", "description")


@dataclass(frozen=True)
class ScopeRules:
    allowed_extensions: tuple[str, ...] = (".md",)
    max_bytes: int = 8192
    protected_files: tuple[str, ...] = (BUNDLE_FILE,)


@dataclass(frozen=True)
class ScopeViolation:
    code: str
    path: str
    message: str


class ScopeError(ValueError):
    """One or more scope violations. The list is in ``.violations``."""

    def __init__(self, violations: Iterable[ScopeViolation]) -> None:
        self.violations = tuple(violations)
        summary = "; ".join(f"{v.code}: {v.path}: {v.message}" for v in self.violations)
        super().__init__(summary or "scope violation")


def raise_if_violations(violations: Iterable[ScopeViolation]) -> None:
    found = tuple(violations)
    if found:
        raise ScopeError(found)


def path_problem(path: str) -> str | None:
    """Return a problem code if the path is unsafe or nested, else None."""
    if not isinstance(path, str) or not path or "\x00" in path:
        return "unsafe_path"
    if "\\" in path or ":" in path or path.startswith("/"):
        return "unsafe_path"
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return "unsafe_path"
    if len(parts) > 1:
        return "nested_path"
    return None


def _content_bytes(content: str | bytes) -> bytes:
    return content.encode("utf-8") if isinstance(content, str) else content


def check_paths(
    paths: Iterable[str],
    policy_file: str,
    rules: ScopeRules = ScopeRules(),  # noqa: B008 - frozen dataclass, safe as a default
) -> list[ScopeViolation]:
    """Check that every path is the policy file and nothing else."""
    violations = []
    protected = {name.casefold() for name in rules.protected_files}
    for path in paths:
        problem = path_problem(path)
        if problem == "unsafe_path":
            violations.append(ScopeViolation(problem, str(path), "path is not a safe name"))
        elif problem == "nested_path":
            violations.append(ScopeViolation(problem, path, "nested paths are not allowed"))
        elif path.casefold() in protected:
            violations.append(ScopeViolation("protected_file", path, "file is system-controlled"))
        elif path != policy_file:
            violations.append(
                ScopeViolation("not_allowed_file", path, f"only {policy_file} may change")
            )
        elif not path.lower().endswith(tuple(e.lower() for e in rules.allowed_extensions)):
            violations.append(
                ScopeViolation("extension", path, f"allowed extensions: {rules.allowed_extensions}")
            )
    return violations


def check_changes(
    changes: Mapping[str, str | bytes | None],
    policy_file: str,
    rules: ScopeRules = ScopeRules(),  # noqa: B008 - frozen dataclass, safe as a default
) -> list[ScopeViolation]:
    """Check a proposed change set: relative path -> new content (None means delete)."""
    violations = check_paths(changes, policy_file, rules)
    clean = {v.path for v in violations}
    for path, content in changes.items():
        if path in clean:
            continue
        if content is None:
            violations.append(ScopeViolation("deletion", path, "the policy file cannot be deleted"))
            continue
        data = _content_bytes(content)
        if len(data) > rules.max_bytes:
            violations.append(
                ScopeViolation("too_large", path, f"{len(data)} bytes, limit {rules.max_bytes}")
            )
        if b"\x00" in data:
            violations.append(ScopeViolation("bad_content", path, "contains a NUL character"))
            continue
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            violations.append(ScopeViolation("bad_content", path, "not valid UTF-8"))
    return violations


def _list_files(root: Path) -> dict[str, bytes]:
    files = {}
    for dirpath, _dirnames, filenames in os.walk(root, followlinks=False):
        for name in filenames:
            full = Path(dirpath) / name
            files[full.relative_to(root).as_posix()] = full.read_bytes()
    return files


def _load_bundle(data: bytes) -> dict | None:
    try:
        bundle = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return bundle if isinstance(bundle, dict) else None


def check_child_changes(
    parent_dir: str | Path,
    child_dir: str | Path,
    rules: ScopeRules = ScopeRules(),  # noqa: B008 - frozen dataclass, safe as a default
) -> list[ScopeViolation]:
    """Compare a finished child candidate with its parent and report anything out of scope.

    Works no matter how the child was created. Allowed differences: the policy text, and the
    system keys of bundle.json (candidate_id must equal the child folder name, parent_id the
    parent folder name).
    """
    parent, child = Path(parent_dir), Path(child_dir)
    violations = []
    for dirpath, dirnames, filenames in os.walk(child, followlinks=False):
        for name in [*dirnames, *filenames]:
            if (Path(dirpath) / name).is_symlink():
                relative = (Path(dirpath) / name).relative_to(child).as_posix()
                violations.append(ScopeViolation("symlink", relative, "symlinks are not allowed"))
    if violations:
        return violations
    before, after = _list_files(parent), _list_files(child)

    for path in sorted(set(before) ^ set(after)):
        violations.append(
            ScopeViolation("tree_changed", path, "files may not be added or removed")
        )

    parent_bundle = _load_bundle(before.get(BUNDLE_FILE, b""))
    child_bundle = _load_bundle(after.get(BUNDLE_FILE, b""))
    if parent_bundle is None or child_bundle is None:
        violations.append(ScopeViolation("bad_bundle", BUNDLE_FILE, "bundle.json is not valid"))
        return violations

    policy_file = child_bundle.get("policy_file")
    if not isinstance(policy_file, str) or policy_file != parent_bundle.get("policy_file"):
        violations.append(
            ScopeViolation("protected_file", BUNDLE_FILE, "policy_file must not change")
        )
        return violations

    for key in set(parent_bundle) | set(child_bundle):
        if key not in SYSTEM_BUNDLE_KEYS and parent_bundle.get(key) != child_bundle.get(key):
            violations.append(
                ScopeViolation("protected_file", BUNDLE_FILE, f"{key} must not change")
            )
    if child_bundle.get("candidate_id") != child.name:
        violations.append(
            ScopeViolation("bad_bundle", BUNDLE_FILE, "candidate_id does not match the folder")
        )
    if child_bundle.get("parent_id") != parent.name:
        violations.append(
            ScopeViolation("bad_bundle", BUNDLE_FILE, "parent_id does not match the parent folder")
        )

    for path in sorted(set(before) & set(after)):
        if before[path] == after[path] or path == BUNDLE_FILE:
            continue
        if path == policy_file:
            violations.extend(check_changes({path: after[path]}, policy_file, rules))
        else:
            violations.append(ScopeViolation("not_allowed_file", path, "file may not change"))
    return violations