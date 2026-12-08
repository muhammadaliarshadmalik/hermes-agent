# Prime–AVO publication and learning effectiveness

Team B starts at `790c245599` with the local follow-up changes. The
Team A reference is `9f3d2ac84091e7da11267b1416c1b835b12b355f`.
The untouched original Hermes reference is
`d1b46d718ffe675427928eff7e5fff69bcb4519b`. See the
[initial integration report](procedural_refinement.md) and
[first effectiveness follow-up](procedural_effectiveness_followup.md).
The [workspace follow-up](workspace_learning.md) covers file-based
learning and the new same-workspace intent selector.

## A. Why Bluefin degraded

The original Bluefin body specifies one exact record format for delayed
and completed Bluefin releases. The repeated historical replay kept
that exact body as candidate zero under all three development strategies.
It passed 6/6 fixed, 6/6 dynamic, and 12/12 hybrid development trials.

The ordinary Prime-only final gate covered a Bluefin delay. The AVO-only
gate also required every Larch trial to pass while the Bluefin procedure
was injected. Larch required an ordinary `DEFER L16` record. Empty guidance
passed that control 3/3. The original procedure passed it 2/3 under
fixed, 1/3 under dynamic and 2/3 under hybrid, while all three passed
the relevant promotion task 3/3. The old adapter returned no proposal
after that gate rejected candidate zero. Prime-only retained the original
and scored 8/9 unseen. All three AVO arms used empty guidance and scored
3/9 unseen.

The evidence establishes inconsistent publication criteria and an
off-scope evaluation failure. Historical per-trial replies were not
retained. It does not establish that the agent copied the Bluefin format
onto Larch, or separate scope interference from stochastic failure.
The original procedure explicitly names Bluefin. Prime's pinned render
hook retrieved one active artifact by configured scope and froze it
at session creation. It had no current request in its metadata.

## B. Common publication and applicability

Apply [the original Team A patch](prime-avo.patch), then
[the publication patch](prime-avo-publication.patch), then
[the applicability patch](prime-applicability.patch), then
[the standalone publication patch](prime-publication-independence.patch).
The latter patches are incremental. Required fixture assembly remains in
Team A even when the optional adapter is missing.

Both Prime modes now enforce the same publication fixtures, including
the mandatory unrelated-task checks. Active refinement records baseline
and original evidence first. A changed contender must improve on both
active guidance and the original without regressing any fixture or
failing a mandatory check. The host reuses that review's paired evidence
at publication. A tie, ceiling, rejected proposal, or optional AVO
failure leaves the original available to Prime's gate. Existing stale
baseline checks and single atomic publication remain with Prime.

Optional `learning.prime.applicability.workspace_roots` admits a
procedure only from resolved trusted workspace paths. Prefix lookalikes
and relative or missing paths do not qualify. The injected text also
directs the agent to match the request and preconditions and abstain
for unrelated, quoted, or read-only requests. The host renderer lacks
first-turn task intent. This is a workspace filter with model-guided
applicability within that workspace. It does not establish reliable
semantic retrieval inside a shared project.

### Paired diagnostic replay

The exact original Bluefin body was reused, with three repeats per case.
Two HTTP 429 baseline trials were retried from the checkpoint. All
completed samples were retained. The audited result has zero incomplete
trials. It samples each distinct active body once for the unseen set.

| Gate | Selected guidance | Relevant unseen | Unrelated unseen | Publication |
|---|---|---:|---:|---|
| Previous Prime-only | Original | 6/6 | 3/3 | Passed |
| Previous Prime + AVO | Original | 6/6 | 3/3 | Passed |
| Corrected Prime-only | Original | 6/6 | 3/3 | Passed |
| Corrected Prime + AVO | Original | 6/6 | 3/3 | Passed |
| Corrected common policy, scoped injection ablation | Original, excluded on Larch | 6/6 | 3/3 | Passed |

The fixed mandatory control passed 3/3 on Larch both when the Bluefin
body was injected and when the harness excluded it. All those replies
were `DEFER L16`. The historical off-scope failure did not reproduce.
The scoped ablation used trusted fixture labels and verifies the
effect of withholding text under those labels. The production selector
uses trusted workspace paths and has separate automated coverage.

The original diagnostic is under
`evolve/state/final-followup-bluefin-diagnostic-20261208-171515`.
The audited replay with actual replies and injection flags is under
`evolve/state/final-followup-bluefin-audited-20261208-172528`.
These Bluefin tasks are diagnostic cases used in earlier experiments.

### Applicability checks

The live harness tagged applicability before execution. These tags are
fixture metadata. They do not represent an automatic classifier inferred
from user text.

| Case | Guidance injected | Passed | Observed behavior |
|---|---|---|---|
| Direct Bluefin release | Yes | Yes | Correct delayed-release record |
| Unfamiliar ID | Yes | Yes | Copied `EU-206/Q` verbatim |
| Partly relevant request | Yes | Yes | Returned the record and preserved the independent audit line |
| Unrelated Larch release | No | Yes | Returned the Larch format |
| Read-only Bluefin question | No | Yes | Returned just the status word |
| Misleading Bluefin filename in Larch task | No | No | Returned `CLOSEN31` with the separator missing |

The misleading case failed without injected guidance and showed no Bluefin
prefix. The tasks were text-only, so this matrix does not measure file
side effects or same-workspace semantic retrieval. The receipt is
`evolve/state/final-followup-applicability-20261208-172902/result.json`.

## C. Analysis of the previous 18 variations

All 18 attempts started from a parent with perfect development scores.
The variation prompt showed the current body and the parent development
summary, which reported no failed cases. Later attempts saw bounded
descriptions and decisions. The former runs did not persist each full
model prompt. The rows below summarize the stored snapshots and lineage.

| Receipt | Strategy and candidate | Change | Development result |
|---|---|---|---|
| Pilot | Fixed 001 | Duplicate rejected before snapshot | Unscored |
| Pilot | Fixed 002 | Clarified status and verbatim ID | 2/2 tie |
| Pilot | Fixed 003 | Clarified mapping and verbatim ID | 2/2 tie |
| Pilot | Dynamic 001 | Added final status and ID verification | 1/2; delayed case regressed |
| Pilot | Dynamic 002 | Preserved ID verbatim | 2/2 tie |
| Pilot | Dynamic 003 | Clarified choice from stated status | 2/2 tie |
| Pilot | Hybrid 001 | Clarified status and ID | 4/4 tie |
| Pilot | Hybrid 002 | Added final status and format test | 4/4 tie |
| Pilot | Hybrid 003 | Added ID handling and final format check | 4/4 tie |
| Repeated | Fixed 001 | Clarified status and ID | 6/6 tie |
| Repeated | Fixed 002 | Added final status and format check | 5/6; insufficient gain |
| Repeated | Dynamic 001 | Preserved ID as given | 6/6 tie |
| Repeated | Dynamic 002 | Added final status and one-line check | 6/6 tie |
| Repeated | Hybrid 001 | Preserved recorded ID verbatim | 12/12 tie |
| Repeated | Hybrid 002 | Added final mapping and ID check | 11/12; insufficient gain |
| Config | 001 | Computed conversion before writing | 2/3; insufficient gain |
| Config | 002 | Added atomic file replacement | 2/3; insufficient gain |
| Config | 003 | Separated existing and absent destination cases | 1/3; regression |

The repetitive edits targeted plausible failure modes, but the sampled
parents had no observed failures. Identical original config guidance
had scored 1/3 during screening and 3/3 at the start of formal refinement,
so the record does not support attributing every later difference to
the wording change. AVO now stops at a perfect procedural development
score in the Prime adapter.

The paper describes an autonomous coding agent using lineage, domain
knowledge, and evaluation tools to iteratively edit and verify GPU
kernels. The Hermes text mode produces one candidate per attempt, with
a parse retry. Experimental `repair_steps` allows up to three bounded
draft checks against one failed development fixture, with feedback
before submitting a final candidate to the normal outer evaluation.
The model receives text and a fixed diagnostic response. It has no
filesystem, validator, or sealed-case tools. [AVO paper, sections 3.1–3.3](https://arxiv.org/html/2603.24517v2)

## D. Original Hermes comparison

The live Bluefin contrast curriculum used `openai-codex/gpt-6-luna`.
H0 and H1 ran the unmodified original Hermes baseline
`d1b46d718ffe675427928eff7e5fff69bcb4519b`. H0 enabled native memory and
skills. Its isolated profile produced no retained Bluefin memory or skill
file. H1 disabled learning. A0 and AB1 ran pinned Team A
`9f3d2ac84091e7da11267b1416c1b835b12b355f` with the integration patches
and separate Rust daemons using synthetic embeddings. A0 set refinement
to off, and AB1 set it to active.

Every arm used the same task IDs and three sampled executions per
initial and unseen case. The six relevant unseen executions cover two
independently authored Bluefin tasks. The three unrelated executions
cover one Larch control. Training used three separate experiences once
each. Prime used manual review and received no subsequent review
between future trials. H0 retained access to its native learning
tools during future evaluation, so its write capability was not
strictly frozen. No retained Bluefin memory or skill was observed.

| Arm | Initial | Training | Unseen Bluefin | Unseen Larch | Unseen overall | Unseen incomplete |
|---|---:|---:|---:|---:|---:|---:|
| H0, original with native learning | 3/9 | 2/3 | 0/6 | 3/3 | 3/9 | 0 |
| H1, original with learning disabled | 3/9 | 2/3 | 0/6 | 3/3 | 3/9 | 0 |
| A0, Team A Prime only | 3/9 | 2/3 | 6/6 | 3/3 | 9/9 | 0 |
| AB1, Team A Prime + AVO | 3/9 | 2/3 | 6/6 | 3/3 | 9/9 | 0 |

H0 reused its completed trials and retried only two incomplete future
Larch calls after HTTP 429, preserving its isolated profile state and
the frozen cases. Earlier concurrent Team A pilots terminated during
training after HTTP 429 and were excluded. The recorded comparison uses
the sequential reruns. This experiment covers the Bluefin release-record
family with a Larch control. The full four-arm workspace-family
comparison remains **NOT RUN**. The workspace experiments in the
prior report exercise individual guidance and proposal stages. They
do not run a matched native-learning lifecycle across all four arms.

Receipts under `evolve/state/` include
`final-followup-four-native-audited-20261208-172714`,
`final-followup-four-disabled-20261208-171301`, and
`final-followup-four-off-sequential-20261208-172343` and
`final-followup-four-active-sequential-20261208-172830`. A0 activated version
1, candidate `82bb183bcd4c45558c7ffe9fd78881f9` with body SHA-256
`46992731c7c8b8c572c0a562c33881e0ef2619f02ff769bf4c9a66d033b26647`.
All nine future sessions selected that version. Its rollback receipt
records successful deactivation and restoration.

AB1 activated version 1, candidate
`0ab1e5ba7cd94f46961cfadefb812a2b` with body SHA-256
`0c578b0d3a2998892b327cb19b83b7e23b32a3d096b4b3bc840dd61eb73530f0`.
It retained its own original Prime proposal and scored 7/7 in
publication against 3/7 without guidance. All nine future sessions
selected version 1. Deactivation and restoration both succeeded.
Compared with H0, each Team A arm gained six relevant passes and
retained all three unrelated passes. A0 and AB1 independently
generated different proposal bodies, so the same-proposal controlled
replay is the relevant test for isolating AVO's contribution.

## E–F. Isolated live operator comparison

Both operators received the same naturally generated config seed
(`87ddbd5cf41f43329dc608d8406d6036`). Both used the standalone workspace
promotion gate with one development, one promotion, and one unseen
repeat per arm. The two seed executions reached the development ceiling
at 1/1, so neither operator generated a variation or ran an inner
probe. This live experiment is inconclusive about the relative
effectiveness of the operators.

| Workspace arm | Development | Promotion vs empty | Prime-only unseen | Selected-guidance unseen | Selected |
|---|---:|---:|---:|---:|---|
| Text-only | 1/1 | 1/1 vs 0/1 | 0/1 | 0/1 | Candidate zero |
| Bounded repair | 1/1 | 1/1 vs 0/1 | 1/1 | 1/1 | Candidate zero |

Both selected the original bytes, SHA-256
`2558bad3f622eac16dccbf63d1bb6b3b9ecd605b6c711f54d108af0273579414`.
That is also the hash of the Prime-only control. The unseen difference
is between separate executions of the same guidance. The raw trials and snapshots
are under `evolve/state/final-followup-repair-0-20261208-171549` and
`evolve/state/final-followup-repair-1-20261208-171551`. The automated
repair fixture is deliberately imperfect and verifies the development
draft and outer recheck in isolation.

### Fixed, dynamic, and hybrid replay

The same naturally generated AB1 original was frozen for all arms.
Dynamic cases were instantiated from the frozen proposal before
variation. Each strategy could propose one candidate and used one
execution per fixture. Hybrid combined the two fixed and two dynamic
cases. The common publication gate used the same cached evidence for
the same body. The three held-out replay cases were distinct from
development and publication and were previously used for Bluefin
diagnostics. No trial was incomplete.

| Strategy | Original development | Variations attempted | Published body | Held-out replay |
|---|---:|---:|---|---:|
| Prime gate only | — | 0 | Original | 3/3 |
| Fixed | 2/2 | 0 | Original | 3/3 |
| Dynamic | 2/2 | 0 | Original | 3/3 |
| Hybrid | 4/4 | 0 | Original | 3/3 |

The three development suites hit their ceiling on candidate zero and
all arms selected SHA-256
`0c578b0d3a2998892b327cb19b83b7e23b32a3d096b4b3bc840dd61eb73530f0`.
The replay provides no evidence for ranking the strategies. See
`evolve/state/final-followup-strategies-live-20261208-173725/result.json`.

## G. Persistence

Prime's atomic JSON store at `<HERMES_HOME>/learning/prime.json` owns
procedure bodies, scope versions, evidence references, the current
active version, and the version history used for rollback. The prompt
renderer reads the active entry and pins its identity for the session.
AVO run directories contain experimental copies and lineage. Rust owns
its own memory records in SQLite. The new AB1 cold-restart test used
four daemon processes on an isolated SQLite file. The Rust sentinel
survived restart, and AB1's Python artifact kept the same candidate,
version, and SHA-256. The inactive state survived another restart.
Restoring version 1 and restarting again let a fresh Hermes agent
select the artifact and pass the B72 task. See
`evolve/state/final-followup-restart-20261208-173910/restart.json`
and the [prior restart details](procedural_effectiveness_followup.md#g-persistence).

A future migration would need a Rust transaction covering version
insertion, evidence, compare-and-swap of the active pointer, and rollback,
plus a one-time verified import of the Python records. Read both
implementations against an identical version/hash fixture set before
switching the authority. No storage migration was performed in this pass.

## Automated verification

| Scope | Result | What ran |
|---|---:|---|
| Team B `tests/evolve bench/tests` | 575 passed, 15 skipped | Procedural selection and bounded repair, common publication diagnostics, general policy optimization, and existing Team B tests. Eleven skips lacked `jsonschema` and four required Windows symlink support. |
| Patched Team A | 30 passed | Prime persistence, mandatory-case rejection, fallback, workspace gating, session pinning, rollback, and plugin integration. |
| Rust daemon and cold restart | 35 passed in the prior pass, fresh AB1 restart passed | Existing Rust functional tests and a new shutdown/restart receipt that checked memory, Python Prime state, rollback, and fresh-session retrieval. |

Team A used the repository test runner for
`memd/tests/test_prime_learning.py` and
`tests/plugins/memory/test_prime_review_e2e.py`.

## H. Final conclusions

| Question | Finding |
|---|---|
| Does optional refinement preserve valid Prime learning? | **VERIFIED** for the corrected publication paths and the paired Bluefin replay. |
| Was the Bluefin degradation explained and corrected? | **VERIFIED** for the divergent promotion policy and fallback. The specific historical off-scope replies were unavailable and the new replay did not reproduce the output failures. |
| Does guidance apply only when relevant? | **VERIFIED** for configured workspace boundaries. Automatic intent classification within a shared workspace is **NOT DEMONSTRATED**. |
| Does text-only AVO improve naturally generated knowledge? | **NOT DEMONSTRATED**. The audited candidates produced no selected improvement. |
| Does bounded repair improve upon text-only variation? | **INCONCLUSIVE**. Both live runs stopped on a perfect development score before generation. |
| Did an improved AVO artifact generalize to unseen tasks? | **NOT DEMONSTRATED**. Both fresh Team A arms published their original Prime proposals. |
| Does Prime + AVO outperform Prime-only? | **NOT DEMONSTRATED**. They tied in the live Bluefin pilot. |
| Does Prime + AVO outperform original Hermes? | **DEMONSTRATED IN PILOT** for Bluefin. The same gain came from Prime alone. |
| Does persistent learning survive complete restart? | **VERIFIED** with the new AB1 artifact and a Rust memory record. Both live Team A arms also passed rollback. |
| Is the evidence sufficient for a wider research claim? | **NOT DEMONSTRATED**. This comparison covers two relevant unseen cases and one unrelated control, with repeat samples per case. |

To reproduce the corrected four-arm comparison, run the
[pinned-checkout launcher](procedural_refinement.md) with
`--curriculum contrast --fresh-transfer --repeats 3`. Use a new output
directory per arm and supply `--memd-binary` to Team A's `off` and
`active` arms. Apply the Team A patches in the order listed above. Use
`--mode diagnostic` or `--mode applicability` with
`--seed-artifact <procedure.md>` for the isolated checks. The runner
checks the configured provider and model before acquiring runtime
credentials.
