"""Focused tests for the policy-only scope change contract."""

import pytest

from evolve.guard.scope import ScopeError, ScopeRules, check_changes, check_paths, raise_if_violations


def test_accepts_a_valid_policy_markdown_modification():
    assert check_changes({"policy.md": "- Add one clear instruction.\n"}, "policy.md") == []


@pytest.mark.parametrize(
    ("path", "expected_code"),
    [
        ("../policy.md", "unsafe_path"),
        ("C:/outside.md", "unsafe_path"),
        ("nested/policy.md", "nested_path"),
        ("bundle.json", "protected_file"),
    ],
)
def test_rejects_invalid_policy_modification_paths(path, expected_code):
    violations = check_paths([path], "policy.md")
    assert [violation.code for violation in violations] == [expected_code]
    with pytest.raises(ScopeError):
        raise_if_violations(violations)


def test_rejects_a_policy_file_with_the_wrong_extension():
    violations = check_paths(["policy.yaml"], "policy.yaml")
    assert [violation.code for violation in violations] == ["extension"]


def test_rejects_policy_that_exceeds_the_configured_byte_limit():
    rules = ScopeRules(max_bytes=4)
    violations = check_changes({"policy.md": "12345"}, "policy.md", rules)
    assert [violation.code for violation in violations] == ["too_large"]
    with pytest.raises(ScopeError, match="limit 4"):
        raise_if_violations(violations)


def test_rejects_deleting_the_policy_file():
    violations = check_changes({"policy.md": None}, "policy.md")
    assert [violation.code for violation in violations] == ["deletion"]
