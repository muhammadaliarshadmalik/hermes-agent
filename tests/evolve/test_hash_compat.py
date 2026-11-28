"""Hash compatibility between B2's evolve.versioning and B1's bench.runner.executor.

Both sides must produce byte-identical ``sha256:<hex>`` values for the same directory, because
B1 records ``candidate_hash`` in summary.json and B2 records ``artifact_hash`` in the lineage.

Golden vectors are pinned here so a change on either side is caught. B1 can add the same
vectors to his tests. The comparison against bench is skipped if bench is not importable.

Run from the repo root:
    python -m uv run pytest tests/evolve/test_hash_compat.py -v
"""

from pathlib import Path

import pytest

from evolve.versioning import hash_directory

BUNDLE = (
    b'{"candidate_id":"candidate-000","parent_id":null,'
    b'"description":"baseline","policy_file":"policy.md"}\n'
)
POLICY = b"Inspect the tests before editing.\n"

GOLDEN = {
    "baseline": (
        {"bundle.json": BUNDLE, "policy.md": POLICY},
        "sha256:fbf04f53172ad2a58663114fa4ef92998d5f9d3b64b069e3c9c5c13f1050ea33",
    ),
    "baseline_with_windows_line_endings": (
        {"bundle.json": BUNDLE, "policy.md": POLICY.replace(b"\n", b"\r\n")},
        "sha256:fbf04f53172ad2a58663114fa4ef92998d5f9d3b64b069e3c9c5c13f1050ea33",
    ),
    "nested_and_empty_text_files": (
        {"a.txt": b"x", "sub/b.md": b"y\n", "empty.json": b""},
        "sha256:73c002743336b616833d0c20f29380527fe2bf58f9393c1c2bb5d045f2b55a22",
    ),
    "non_text_file_keeps_crlf": (
        {"data.bin": b"a\r\nb"},
        "sha256:922345678822af9080af2b2013ae805548b1841e6bd7b832ede0d91444b09681",
    ),
}


def build(root: Path, files: dict[str, bytes]) -> Path:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return root


@pytest.mark.parametrize("name", sorted(GOLDEN))
def test_evolve_hash_matches_the_golden_vector(tmp_path, name):
    files, expected = GOLDEN[name]
    assert hash_directory(build(tmp_path / "c", files)) == expected


@pytest.mark.parametrize("name", sorted(GOLDEN))
def test_bench_hash_matches_the_golden_vector(tmp_path, name):
    executor = pytest.importorskip("bench.runner.executor")
    files, expected = GOLDEN[name]
    assert executor.hash_directory(build(tmp_path / "c", files)) == expected


def test_bench_and_evolve_agree_on_the_repo_candidate_000(tmp_path):
    executor = pytest.importorskip("bench.runner.executor")
    candidate = Path(__file__).resolve().parents[2] / "evolve" / "artifacts" / "candidate-000"
    if not candidate.is_dir():
        pytest.skip("evolve/artifacts/candidate-000 does not exist yet")
    assert executor.hash_directory(candidate) == hash_directory(candidate)