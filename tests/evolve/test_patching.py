"""Tests for evolve.patching (B2): diff creation, application, and candidates from patches.

Run from the repo root:
    python -m uv run pytest tests/evolve/test_patching.py -v
"""

import json
import random
from pathlib import Path

import pytest

from evolve.candidate import normalize_policy_text as norm
from evolve.candidate import policy_text, read_bundle, validate_candidate
from evolve.guard.scope import ScopeError, ScopeRules
from evolve.patching import (
    PatchError,
    apply_unified_diff,
    candidate_from_patch,
    diff_target_paths,
    make_unified_diff,
    verify_diff,
)
from evolve.versioning import hash_directory, unseal_snapshot

OLD = "- Read the task.\n- Make minimal changes.\n- Run the tests.\n"


# --- make_unified_diff -------------------------------------------------------


def test_equal_texts_give_an_empty_diff():
    assert make_unified_diff(OLD, OLD) == ""


def test_texts_differing_only_in_line_endings_give_an_empty_diff():
    assert make_unified_diff(OLD, OLD.replace("\n", "\r\n")) == ""
    assert make_unified_diff("a\nb", "a\nb\n\n") == ""


def test_diff_names_the_policy_file_and_shows_the_change():
    diff = make_unified_diff(OLD, OLD + "- Check edge cases.\n")
    assert diff.startswith("--- a/policy.md\n+++ b/policy.md\n@@")
    assert "+- Check edge cases." in diff
    assert diff.endswith("\n")


def test_diff_file_name_is_configurable():
    assert make_unified_diff("a\n", "b\n", name="rules.md").startswith("--- a/rules.md\n")


# --- apply_unified_diff ------------------------------------------------------


def test_applying_a_diff_reproduces_the_new_text():
    new = "- Read the task.\n- Make small changes.\n- Run the tests.\n- Check edge cases.\n"
    assert apply_unified_diff(OLD, make_unified_diff(OLD, new)) == new


def test_applying_to_and_from_empty_text():
    assert apply_unified_diff("", make_unified_diff("", "a\nb\n")) == "a\nb\n"
    assert apply_unified_diff("a\nb\n", make_unified_diff("a\nb\n", "")) == ""


def test_insertion_at_the_start_middle_and_end():
    base = "1\n2\n3\n4\n5\n6\n7\n8\n9\n10\n"
    for new in ("0\n" + base, base.replace("5\n", "5\nX\n"), base + "11\n"):
        assert apply_unified_diff(base, make_unified_diff(base, new)) == new


def test_deletion_and_replacement():
    base = "a\nb\nc\nd\n"
    for new in ("a\nc\nd\n", "a\nB\nc\nd\n", "d\n"):
        assert apply_unified_diff(base, make_unified_diff(base, new)) == new


def test_several_hunks_far_apart():
    base = "".join(f"line {i}\n" for i in range(1, 41))
    new = base.replace("line 3\n", "line three\n").replace("line 38\n", "line thirty-eight\n")
    diff = make_unified_diff(base, new)
    assert diff.count("@@ -") == 2
    assert apply_unified_diff(base, diff) == new


def test_random_edits_round_trip():
    rng = random.Random(12345)
    words = ["alpha", "beta", "gamma", "delta", "", "epsilon", "- rule", "x y z"]
    for _ in range(300):
        old = [rng.choice(words) for _ in range(rng.randint(0, 12))]
        new = list(old)
        for _ in range(rng.randint(0, 5)):
            action = rng.choice(["insert", "delete", "replace"])
            if action == "insert" or not new:
                new.insert(rng.randint(0, len(new)), rng.choice(words))
            elif action == "delete":
                del new[rng.randrange(len(new))]
            else:
                new[rng.randrange(len(new))] = rng.choice(words)
        old_text = "\n".join(old) + "\n" if old else ""
        new_text = "\n".join(new) + "\n" if new else ""
        diff = make_unified_diff(old_text, new_text)
        if not diff:  # the edits cancelled out: nothing to apply
            assert norm(old_text) == norm(new_text)
            continue
        assert apply_unified_diff(old_text, diff) == norm(new_text)


def test_context_that_does_not_match_is_rejected():
    diff = make_unified_diff(OLD, OLD.replace("minimal", "tiny"))
    with pytest.raises(PatchError):
        apply_unified_diff(OLD.replace("Make", "Do"), diff)


def test_a_diff_applied_to_a_changed_parent_is_rejected():
    diff = make_unified_diff(OLD, OLD + "- Extra.\n")
    with pytest.raises(PatchError):
        apply_unified_diff("something else entirely\n", diff)


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "not a diff\n",
        "--- a/policy.md\n+++ b/policy.md\n",
        "--- a/policy.md\n+++ b/policy.md\n@@ -1,1 +1,2 @@\n a\n",
        "--- a/policy.md\n+++ b/policy.md\n@@ -1,1 +1,1 @@\n?bad\n",
        "--- a/x.md\n+++ b/x.md\n@@ -1 +1 @@\n-a\n+b\n"
        "--- a/y.md\n+++ b/y.md\n@@ -1 +1 @@\n-a\n+b\n",
    ],
)
def test_malformed_diffs_are_rejected(bad):
    with pytest.raises(PatchError):
        apply_unified_diff("a\n", bad)


def test_out_of_order_or_out_of_range_hunks_are_rejected():
    far = "--- a/policy.md\n+++ b/policy.md\n@@ -50,1 +50,1 @@\n-a\n+b\n"
    with pytest.raises(PatchError):
        apply_unified_diff("a\n", far)


def test_blank_context_lines_stripped_of_their_space_still_apply():
    base = "a\n\nb\n"
    diff = make_unified_diff(base, "a\n\nc\n")
    stripped = diff.replace(" \n", "\n")  # editors often strip the lone space of a blank line
    assert stripped != diff
    assert apply_unified_diff(base, stripped) == "a\n\nc\n"


# --- verify_diff and diff_target_paths ----------------------------------------


def test_verify_diff():
    new = OLD + "- More.\n"
    diff = make_unified_diff(OLD, new)
    assert verify_diff(OLD, diff, new)
    assert verify_diff(OLD, diff, new.replace("\n", "\r\n"))
    assert not verify_diff(OLD, diff, OLD)
    assert not verify_diff("different\n", diff, new)


def test_target_paths_are_read_from_the_headers():
    assert diff_target_paths("--- a/policy.md\n+++ b/policy.md\n@@ -1 +1 @@\n") == ["policy.md"]
    assert diff_target_paths("--- a/x.md\t2026-01-01\n+++ b/y.md\n") == ["x.md", "y.md"]
    assert diff_target_paths("--- /dev/null\n+++ b/new.md\n") == ["/dev/null", "new.md"]
    assert diff_target_paths("nothing here") == []


# --- candidate_from_patch -----------------------------------------------------


def make_parent(root: Path, policy: str = OLD) -> Path:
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
def artifacts(tmp_path):
    root = tmp_path / "artifacts"
    root.mkdir()
    make_parent(root)
    yield root
    for entry in root.iterdir():
        unseal_snapshot(entry)


def test_a_valid_patch_creates_a_valid_child(artifacts):
    new = OLD + "- Check edge cases.\n"
    child = candidate_from_patch(artifacts, "candidate-000", make_unified_diff(OLD, new), "edge")
    assert child.name == "candidate-001"
    assert policy_text(child) == new
    bundle = validate_candidate(child)
    assert bundle["parent_id"] == "candidate-000"
    assert read_bundle(child)["description"] == "edge"


def test_creating_from_a_patch_never_changes_the_parent(artifacts):
    before = hash_directory(artifacts / "candidate-000")
    candidate_from_patch(
        artifacts, "candidate-000", make_unified_diff(OLD, OLD + "- Extra.\n"), "x"
    )
    assert hash_directory(artifacts / "candidate-000") == before


def test_a_patch_that_targets_bundle_json_is_refused(artifacts):
    diff = "--- a/bundle.json\n+++ b/bundle.json\n@@ -1 +1 @@\n-{}\n+{\"x\": 1}\n"
    with pytest.raises(ScopeError) as caught:
        candidate_from_patch(artifacts, "candidate-000", diff, "evil")
    assert caught.value.violations[0].code == "protected_file"
    assert sorted(p.name for p in artifacts.iterdir()) == ["candidate-000"]


@pytest.mark.parametrize("target", ["../escape.md", "/etc/passwd", "sub/policy.md", "other.md"])
def test_a_patch_that_targets_another_path_is_refused(artifacts, target):
    diff = f"--- a/{target}\n+++ b/{target}\n@@ -1 +1 @@\n-a\n+b\n"
    with pytest.raises(ScopeError):
        candidate_from_patch(artifacts, "candidate-000", diff, "evil")
    assert sorted(p.name for p in artifacts.iterdir()) == ["candidate-000"]


def test_a_patch_that_makes_the_policy_too_large_is_refused(artifacts):
    new = OLD + "x" * 9000 + "\n"
    with pytest.raises(ScopeError) as caught:
        candidate_from_patch(artifacts, "candidate-000", make_unified_diff(OLD, new), "big")
    assert "too_large" in {v.code for v in caught.value.violations}
    assert sorted(p.name for p in artifacts.iterdir()) == ["candidate-000"]


def test_the_size_limit_follows_the_rules_passed_in(artifacts):
    new = OLD + "y" * 50 + "\n"
    diff = make_unified_diff(OLD, new)
    tight = ScopeRules(max_bytes=100)
    with pytest.raises(ScopeError):
        candidate_from_patch(artifacts, "candidate-000", diff, "d", rules=tight)
    child = candidate_from_patch(
        artifacts, "candidate-000", diff, "d", rules=ScopeRules(max_bytes=200)
    )
    assert child.is_dir()


def test_a_patch_that_does_not_apply_leaves_nothing_behind(artifacts):
    diff = make_unified_diff("other\ntext\n", "other\nnew\n")
    with pytest.raises(PatchError):
        candidate_from_patch(artifacts, "candidate-000", diff, "stale")
    assert sorted(p.name for p in artifacts.iterdir()) == ["candidate-000"]


def test_a_diff_without_a_file_name_is_refused(artifacts):
    with pytest.raises(PatchError):
        candidate_from_patch(artifacts, "candidate-000", "@@ -1 +1 @@\n-a\n+b\n", "no name")


def test_explicit_child_id_and_chained_patches(artifacts):
    first = candidate_from_patch(
        artifacts,
        "candidate-000",
        make_unified_diff(OLD, OLD + "- A.\n"),
        "a",
        child_id="candidate-004",
    )
    assert first.name == "candidate-004"
    second_text = OLD + "- A.\n- B.\n"
    second = candidate_from_patch(
        artifacts, "candidate-004", make_unified_diff(OLD + "- A.\n", second_text), "b"
    )
    assert second.name == "candidate-005"
    assert policy_text(second) == second_text