# Team B decision log

## D2 — Evolving artifact

The candidate artifact is a `policy.yaml` containing instruction rules in each candidate directory. Candidate IDs come from directory names. `candidate-000` is the empty-rules baseline (`schema_version: 1`, `rules: []`). B1's runner accepts a candidate directory and loads it through an isolated per-task `HERMES_HOME`, injecting policy rule text into Hermes instructions without modifying Hermes source.

The proposed limits (30 rules, 400 characters per rule, 8 KB per policy file) remain assumptions pending explicit B1 confirmation.

## V1/V2 — Artifact versioning

Candidate directories are immutable snapshots. `evolve/versioning.py` hashes sorted relative paths and file contents with CRLF normalized to LF for configured text types. Candidate IDs use `candidate-NNN` (at least three digits). Sealing removes write permission as a guard; recorded hashes and `verify_snapshot` provide integrity checks. Verify a snapshot before evaluation.

## Shared ScoreReport contract

B1 is updating `interfaces/score_report.v1.schema.json`. Until that update lands, `MockScorer`'s report shape remains provisional and should be reconciled against the schema before the interface freeze.

## Open decisions

- Confirm policy rule limits and exact YAML validation requirements with B1.
- Decide whether all generated candidate snapshots, including rejected candidates, are committed to Git. The lineage/evaluation evidence should retain candidate hashes.
- Confirm shared model/provider settings and the agreed Hermes baseline commit before official measurements.

## Hermes loading verification

B1 identified `agent/skill_bundles.py` and `hermes_cli/config_home.py` as the loading path. Inspection confirms `agent/skill_bundles.py` reads bundle YAML from `<HERMES_HOME>/skill-bundles/` and uses its `instruction` text when invoking a bundle. `hermes_cli/config_home.py` initializes the supplied home directories and ensures the default `SOUL.md`; it does not itself resolve `HERMES_HOME` or load policy YAML. The runner must stage/inject the candidate policy through its isolated home or other agreed adapter path. B1 should confirm the exact mapping from `policy.yaml` rules into runner instructions.

## Baseline tag and diff

The local baseline tag is `baseline-hermes`, pointing at `d1b46d718ffe675427928eff7e5fff69bcb4519b`. Comparing `baseline-hermes..origin/main` shows only `TEAM_B_README.md` added.

## Scope and patch defaults

The guard and patch API do not name `policy.yaml`; they accept relative paths and configurable extension/size arguments. Their current defaults (`.yaml`, 8192 bytes) are the current B2 policy artifact assumptions, so callers should override them if B1 changes the candidate format or confirms different limits.


# Decision log addendum (paste into docs/team-b/decision_log.md)

Replace or add the entries below. They record B1's latest answers. Keep your own existing edits; this does not replace the whole log. Dates: TODO(B2).

## D2. Evolving artifact (REPLACE)

- **Status:** Decided (locked by B1 and B2).
- **Decision:** a **policy-only artifact**. Each candidate is a directory `evolve/artifacts/candidate-NNN/` containing exactly two files: `bundle.json` (`candidate_id`, `parent_id`, `description`, `policy_file`) and one policy `.md` file (`policy.md`). The variation agent edits only the policy text; `bundle.json` is written by the system.
- **Superseded:** the `policy.yaml` rules-list layout, and B2's proposal of `skill-bundles/<name>.yaml`. B1 rejected the second because it reopens a frozen decision and no task in the suite invokes a bundle. B2 accepts this: bundles apply only when invoked, so they would have no effect on the tasks.
- **Still to verify (V1, V2):** where in B1's merged runner (`bench/runner/`) the policy text is injected into Hermes, and that it changes behavior. Sanity tasks suggested by B1: `train-008-semver-sorter`, `train-012-http-status-summary`.
- **Open:** maximum policy size. B2 proposal: 8192 bytes (`evolve.candidate.DEFAULT_MAX_POLICY_BYTES`), pending B1's confirmation.
- Baseline wording of `candidate-000/policy.md`: TODO(B1, B2).

## D3. ScoreReport contract (REPLACE)

- **Status:** Decided. `interfaces/score_report.v1.schema.json` merged to main (PR #2, squash).
- Fields: `schema_version` (integer 1), `run_id`, `task_id`, `candidate_id`, `split`, `outcome`, `passed`, `score`, `tokens`, `steps`, `time_seconds`, `failure_reason`, `trajectory_ref`. `outcome` is `passed`, `failed`, `error` or `timeout`; `passed` is true only for `passed`; `failure_reason` is a non-empty string for any non-pass and null for a pass. Numeric fields are never null; score is in [0, 1]. `tokens` counts task tokens only (prompt plus completion); learning tokens stay in the lineage. `time_seconds` is wall-clock seconds.
- **Repeats:** one report file per task run at `reports/<task_id>__rN.json`, repeat index in the file name. There is no repeat field, and `score_report.v2` is not needed. B2 parses the file name.

## D4. Runner contract (REPLACE)

- **Status:** Decided (merged to main).
- Invocation: `python -m bench run --candidate <path> --split train|heldout` from the repo root.
- Each task runs in an isolated `HERMES_HOME` (`tempfile.mkdtemp`, set before the agent starts, restored in `finally`, removed with `shutil.rmtree`).
- Outputs: `bench/runs/<run_id>/reports/`, `meta.json`, `summary.json`, trajectories under `trajectories/<task_id>.jsonl`; `--out <dir>` supported; `--repeat N`, `--seed`, `--timeout` supported.
- **Exit codes:** 0 all reports written; 1 at least one task error or timeout, all reports still written, `summary.json.finished_at` present; 2 abort, no reports, no `summary.json`. A run killed midway leaves partial reports and no `summary.json`: **treat as no evidence**.
- Known limitation (B1): on Windows, grandchildren spawned by tools may not be reaped when the agent budget expires.

## D7/D9. Environment (UPDATE)

- Official runs: native Windows, temperature 0.0. Temperature 0.0 is **not** guaranteed byte-identical; the seed is recorded in `summary.json`.
- Baseline tag: `baseline-hermes` -> `d1b46d718ffe675427928eff7e5fff69bcb4519b`. A diff from the baseline to `origin/main` showed only `TEAM_B_README.md`. TODO(B2): record the date the tag was pushed to origin and the old `hermes-baseline-a82f91c` tag deleted; TODO(B1): record that `git rev-parse baseline-hermes` prints the same hash.
- **Model and provider: still unconfirmed on both machines.** TODO(B1, B2): record the exact strings (no keys) and lock them in `bench/config/baseline.json` and `docs/team-b/`.

## D8. Hash location and algorithm (NEW)

- **Status:** Proposed by B2, awaiting B1's reply.
- B1 implemented `bench.runner.executor.hash_directory` with B2's exact byte layout. B2 keeps `evolve.versioning.hash_directory` as well. **Decision:** keep both implementations (neither folder imports the other), and enforce agreement with `tests/evolve/test_hash_compat.py`, which pins four golden vectors and compares the two functions whenever `bench` is importable. B1 may add the same vectors to his tests.
- `summary.json` records `candidate_hash` (agreed format) and `policy_sha256` (legacy). Use `candidate_hash` as `artifact_hash` in the lineage.

## D12/D13. Acceptance rule (UPDATE)

- See `docs/team-b/acceptance_policy.md` (updated). **Accept/reject is B2's; B1 provides measurements only** (confirmed by B1).
- Duplicate detection uses `policy_hash` (hash of the policy text), not the directory hash, because `bundle.json` differs for every candidate.
- A run without `summary.json` is no evidence: rerun once, then record `crashed`.
- B1 flags unstable tasks as `flaky: true` in `summary.json.aggregate.per_task`; these are candidates for the regression-guard exemption list, fixed before evolution starts.

## D5. Lineage fields (UPDATE)

- Draft ready for B1's review: `interfaces/lineage_record.v1.schema.json`. `evaluation_status` is now `completed`, `crashed` or `not_evaluated`. Added `policy_hash`. TODO(B2): record the PR number when pushed.

## D15. Held-out isolation (UPDATE)

- B1's gate: train never reads the held-out manifest or `bench/tasks/heldout.py`; held-out loads lazily only when `split=heldout` and `HERMES_BENCH_ALLOW_HELDOUT == "1"`; a violation exits with code 2.
- B2's part (still to do, week 3): the evolve process must strip `HERMES_BENCH_ALLOW_HELDOUT` from the runner's environment, and the variation agent gets no shell tool and only an allowlisted directory. The env gate protects against accidental runs, not against an agent that can run commands.

## V1/V2 (UPDATE)

- Verified in code: `agent/skill_bundles.py` reads YAML bundles from `<HERMES_HOME>/skill-bundles/` and uses a bundle's `instruction` during invocation; `hermes_cli/config_home.py` initializes a supplied home and ensures a default `SOUL.md` but does not resolve `HERMES_HOME`. Not used by the agreed artifact (policy-only).
- TODO(B2): confirm in `bench/runner/` how `policy.md` reaches the agent.

## New open items

- Maximum policy size (proposal: 8192 bytes). TODO(B1).
- Error attribution (harness, Hermes or candidate). TODO(B1).
- Baseline per-task pass rates, spread and flaky flags. TODO(B1).
- Whether Hermes honors the recorded seed. TODO(B1).


17. Variation agent implementation (REPLACE)
Status: Proposed by B2, implemented and tested on fakes. See docs/team-b/variation_agent_design.md.
Decision: a standalone Python loop calling a model through a ModelClient interface; no tools, no shell, no file access. It returns the complete new policy text plus a one-line description; the system computes the diff.
Open: the real provider and model, and the ModelClient adapter for it. TODO(B1, B2): confirm provider and model strings (no keys).
D18. Stopping rule (REPLACE)
Status: Proposed. Stop at the first of: max_generations (default 5), max_consecutive_rejections (default 3), max_learning_tokens (off by default). The stop reason is returned. TODO(B2): confirm the values before the first real run.
D19. Learning-cost accounting (REPLACE)
Status: Proposed. Every model call, including retries and proposals later rejected, is a ledger entry; a record's learning_tokens is the sum for its candidate; task tokens are never mixed in. Metric: learning tokens per accepted candidate. Hermes' own review loop is an optional comparator, labeled as such.
D12/D13. Acceptance (REPLACE)
Implemented in evolve/acceptance.py; see docs/team-b/acceptance_policy.md (updated).
Agreed with B1: only outcome failed and timeout count against a candidate. Any outcome error (including [hermes] provider problems and [harness] errors) is rerun once, by B2's layer and not by the runner; if any error remains the candidate is recorded as crashed (reason crashed_infrastructure) and is not judged. Timeouts are not rerun and count as failures.
A run with no summary.json is no evidence: redo once, then crashed_incomplete_run, even if no reports exist.
A run with partial: true in summary.json (a --task-id subset) is never used to accept or reject; it is for sanity runs only.
The earlier 20 percent infrastructure cap is retired.
Open: the improvement threshold T and the exemption list need B1's baseline summary.
D4. Runner contract (UPDATE)
Exit codes are final since commit c6141da1fd: 0 = no task error or timeout (tasks may fail); 1 = at least one error or timeout, all reports and summary.json written; 2 = abort (bad arguments, held-out gate, invalid bundle, unknown task id).
--task-id (repeatable, must belong to --split) runs a subset; --mock exists for plumbing tests. summary.json has partial (true only with --task-id) and error_or_timeout (integer count).
Report files: reports/<task_id>__rN.json, repeats numbered from 1; a --repeat 1 run writes reports/<task_id>.json with no suffix (repeat 1). No task id contains __.
Error attribution (commit 809da60de2): failure_reason of an error starts with [hermes], [harness] or [mock].
D7/D8/D9. Environment (UPDATE)
Temperature 0.0 is not enforced and there is no seed control: AIAgent has no seed or temperature parameter, so --seed only affects --mock. B1 will test request_overrides on the first live run and add temperature to summary.json afterwards. Runs are not reproducible, so the number of repeats R is sized from the measured baseline spread.
No model is configured yet, on either machine, and nothing live has run. This blocks the injection check, the sanity run, the baseline and every evolution run. TODO(B2, B1): record the provider and model once chosen, and who has access.
Windows orphan processes: not handled; a leftover process can only add CPU noise (extra timeouts). B1 will check for orphans after the first live run.
Policy size: the runner enforces only a 64 KB backstop; B2's guard keeps 8192 bytes. Confirmed.
Baseline tag and merge: B1 says main deleted candidate-000/policy.yaml and skills/; keep the deletion if git reports a modify/delete conflict.
D15. Held-out isolation, B2's part (UPDATE)
Implemented: the agent has no tools and sees only train feedback (HeldoutLeak otherwise); clean_runner_env() strips HERMES_BENCH_ALLOW_HELDOUT in any letter case; the lineage store refuses non-train scores; decide refuses non-train results.
Reminder: the environment variable guards against accidents, not against an agent that can run commands.
D24. Policy text normalization (NEW)
Policy text is stored, hashed and diffed in one canonical form: LF line endings and exactly one trailing newline (empty text stays empty). Texts differing only in line endings or trailing newlines are duplicates. policy_hash is B2's own value; it is not B1's legacy policy_sha256.
D25. Candidate ids (NEW)
An id is allocated for every proposal, so lineage ids are unique even when a proposal is rejected before a folder exists. Gaps in the folder numbering are expected.
V1/V2. Verify B1's injection (STATUS: ON HOLD)
Verify where policy.md reaches the agent and that it changes behavior. On hold until candidate-001 exists (baseline plus one added rule, made with python -m evolve.make_candidate), a model is configured, and B1 has run the sanity tasks (train-008-semver-sorter, train-012-http-status-summary, using --task-id; a --mock run only tests the file formats). TODO(B2): resume when both are true.
Still open
Real model provider and ModelClient; real evaluator for python -m bench; threshold T and exemption list (need B1's baseline); interface freeze; the lineage schema PR number; the schema mismatch diagnostic; model and provider strings.