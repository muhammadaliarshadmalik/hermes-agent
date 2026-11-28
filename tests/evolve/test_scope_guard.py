"""Tests for evolve.guard.scope (B2): what a candidate change may touch.

Run from the repo root:
    python -m uv run pytest tests/evolve/test_scope_guard.py -v
"""

import json
import os
from pathlib import Path

import pytest

from evolve.candidate import create_child_candidate
from evolve.guard.scope import (
    ScopeError,
    ScopeRules,
    check_changes,
    check_child_changes,
    check_paths,
    path_problem,
    raise_if_violations,
)

RULES = ScopeRules()


def codes(violations):
    return sorted(v.code for v in violations)


# --- path_problem ------------------------------------------------------------


@pytest.mark.parametrize("path", ["policy.md", "a.md", "My Policy.md"])
def test_plain_names_are_fine(path):
    assert path_problem(path) is None


@pytest.mark.parametrize(
    "path",
    ["", "/etc/passwd", "../policy.md", "a/../policy.md", "./policy.md", "C:policy.md",
     "C:\\x\\policy.md", "dir\\policy.md", "a//b.md", "bad\x00name.md", "policy.md/"],
)
def test_unsafe_paths_are_flagged(path):
    assert path_problem(path) == "unsafe_path"


def test_nested_paths_are_flagged():
    assert path_problem("sub/policy.md") == "nested_path"


# --- check_paths and check_changes -------------------------------------------


def test_changing_only_the_policy_file_is_allowed():
    assert check_changes({"policy.md": "new text\n"}, "policy.md", RULES) == []


def test_bundle_json_can_never_be_changed_by_the_agent():
    found = check_changes({"bundle.json": "{}"}, "policy.md", RULES)
    assert codes(found) == ["protected_file"]


@pytest.mark.parametrize("name", ["BUNDLE.JSON", "Bundle.Json"])
def test_protection_is_case_insensitive_for_windows(name):
    assert codes(check_paths([name], "policy.md", RULES)) == ["protected_file"]


def test_other_files_are_not_allowed():
    assert codes(check_paths(["notes.md", "run.py"], "policy.md", RULES)) == [
        "not_allowed_file",
        "not_allowed_file",
    ]


def test_a_differently_cased_policy_name_is_not_the_policy_file():
    assert codes(check_paths(["POLICY.MD"], "policy.md", RULES)) == ["not_allowed_file"]


def test_wrong_extension_is_flagged():
    found = check_paths(["policy.txt"], "policy.txt", RULES)
    assert codes(found) == ["extension"]


def test_extension_rules_are_configurable():
    rules = ScopeRules(allowed_extensions=(".md", ".txt"))
    assert check_paths(["policy.txt"], "policy.txt", rules) == []


def test_deleting_the_policy_file_is_flagged():
    assert codes(check_changes({"policy.md": None}, "policy.md", RULES)) == ["deletion"]


def test_size_limit_is_enforced_in_bytes_not_characters():
    at_limit = "x" * 8192
    assert check_changes({"policy.md": at_limit}, "policy.md", RULES) == []
    assert codes(check_changes({"policy.md": at_limit + "x"}, "policy.md", RULES)) == ["too_large"]
    # "é" is two bytes in UTF-8
    assert codes(check_changes({"policy.md": "é" * 4097}, "policy.md", RULES)) == ["too_large"]


def test_size_limit_is_configurable():
    rules = ScopeRules(max_bytes=10)
    assert check_changes({"policy.md": "x" * 10}, "policy.md", rules) == []
    assert codes(check_changes({"policy.md": "x" * 11}, "policy.md", rules)) == ["too_large"]


def test_nul_and_invalid_utf8_are_flagged():
    assert codes(check_changes({"policy.md": "a\x00b"}, "policy.md", RULES)) == ["bad_content"]
    assert codes(check_changes({"policy.md": b"\xff\xfe"}, "policy.md", RULES)) == ["bad_content"]


def test_several_problems_are_all_reported():
    changes = {"policy.md": "x" * 9000, "bundle.json": "{}", "../x.md": "y"}
    assert codes(check_changes(changes, "policy.md", RULES)) == [
        "protected_file",
        "too_large",
        "unsafe_path",
    ]


def test_raise_if_violations():
    raise_if_violations([])
    with pytest.raises(ScopeError) as caught:
        raise_if_violations(check_paths(["bundle.json"], "policy.md", RULES))
    assert caught.value.violations[0].code == "protected_file"
    assert "bundle.json" in str(caught.value)


# --- check_child_changes -----------------------------------------------------


def make_parent(root: Path, policy: str = "old\n") -> Path:
    folder = root / "candidate-000"
    folder.mkdir(parents=True)
    bundle = {
        "candidate_id": "candidate-000",
        "parent_id": None,
        "description": "baseline",
        "policy_file": "policy.md",
    }
    (folder / "bundle.json").write_text(json.dumps(bundle), encoding="utf-8")
    (folder / "policy.md").write_text(policy, encoding="utf-8", newline="")
    return folder


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "artifacts"
    root.mkdir()
    parent = make_parent(root)
    return root, parent


def test_a_legitimate_child_has_no_violations(tree):
    root, parent = tree
    child = create_child_candidate(root, "candidate-000", "new policy\n", "edit")
    assert check_child_changes(parent, child, RULES) == []


def test_an_unchanged_policy_is_not_a_scope_violation(tree):
    root, parent = tree
    child = create_child_candidate(root, "candidate-000", "old\n", "no-op")
    assert check_child_changes(parent, child, RULES) == []


def test_an_extra_file_in_the_child_is_flagged(tree):
    root, parent = tree
    child = create_child_candidate(root, "candidate-000", "new\n", "edit")
    (child / "extra.md").write_text("x", encoding="utf-8")
    assert "tree_changed" in codes(check_child_changes(parent, child, RULES))


def test_a_removed_file_is_flagged(tree):
    root, parent = tree
    child = create_child_candidate(root, "candidate-000", "new\n", "edit")
    (child / "policy.md").unlink()
    assert "tree_changed" in codes(check_child_changes(parent, child, RULES))


def test_changing_the_policy_file_name_in_the_bundle_is_flagged(tree):
    root, parent = tree
    child = create_child_candidate(root, "candidate-000", "new\n", "edit")
    bundle = json.loads((child / "bundle.json").read_text(encoding="utf-8"))
    bundle["policy_file"] = "other.md"
    (child / "bundle.json").write_text(json.dumps(bundle), encoding="utf-8")
    assert "protected_file" in codes(check_child_changes(parent, child, RULES))


def test_adding_a_key_to_the_bundle_is_flagged(tree):
    root, parent = tree
    child = create_child_candidate(root, "candidate-000", "new\n", "edit")
    bundle = json.loads((child / "bundle.json").read_text(encoding="utf-8"))
    bundle["sneaky"] = "x"
    (child / "bundle.json").write_text(json.dumps(bundle), encoding="utf-8")
    assert "protected_file" in codes(check_child_changes(parent, child, RULES))


def test_a_wrong_candidate_or_parent_id_in_the_bundle_is_flagged(tree):
    root, parent = tree
    child = create_child_candidate(root, "candidate-000", "new\n", "edit")
    bundle = json.loads((child / "bundle.json").read_text(encoding="utf-8"))
    bundle["candidate_id"] = "candidate-009"
    bundle["parent_id"] = "candidate-008"
    (child / "bundle.json").write_text(json.dumps(bundle), encoding="utf-8")
    assert codes(check_child_changes(parent, child, RULES)) == ["bad_bundle", "bad_bundle"]


def test_a_broken_bundle_is_flagged(tree):
    root, parent = tree
    child = create_child_candidate(root, "candidate-000", "new\n", "edit")
    (child / "bundle.json").write_text("{not json", encoding="utf-8")
    assert "bad_bundle" in codes(check_child_changes(parent, child, RULES))


def test_an_oversize_child_policy_is_flagged(tree):
    root, parent = tree
    child = create_child_candidate(root, "candidate-000", "new\n", "edit")
    (child / "policy.md").write_text("x" * 9000, encoding="utf-8")
    assert codes(check_child_changes(parent, child, RULES)) == ["too_large"]


def test_symlinks_in_a_child_are_flagged(tree, tmp_path):
    root, parent = tree
    child = create_child_candidate(root, "candidate-000", "new\n", "edit")
    outside = tmp_path / "outside.md"
    outside.write_text("secret", encoding="utf-8")
    try:
        os.symlink(outside, child / "link.md")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available on this system")
    assert codes(check_child_changes(parent, child, RULES)) == ["symlink"]