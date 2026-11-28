# Interfaces Changelog

## score_report.v1 (schema_version: 1) — Frozen

- Added `run_id`, `score` (`[0.0, 1.0]`), `outcome` (`passed|failed|error|timeout`), and `time_seconds`.
- `failure_reason` is nonempty for a non-pass and null for a pass.
- `trajectory_ref` points to a repo-relative POSIX path under `bench/runs/<run_id>/trajectories/`.
- B1 approved this schema on 2026-12-01; B2 approval is still to be recorded.
- Repeated runs use the same `__rN` suffix for reports and trajectories.

Save as `interfaces/CHANGELOG.md`. Records every change to the shared schemas in `interfaces/`.

## Rules

1. A file named `*.v1.schema.json` is **frozen** at the interface freeze (end of week 2). A frozen file is **never edited**.
2. Any change after the freeze becomes a new file (`*.v2.schema.json`), approved by **both** B1 and B2, with an entry below that says what changed and why.
3. Every entry names the PR, the owner, and who approved.
4. Before the freeze, owners may edit their own file, but must record the change here.

## Owners

| File | Owner | Reviewer |
|---|---|---|
| `score_report.v1.schema.json` | B1 | B2 |
| `lineage_record.v1.schema.json` | B2 | B1 |

## Entries

| Date | File | Change | PR | Owner | Approved by |
|---|---|---|---|---|---|
| TODO(B1: date) | `score_report.v1.schema.json` | Initial version, merged to main. Fields: schema_version, run_id, task_id, candidate_id, split, outcome (passed, failed, error, timeout), passed, score, tokens, steps, time_seconds, failure_reason, trajectory_ref. No repeat field: the repeat index is in the report file name (`reports/<task_id>__rN.json`). | #2 | B1 | TODO(B2: date) |
| TODO(B2: date) | `lineage_record.v1.schema.json` | Initial version. README fields plus `schema_version`, `policy_hash`, `score`, `score_split`, `evaluation_status` (completed, crashed, not_evaluated). | TODO | B2 | TODO(B1: date) |

## Freeze record

| Item | Value |
|---|---|
| Freeze date | TODO(B1, B2) |
| `score_report.v1` approved by B2 | TODO |
| `lineage_record.v1` approved by B1 | TODO |

## Agreed conventions that both schemas rely on

- `schema_version` is an integer (1 for v1).
- Directory hash: `sha256:` plus the hex digest over files sorted by relative POSIX path; for each file an 8-byte big-endian path length, the path bytes, an 8-byte big-endian content length, and the content bytes; CRLF converted to LF in `.yaml`, `.yml`, `.md`, `.txt` and `.json` files; symlinks and empty directories rejected. Same value in B1's `candidate_hash` and B2's `artifact_hash`.
- Candidate = a directory holding `bundle.json` and one policy `.md` file only.
- Only train-split scores are stored in the lineage.
