# AVO learning effectiveness follow-up

This follow-up starts from Team B commit `790c245599`, Team A commit
`9f3d2ac84091e7da11267b1416c1b835b12b355f` with the checked-in compatibility
patch, and original Hermes commit `d1b46d718ffe675427928eff7e5fff69bcb4519b`.
The [original report](procedural_refinement.md) lists the raw receipt paths.
The [final follow-up](procedural_effectiveness_final_followup.md) records
the common publication policy, corrected Bluefin comparison, and
applicability and repair results.

## A. Previous reviews without a proposal

The original A0 and AB1 receipts each record two successful training turns,
two `human_labeled` outcomes of `true`, one attempted Prime review with
both experience IDs, the `global` scope, no proposal, and learning run status
`no_candidate`. Both profiles used the manual trigger and a two-experience
threshold. Their initial and future results were independently recounted
as 3/9 each. The native and disabled controls also scored 3/9 in both phases.

| Arm | Reviewed experience IDs | Objective labels | Review result |
|---|---|---|---|
| A0 | `e6bfaf84a05297f172a13cf9472b129f`, `28a1f4c8f89c9c261b2560527b6f6db4` | success, success | `no_candidate` |
| AB1 | `8cab5c11a0fad44400c72183284a1990`, `9ab1409dfbe06f8ce4a3d68fc65eb162` | success, success | `no_candidate` |

In the patched Team A checkout, `memd/clients/python/prime_integration.py:169`
starts the review. The candidate generator checks the structured
`should_refine` flag at line 184. Lines 189–196 select labeled records in the
configured scope and enforce the minimum. In
`memd/clients/python/prime_learning.py:332–372`, the learner claims the unused
eligible records, saves their IDs, and writes `no_candidate` when its generator
returns `None`. A parse or runtime failure takes the separate failed-run path.
The AB1 receipt has no AVO run directory for this review, consistent with the
Prime generator declining before AVO ran. The structured response payload was
not retained, so the model's rationale is unknown. The flag value is inferred
from the code path and saved state.

Manual reviews call the review function directly. Automatic reviews queue the
same function after an eligible objective label or batch threshold
(`prime_integration.py:283–324`). The default review minimum is three; the
experiment set it to two. There is no requirement for a particular mixture of
outcomes. Both earlier contrast receipts contain one failure and two successes
with the same scope and produce an accepted proposal. That contrast supports
the conservative-review explanation. It does not establish why the model made
its individual decisions. The generation threshold and prompt were preserved.

## B. Implementation and fixture changes

- `evolve/procedural.py` supports bounded, trusted development diagnoses and
  prevents continuation after opening promotion. Use `promote=False` for a
  development checkpoint and `resume=True` in a later process.
- `evolve/prime.py` passes authored development diagnoses through its binary
  evaluator. Promotion diagnoses do not go into training.
- `evolve/loop.py` recovers descriptions from verified earlier candidate
  snapshots on resumption, preserving the existing duplicate and decision checks.
- `bench/tasks/procedural_discrimination.py` adds development-only checks for
  partially applied SQLite migrations and incorrect indexes, Python package
  imports under a colliding module name, and config migration with incorrect
  legacy values or authoritative falsey settings.
- `evolve/discrimination.py` runs the four guidance controls with fresh task
  workspaces. `evolve/prime_experiment.py` accepts a per-strategy replay budget
  and can import objectively labeled, unguided trials for a normal Prime review.
- `evolve/workspace_refinement.py` evaluates a frozen config seed on a
  sparse development ticket, then uses a storage-retention ticket for
  promotion and a sync-interval ticket for the unseen comparison.
- `tests/evolve/test_discrimination.py` exercises the actual validators. The
  procedural tests cover diagnostics, sealed promotion, and process-separated
  lineage continuation.

## Reproduction

```powershell
.venv/Scripts/python.exe -m evolve.discrimination --family sqlite --out evolve/state/new-sqlite-discrimination
.venv/Scripts/python.exe -m evolve.discrimination --family python --out evolve/state/new-python-discrimination
.venv/Scripts/python.exe -m evolve.discrimination --family config --out evolve/state/new-config-discrimination
.venv/Scripts/python.exe -m evolve.workspace_refinement --seed ./recorded-prime-config-body.md --repeats 3 --generations 3 --out evolve/state/new-config-refinement
```

Use the recorded original Bluefin artifact with `evolve.prime_experiment
--mode replay --seed-artifact <candidate-000/procedure.md> --generations 4
--repeats 1 --out <new-directory>` to reproduce the exploratory replay.
Use `--ticket sparse` to reproduce the second calibration. From the
patched Team A checkout, use the original report's PowerShell launcher
with `--mode workspace-review --workspace-receipts <sparse.json>
<explicit.json> --out <new-directory>` to repeat a natural workspace review.
This reads only unguided passing and failing trials and uses the normal
Prime review trigger.
The documented OAuth configuration is required for live runs.
For the restart probe, build the pinned Team A daemon with
`cargo build --locked -p memd --no-default-features` from `memd/`.
Use the same Team A PowerShell launcher with the path to
`evolve/daemon_restart.py` and pass `--binary <memd.exe>
--source-home <combined-contrast-home> --out <new-directory>`.

## C. Controls and development discrimination

The earlier three-repeat end-to-end comparison was verified against the original receipts. It was not rerun on the new workspace families.

| Configuration | Initial passes | Unseen passes | Unseen success | Regressions vs H0 |
|---|---:|---:|---:|---:|
| Original Hermes | 3/9 | 3/9 | 33.3% | 0 |
| Hermes without learning | 3/9 | 3/9 | 33.3% | 0 |
| Prime-only | 3/9 | 3/9 | 33.3% | 0 |
| Prime + AVO | 3/9 | 3/9 | 33.3% | 0 |

Separate live calibration used one trial per guidance condition and ticket.
The written controls are for discrimination only. The workspace validators
run against the resulting script, database, or configuration.

| Family | Ticket | Empty | Basic | Weakened | Complete |
|---|---|---:|---:|---:|---:|
| SQLite | Explicit | 1/1 | 1/1 | 1/1 | 1/1 |
| SQLite | Sparse | 0/1 | 0/1 | 0/1 | 1/1 |
| Python | Explicit | 1/1 | 1/1 | 1/1 | 1/1 |
| Python | Sparse | 1/1 | 1/1 | 1/1 | 1/1 |
| Configuration | Explicit | 1/1 | 1/1 | 1/1 | 1/1 |
| Configuration | Sparse | 0/1 | 0/1 | 0/1 | 0/1 |

SQLite's sparse failures left the wrong index definition. The sparse config
cases failed idempotence or preservation of authoritative settings. Python
remained at the ceiling and sparse config stayed at the floor even with
complete authored guidance. Raw receipts are in `evolve/state/followup-discrimination-*`
and `evolve/state/followup-sparse-*`.

## D. Evolution and promotion

Two additional Prime reviews used only the unguided workspace traces:
one failed sparse run and one passing explicit run per family. Each
trace was recorded as an objectively evaluated experience in an
isolated profile. The normal manual reviewer generated one new proposal
for each scope. Its unrelated control scored 1/1 for both the original
state and the proposal, so neither proposal became active in those review
profiles. The control was used only to exercise natural generation.

| Scope | Proposal ID | Fresh sparse development |
|---|---|---|
| SQLite | `102d121f01b74c0785993ca3b92fa837` | 3/3 |
| Configuration | `87ddbd5cf41f43329dc608d8406d6036` | 1/3, one task failure and one 120-second timeout |

The SQLite body asked the agent to inspect the actual index definition,
repair it only when mismatched, preserve existing values, and rerun
against partial migrations. Its development score left no room for the
predefined improvement gate. The config body protected authoritative
destination keys, including zero, and required validation before write
and byte-preserving failure. Despite that, one run altered invalid
legacy input. The first config trial's timeout coincided with the
execution host pausing. It remains recorded as a timeout.

The exact stored proposals and experience IDs are in
`evolve/state/followup-prime-sqlite-20261208-123352` and
`evolve/state/followup-prime-config-20261208-123352`. The development
receipts are in `evolve/state/followup-prime-dev-*`.

The frozen config experiment used three repeats, three proposals, and a
minimum gain of one passing trial with the existing regression guard.
The prescreen score was 1/3, but the newly sampled candidate-zero baseline
was 3/3. A development improvement was impossible in that formal run.
The earlier exploratory launch with the default full-task gain threshold
was stopped before evolution; its partial artifacts remain separate.

| Configuration artifact | Generation | Parent | Development | Decision and change |
|---|---:|---|---:|---|
| `candidate-000` | 0 | None | 3/3 | Prime original |
| `candidate-001` | 1 | `candidate-000` | 2/3 | Insufficient gain. Compute the converted value before modifying the file. |
| `candidate-002` | 2 | `candidate-000` | 2/3 | Insufficient gain. Add temporary-file atomic replacement. |
| `candidate-003` | 3 | `candidate-000` | 1/3 | Regression. Spell out the authoritative-destination and missing-destination paths. |

Snapshots, patches, and per-trial evidence are under
`evolve/state/followup-config-avo-final-20261208-132356`.
The selected original passed all 3 storage-retention promotion trials;
empty guidance passed 0/3. The workspace runner evaluates the selected
body directly in new Hermes conversations. It does not publish a config
artifact into a live Prime profile.

| Config sync-interval transfer arm | Unseen passes | Success | Change vs unguided |
|---|---:|---:|---:|
| Unguided workspace control | 0/3 | 0% | — |
| Frozen Prime proposal | 3/3 | 100% | +100 pp |
| AVO gate output, identical to Prime proposal | 3/3 | 100% | +100 pp |

All 27 workspace trials completed with zero infrastructure errors and
zero timeouts. The unseen unguided failures were two idempotence failures
and one write to invalid legacy input. Neither guided arm regressed
against the other on those paired trials. The per-arm observed standard
deviation across the three transfer repeats was zero. This is a transfer
pilot on one fixture with three repetitions and identical guided bodies.

The first follow-up replay used the exact naturally generated Bluefin
candidate from the original contrast pilot. Its budget was four proposals
per strategy, with the existing stop after three consecutive rejections.
It used one repeat, with the same sealed promotion and unseen trials for
each arm. Candidates and results are in
`evolve/state/followup-pilot-20261208-122458`.

| Strategy | Generation 0 | Generation 1 | Generation 2 | Generation 3 |
|---|---|---|---|---|
| Fixed | 2/2 baseline | Duplicate | 2/2 tie | 2/2 tie |
| Dynamic | 2/2 baseline | 1/2 regression on the delayed-release template | 2/2 tie | 2/2 tie |
| Hybrid | 4/4 baseline | 4/4 tie | 4/4 tie | 4/4 tie |

All nine attempts had candidate zero as parent. Eight reached development
evaluation, one was rejected as a duplicate, and none replaced the
original. The dynamic regression and seven ties were rejected.

## E–F. Isolated contribution and strategy outcomes

| Frozen artifact | Strategy | Guidance remaining after promotion and final gate | Future passes |
|---|---|---|---:|
| Bluefin | Prime validation only | Original | 3/3 |
| Bluefin | Fixed AVO | Original, 2/2 promotion | 3/3 |
| Bluefin | Dynamic AVO | Original, 2/2 promotion | 3/3 |
| Bluefin | Hybrid AVO | Empty, original failed promotion at 1/2 | 1/3 |

Hybrid selected the same candidate zero in development, but that run
failed the unrelated-case promotion check. Fixed and dynamic kept exactly
the Prime-only guidance. In this one-repeat replay the hybrid result is
consistent with run-to-run variability at promotion. This sample is
insufficient to rank strategies or attribute an improvement to AVO.

A separate replay used three repeats per case and two variations per
strategy, with the same frozen Bluefin seed. All three development
baselines reached the ceiling. After candidate zero won development,
each AVO arm failed the unrelated Larch promotion check on at least
one repeat. The independent Prime-only gate released the original.

| Strategy | Candidates evaluated besides original | Original dev | Variations dev | Promotion original vs empty | Unseen passes |
|---|---:|---:|---|---|---:|
| Prime validation only | 0 | — | — | Prime final gate passed | 8/9 |
| Fixed | 2 | 6/6 | 6/6 tie; 5/6 insufficient gain | 5/6 vs 3/6; rejected | 3/9 |
| Dynamic | 2 | 6/6 | 6/6 tie; 6/6 tie | 4/6 vs 3/6; rejected | 3/9 |
| Hybrid | 2 | 12/12 | 12/12 tie; 11/12 insufficient gain | 5/6 vs 3/6; rejected | 3/9 |

Every variation had candidate zero as parent. Each strategy left empty
guidance active, giving 33.3% unseen success versus 88.9% under the
Prime-only rule (−55.6 percentage points). The all-trials promotion
requirement blocked a useful original because its behavior on the
unrelated task was inconsistent. This replay measures a deployment-gate
effect on a single artifact. It cannot rank the development strategies.
The replay receipt stores aggregate future scores rather than individual
trial outcomes. Raw development and promotion receipts are under
`evolve/state/followup-bluefin-repeated-20261208-132706`.

Across the follow-up work, four new objectively scored experiences fed
two Prime reviews and two natural proposals. Seven live AVO optimizations
used frozen seeds, generating 18 variations. One duplicate was rejected
before scoring and 17 were evaluated. No variation became the parent.
Three runs approved the original at promotion and four declined it.
The workspace approval was a replay gate outcome. Only the earlier
Bluefin activation is used in the live persistence verification.

## G. Persistence

The previously recorded Hermes restart, restored artifact version 1,
future-session retrieval, and rollback were verified against the contrast
receipt and `restart.json`. The new automated test starts separate Python
processes, continues a development checkpoint through two accepted
generations, and opens promotion once. Team A's
`memd/clients/python/prime_integration.py:35` opens
`<HERMES_HOME>/learning/prime.json` for procedural artifacts; Rust daemon
storage is separate. The isolated combined restart test is **VERIFIED**.
The pinned daemon was built with Rust 1.100.1 and locked dependencies
using `-p memd --no-default-features`. Four separate daemon processes used
the same SQLite file in synthetic-embedding mode. The committed Rust
record survived restart. The test closed clients before terminating each
idle daemon. It used the Rust daemon's existing lifecycle and tested
storage durability, with synthetic embeddings for retrieval-independent
verification.

The Python store retained the active global candidate
`451040bc93a747e0ab35c9ef6743e78d/candidate-000`, version 1, with content
SHA-256 `abb1b3a028719b621651f329d06b71f5809f61b46256a8338b93c3bbe612acd3`.
The inactive state survived a restart, and version 1 was restored and
verified after another restart. A fresh Hermes process used that same
version and passed the unseen B72 release task. The receipt and SQLite
file are under `evolve/state/followup-daemon-restart-20261208-133916`.
This confirms that procedural guidance survives in its Python store
while daemon-owned records survive in Rust's SQLite storage.

## Automated regression tests

| Suite | Passed | Failed | Skipped |
|---|---:|---:|---:|
| Team B `tests/evolve bench/tests` | 569 | 0 | 15 |
| Pinned patched Team A Prime store and review E2E | 28 | 0 | 0 |
| Pinned Rust daemon and storage, default embedding features disabled | 35 | 0 | 0 |

Eleven Team B schema checks skipped because the test interpreter lacks
optional `jsonschema`; four symlink checks skipped because the Windows
test host could not create symlinks. The pinned Team A
run covers the ordinary and combined review paths, stale-version
rejection, rollback, and future-session retrieval. The Team B run covers
the three new deterministic validators and the independent-process
promotion checkpoint.

## H. Conclusions and limits

| Question | Finding |
|---|---|
| Does Prime learning function? | **VERIFIED.** The production review generated new SQLite and config proposals from independently scored traces. The older contrast pilot also demonstrated activation and later use. |
| Does evolutionary refinement function? | **VERIFIED.** Live runs evaluated multiple generations, rejected duplicate and regressing attempts, preserved the original parent, and applied a sealed promotion gate. A process-separated test also verified two accepted intermediate generations. |
| Did AVO produce an improved procedural artifact? | **NOT DEMONSTRATED.** The parent remained candidate zero in the follow-up live lineage. |
| Did an improved AVO artifact generalize? | **NOT DEMONSTRATED.** No improved AVO artifact reached promotion. |
| Does the combined system outperform Prime-only or original Hermes? | **NOT DEMONSTRATED.** The verified end-to-end comparison tied. A new four-arm continual-learning comparison across all workspace families was **NOT RUN**. |
| Does guidance survive Hermes and Rust restarts? | **VERIFIED** with the pinned daemon in synthetic-embedding mode. The procedure persisted in the Python store. The independent Rust record persisted in SQLite. |
| Do the data support a general research claim? | **INCONCLUSIVE.** Few artifacts, narrow fixtures, ceiling effects, and stochastic outcomes limit inference. |
| Was a better general policy found? | **NOT DEMONSTRATED.** The general-policy path passed its existing automated regressions. A new live general-policy optimization was **NOT RUN**. |
