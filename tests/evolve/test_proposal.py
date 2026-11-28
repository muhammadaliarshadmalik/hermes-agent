"""Proposal parsing, scope, size, change and duplicate guards."""
import json

from evolve.proposal import (
    Proposal,
    ProposalRules,
    changed_line_count,
    check_proposal,
    parse_proposal,
    primary_reason,
    train_task_ids_from_manifest,
)


def test_parse_requires_exact_two_string_fields():
    proposal = parse_proposal(json.dumps({"policy": "- A\n", "description": "Add A"}))
    assert proposal.policy_text == "- A\n"
    assert proposal.description == "Add A"


def test_parse_rejects_extra_keys_and_wrong_types():
    for text in ('not json', '{"policy":"x","description":"d","tool":"shell"}',
                 '{"policy":4,"description":"d"}'):
        try:
            parse_proposal(text)
        except ValueError:
            pass
        else:
            raise AssertionError(f"accepted invalid proposal: {text}")


def test_replacement_counts_as_two_changed_lines():
    assert changed_line_count("- old\n", "- new\n") == 2


def test_task_ids_are_loaded_from_train_manifest_only():
    ids = train_task_ids_from_manifest()
    assert "train-008-semver-sorter" in ids
    assert all(not task_id.startswith("heldout-") for task_id in ids)
    assert ProposalRules().task_ids == ids


def test_forbidden_terms_and_train_task_ids_are_scope_violations():
    rules = ProposalRules(task_ids=frozenset({"train-001-example"}))
    forbidden = check_proposal(
        Proposal("- Mention train-001-example\n", "change"), "- Old\n", rules
    )
    heldout = check_proposal(
        Proposal("- Review held-out data\n", "change"), "- Old\n", rules
    )
    assert primary_reason(forbidden) == "rejected_scope_violation"
    assert primary_reason(heldout) == "rejected_scope_violation"


def test_size_changed_lines_description_and_duplicate_rules():
    rules = ProposalRules(max_policy_bytes=8, max_changed_lines=0)
    violations = check_proposal(Proposal("- A much longer policy\n", ""), "- Old\n", rules)
    assert {item.code for item in violations} == {"invalid"}
    duplicate = check_proposal(Proposal("- Same\n", "same"), "- Same\n", ProposalRules())
    assert primary_reason(duplicate) == "rejected_duplicate"
