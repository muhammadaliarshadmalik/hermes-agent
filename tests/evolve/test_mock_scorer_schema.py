"""Check MockScorer output against B1's real interfaces/score_report.v1.schema.json.

This is a DIAGNOSTIC as well as a test. If it fails, the failure message lists exactly which
fields or values differ, so you can paste it to B1 (or fix mock_scorer.py). It is skipped when
the schema file or the ``jsonschema`` package is missing.

Run from the repo root:
    python -m uv run pytest tests/evolve/test_mock_scorer_schema.py -v
"""

import json
from pathlib import Path

import pytest

from evolve.mock_scorer import MockScorer

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "interfaces" / "score_report.v1.schema.json"
FIXTURE = Path(__file__).parent / "fixtures" / "mock_scorer_fixture.json"
CANDIDATES = ("candidate-000", "candidate-001", "candidate-002", "candidate-003")


@pytest.fixture(scope="module")
def schema():
    pytest.importorskip("jsonschema")
    if not SCHEMA.is_file():
        pytest.skip("interfaces/score_report.v1.schema.json is not in the repo yet")
    return json.loads(SCHEMA.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def reports():
    scorer = MockScorer.from_file(FIXTURE, seed=0, allow_heldout=True)
    return [r for c in CANDIDATES for split in ("train", "heldout") for r in scorer.run(c, split)]


def describe(error):
    where = "/".join(str(part) for part in error.absolute_path) or "(whole report)"
    return f"{where}: {error.message}"


def test_key_sets_agree_with_the_schema(schema, reports):
    properties = set(schema.get("properties", {}))
    required = set(schema.get("required", []))
    keys = set(reports[0])
    lines = []
    missing = sorted(required - keys)
    extra = sorted(keys - properties)
    unused = sorted(properties - keys)
    if missing:
        lines.append(f"required by the schema but missing from MockScorer: {missing}")
    if schema.get("additionalProperties") is False and extra:
        lines.append(f"produced by MockScorer but not allowed by the schema: {extra}")
    if unused:
        lines.append(f"defined in the schema but not produced by MockScorer: {unused}")
    assert not lines, "\n".join(lines)


def test_every_mock_report_validates_against_the_schema(schema, reports):
    from jsonschema import validators

    validator = validators.validator_for(schema)(schema)
    problems = sorted({describe(e) for report in reports for e in validator.iter_errors(report)})
    assert not problems, "MockScorer reports differ from the schema:\n- " + "\n- ".join(problems)


def test_the_mock_covers_every_outcome_the_schema_allows(schema, reports):
    allowed = schema.get("properties", {}).get("outcome", {}).get("enum")
    if not allowed:
        pytest.skip("the schema does not list outcome values")
    forbidden = {r["outcome"] for r in reports} - set(allowed)
    assert not forbidden, f"MockScorer emits outcomes the schema forbids: {sorted(forbidden)}"