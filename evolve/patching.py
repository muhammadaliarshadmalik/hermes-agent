"""Unified-diff creation and application for policy text (B2).

The variation agent proposes complete policy text; the system turns that into a stored diff
(``make_unified_diff``). ``apply_unified_diff`` rebuilds text from a parent and a diff, which is
used to verify that a stored diff really reproduces a candidate (``verify_diff``) and to create
a candidate from a patch (``candidate_from_patch``) with the scope guard applied.

All text is first put in canonical form (LF, one trailing newline) by
``evolve.candidate.normalize_policy_text``, so diffs never fight over line endings.

Standard library only.
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path

from evolve.candidate import (
    create_child_candidate,
    normalize_policy_text,
    policy_text,
    validate_candidate,
)
from evolve.guard.scope import (
    ScopeError,
    ScopeRules,
    check_changes,
    check_child_changes,
    check_paths,
    raise_if_violations,
)

HUNK_HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


class PatchError(ValueError):
    """The diff is malformed or does not apply to the given text."""


def _lines(text: str) -> list[str]:
    return normalize_policy_text(text).splitlines()


def _join(lines: list[str]) -> str:
    return "\n".join(lines) + "\n" if lines else ""


def make_unified_diff(old_text: str, new_text: str, name: str = "policy.md") -> str:
    """Return a unified diff from old to new text, or an empty string if they are equal."""
    old, new = _lines(old_text), _lines(new_text)
    if old == new:
        return ""
    diff = difflib.unified_diff(old, new, fromfile=f"a/{name}", tofile=f"b/{name}", lineterm="")
    return "\n".join(diff) + "\n"


def diff_target_paths(diff: str) -> list[str]:
    """Return the file paths named in the ``---`` and ``+++`` headers, without a/ b/ prefixes."""
    paths: list[str] = []
    for line in diff.split("\n"):
        if line.startswith(("--- ", "+++ ")):
            name = line[4:].split("\t")[0].strip()
            if name.startswith(("a/", "b/")):
                name = name[2:]
            if name not in paths:
                paths.append(name)
    return paths


def _parse_hunks(diff: str) -> list[tuple[int, int, list[tuple[str, str]]]]:
    """Return (old_start, old_count, [(kind, text), ...]) for each hunk."""
    lines = diff.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    hunks: list[tuple[int, int, list[tuple[str, str]]]] = []
    headers = 0
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("--- "):
            headers += 1
            if headers > 1:
                raise PatchError("diff touches more than one file")
            i += 2  # skip the matching +++ line
            continue
        match = HUNK_HEADER.match(line)
        if not match:
            if line.strip() == "" or line.startswith(("diff ", "index ")):
                i += 1
                continue
            raise PatchError(f"unexpected line outside a hunk: {line!r}")
        old_start = int(match.group(1))
        old_count = int(match.group(2)) if match.group(2) is not None else 1
        new_count = int(match.group(4)) if match.group(4) is not None else 1
        i += 1
        body: list[tuple[str, str]] = []
        while i < len(lines) and not lines[i].startswith(("@@ ", "--- ")):
            raw = lines[i]
            if raw.startswith("\\"):
                i += 1
                continue
            kind, text = (raw[0], raw[1:]) if raw else (" ", "")
            if kind not in " +-":
                raise PatchError(f"bad hunk line: {raw!r}")
            body.append((kind, text))
            i += 1
        seen_old = sum(1 for kind, _ in body if kind in " -")
        seen_new = sum(1 for kind, _ in body if kind in " +")
        if (seen_old, seen_new) != (old_count, new_count):
            raise PatchError("hunk line counts do not match its header")
        hunks.append((old_start, old_count, body))
    if not hunks:
        raise PatchError("diff contains no hunks")
    return hunks


def apply_unified_diff(old_text: str, diff: str) -> str:
    """Apply a unified diff to text. Context and removed lines must match exactly."""
    old = _lines(old_text)
    result: list[str] = []
    cursor = 0
    for old_start, old_count, body in _parse_hunks(diff):
        position = old_start if old_count == 0 else old_start - 1
        if position < cursor or position > len(old):
            raise PatchError(f"hunk at line {old_start} is out of order or out of range")
        result.extend(old[cursor:position])
        for kind, text in body:
            if kind == "+":
                result.append(text)
                continue
            if position >= len(old) or old[position] != text:
                raise PatchError(f"line {position + 1} does not match the diff")
            if kind == " ":
                result.append(text)
            position += 1
        cursor = position
    result.extend(old[cursor:])
    return _join(result)


def verify_diff(old_text: str, diff: str, expected_new_text: str) -> bool:
    """True if applying the diff to old_text reproduces expected_new_text exactly."""
    try:
        return apply_unified_diff(old_text, diff) == normalize_policy_text(expected_new_text)
    except PatchError:
        return False


def candidate_from_patch(
    artifacts_dir: str | Path,
    parent_id: str,
    diff: str,
    description: str,
    rules: ScopeRules | None = None,
    child_id: str | None = None,
) -> Path:
    """Create a child candidate by applying a diff to its parent's policy text.

    Raises ``ScopeError`` if the diff targets anything but the parent's policy file or the
    result breaks the rules, and ``PatchError`` if the diff does not apply. On any error no
    child folder is left behind.
    """
    rules = rules or ScopeRules()
    root = Path(artifacts_dir)
    parent_dir = root / parent_id
    bundle = validate_candidate(parent_dir, rules.max_bytes)
    policy_file = bundle["policy_file"]

    targets = diff_target_paths(diff)
    if not targets:
        raise PatchError("diff does not name a file")
    raise_if_violations(check_paths(targets, policy_file, rules))

    new_text = apply_unified_diff(policy_text(parent_dir), diff)
    raise_if_violations(check_changes({policy_file: new_text}, policy_file, rules))

    child = create_child_candidate(
        root, parent_id, new_text, description, child_id, max_policy_bytes=rules.max_bytes
    )
    violations = check_child_changes(parent_dir, child, rules)
    if violations:
        _remove(child)
        raise ScopeError(violations)
    return child


def _remove(path: Path) -> None:
    import shutil

    shutil.rmtree(path, ignore_errors=True)