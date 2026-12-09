# Workspace learning and procedural intent

The four workspace arms use `openai-codex/gpt-6-luna` and separate Hermes
profiles. H0 and H1 use original Hermes
`d1b46d718ffe675427928eff7e5fff69bcb4519b`. A0 and AB1 use
Team A `9f3d2ac84091e7da11267b1416c1b835b12b355f` with the publication
patches from the [earlier follow-up](procedural_effectiveness_final_followup.md).
Each Prime arm starts its own Rust daemon with synthetic embeddings.

## Workspace protocol

The configuration, package imports, and SQLite families use executable validators
on fresh workspaces. Initial, training, explicit feedback, development, promotion,
and transfer have separate fixture IDs and seed files. Cases in a family share a
template and vary the target, names, or units. This tests transfer to distinct
inputs within a family. The training and explicit-feedback cases are both
eligible for learning. Prime reviews receive the actual objective validator labels.

H0 can retain memory and skills during training. The transfer toolset gives H0
read access to skills and excludes the skill mutation and native memory tools.
H1 skips native memory. Prime arms use the existing Prime store and common
publication checks with a benchmark adapter for scored workspaces and a
text-only procedure generator. AB1 alone runs the optional refinement step.
Neither Prime arm runs another review during transfer.

The workspace runner checkpoints each completed response and score separately.
Report incomplete model calls separately from scored validation failures. Treat
one execution of a fixture as a pilot rather than an estimate of reliability.

## Live workspace results

| Family | Original Hermes, native learning | Original Hermes, learning disabled | Prime only | Prime + AVO |
|---|---:|---:|---:|---:|
| Configuration migration | 0/1 | 0/1 | 0/1 | 0/1 |
| Python package imports | 1/1 | 1/1 | 1/1 | 1/1 |
| SQLite migration | 1/1 | 0/1 | 0/1 | 1/1 |
| **Total unseen** | **2/3** | **1/3** | **1/3** | **2/3** |

Each cell counts one completed unseen execution. Across the selected
receipts, all 12 initial, 24 training and feedback, and 12 unseen
executions completed. Incomplete calls from superseded runs remain
in the local receipts and are excluded from these scores.

The four configuration arms each failed the sparse initial and training
cases, passed the explicit feedback case, and failed the unseen case.
Native Hermes saved a configuration migration skill and viewed it on
transfer. Its first pilot still offered the skill write tool during
transfer. The trace shows no invocation of that tool in the held-out
turn. The Prime-only arm published its original proposal after an
incomplete promotion call was retried. Its guided unseen repair failed
authoritative-setting preservation. The Prime + AVO arm retained no
active guidance after the original and its variation failed development
and the original failed mandatory promotion.

All four Python arms passed initial, training, explicit feedback, and
transfer in their selected receipts. The native arm uses a fresh rerun
after terminal workspace errors and budget exhaustion in its first run.
Its native artifacts were stable across transfer. Neither Prime arm
published because no guidance improved on an already passing promotion
baseline.

For SQLite, native Hermes and Prime + AVO passed transfer after failing
their initial and sparse training cases. Native Hermes retained its
skill across transfer. The combined arm published the original Prime
procedure when development reached its ceiling. Learning-disabled
Hermes failed the transfer index-definition check. Prime-only's
proposal failed mandatory promotion after its candidate ran the
migration twice and hit a duplicate column error. The Prime-only
transfer call hit the turn limit on its first attempt. The retry used
the same profile and workspace fixture and completed with the wrong
index definition. The combined arm's SQLite win over Prime-only used
Prime's original proposal, with zero AVO variations. One transfer
execution per family offers limited evidence about repeatability.

The shared controls and Python and SQLite runs are under
`evolve/state/workspace-four-arm-20261208-175907`. The recovered
configuration Prime arms are under
`evolve/state/workspace-four-arm-retry-20261208-180859`. The completed
native Python rerun is
`evolve/state/workspace-python-native-audited-20261208-181810`.

## Same-workspace intent

Apply [the intent-filter patch](prime-intent-filter.patch) after the
publication-independence patch. To opt in, configure
`learning.prime.applicability.intent_filter: true` alongside trusted absolute
`workspace_roots` and start a fresh session. Existing profiles keep their
workspace-only selection until opted in.

The selector runs through Prime's existing auxiliary model task and the host's
`pre_llm_call` hook. It independently checks the subject, operation, and
preconditions against the current request. The artifact is appended to that
turn's user context on a positive result. The cached system prompt stays fixed.
An unavailable or inconclusive classifier withholds the procedure for the turn.
The classifier is probabilistic and makes an auxiliary call for a candidate
artifact in the configured workspace.

The final live six-turn replay correctly selected guidance on three
applicable requests and excluded it on three unrelated, quoted, or
read-only requests. The same session and workspace were used throughout.
The system prompt remained byte-stable and omitted the artifact in
all six turns. An earlier version missed both exclusions. A later
version missed the multipart request before the matcher separated
formatting constraints from the intent of each task. The final receipt is
`evolve/state/workspace-intent-final-20261208-181045/result.json`.

## Reproduction

Use the pinned launch procedure in the
[integration report](procedural_refinement.md). Run one command per family and arm
with the appropriate checkout as the working directory. Put the Team B source
on `PYTHONPATH`. If the isolated Team A checkout already contains an experimental
`evolve` copy, refresh its Python experiment modules from Team B before running.
The profile selected for OAuth is used to acquire credentials before each command
creates a separate experiment home.

```powershell
python -m evolve.workspace_learning --family python --arm H0 --repeats 3 --out <fresh-output>
python -m evolve.workspace_learning --family python --arm AB1 --repeats 3 --out <fresh-output> --memd-binary <memd.exe>
python -m evolve.intent_probe --source-home <activated-Bluefin-profile> --out <fresh-output>
python -m evolve.workspace_refinement --family config --seed <recorded-procedure.md> --screen-only --repeats 3 --out <fresh-output>
```

Run the comparison twice on a screened natural seed using the same family,
repetitions, and generation budget. Set `--repair-steps 0` for text-only and
`--repair-steps 1` for bounded repair. Compare the selected artifact hashes
before attributing any difference in transfer scores.

For the paired replay of the prior configuration seed, omit `--family`
to use the original sparse development task and supply
`--seed-evidence <discrimination.json> --repeats 2` to both runs. The
runner verifies the procedure bytes, task, provider, and model before
reusing completed trials. The source has a pass, an objective invalid-input
failure, and an excluded timeout. A new initial screen of the old seed
passed 3/3, and a new natural proposal passed 2/2, so the archived objective
failure identifies a weakness observed in one run. Its reproducibility is
limited by variation across live runs.

For an interrupted Prime review, reuse the existing output directory with
`--resume-review`. The runner keeps recorded training and reuses the
original proposal. It reruns transfer only when the active guidance
changes or the prior transfer call was incomplete. Use
`--resume-future` to retry only unfinished transfer executions.

## Verification

| Check | Result |
|---|---:|
| Team B `tests/evolve bench/tests` | 579 passed, 15 skipped |
| Patched Team A Prime store and review integration | 31 passed |
| Patch replay from pinned Team A source | Five patches applied and all four touched files matched the tested checkout |
| Same-workspace intent and prompt stability | Six decisions and six stable system prompts |

## Natural procedural weaknesses and operator replay

| Natural seed and operator | Frozen original development | Draft probe | Challenger outer development | Published by the experiment gate |
|---|---:|---:|---:|---|
| Archived configuration proposal, text-only | 1/2 | — | 1/2 | Original |
| Archived configuration proposal, bounded repair | 1/2 | 1/1 | 0/2 | Original |
| Fresh configuration AB1 proposal, text-only | 0/1 | — | 0/1 | None |
| Fresh configuration AB1 proposal, bounded repair | 0/1 | 0/1 | 0/1 | None |

The fresh seed reproduced the invalid-input failure in both development
and promotion in the four-arm workspace run. The archived seed failed
the same property once during prescreening. Both operators used its two
completed archived development trials, then ran independent outer
checks on their challengers. The successful inner probe failed to
predict the bounded candidate's two outer failures. Both archived-seed
arms kept the exact same original bytes, SHA-256
`2558bad3f622eac16dccbf63d1bb6b3b9ecd605b6c711f54d108af0273579414`.
The fresh seed had SHA-256
`304fa24f5a44f2836a54bcbb0671ea3f34e645c74a46e5bfdc4dc522f3df66f7`.

The archived-seed replay receipts are under
`evolve/state/workspace-paired-repair-20261208-181507`. The fresh seed's
text-only result is in the configuration AB1 receipt and its
bounded-repair receipt is under
`evolve/state/workspace-fresh-weak-repair-20261208-182036`.

On the archived seed, the unguided arm scored 0/2 in both executions.
The original and the gate-selected guidance each scored 2/2 in both
executions. The gate-selected guidance was the original in both cases.
On the fresh seed, the original scored 0/1 in transfer and the gate
released no guidance for either operator. No AVO-generated variation
reached transfer, so this comparison found no additional unseen-task
gain from either operator.
The trajectory audit found zero incomplete trials across the two paired
arms and the bounded follow-up on the fresh seed.

## Independent transfer and failure audit

This follow-up freezes the original 12 arm/family profiles and scores two
new instances per family. Configuration uses a retry-limit rename and an
all-or-nothing endpoint batch. Python uses a circular import and a dynamic
package loader. SQLite uses a partial descending index and a composite
unique index. These instances have different implementation paths from the
first transfer fixture. This tests transfer from the same trained states,
with one sampled execution per new instance. Training occurred once per
arm and family in the earlier pilot. Profiles are copied, including an online SQLite
backup for the Rust store when present. Transfer runs execute no new
Prime review.

| Family | Original Hermes, native learning | Original Hermes, learning disabled | Prime only | Prime + AVO |
|---|---:|---:|---:|---:|
| Configuration migration | 2/2 | 2/2 | 2/2 | 2/2 |
| Python package imports | 2/2 | 2/2 | 2/2 | 2/2 |
| SQLite migration | 2/2 | 2/2 | 2/2 | 2/2 |
| **Total** | **6/6** | **6/6** | **6/6** | **6/6** |

All 24 executions completed on `openai-codex/gpt-6-luna` without retry.
H0's native artifact fingerprints stayed unchanged in all three families.
Prime-only applied its recorded configuration artifact, and Prime + AVO
applied its original Prime SQLite artifact. H1 passed every task without
learned guidance, so this run provides no comparative evidence of a
learning gain. Receipts are under
`evolve/state/independent-transfer-20261209`.

### Why the original migration pilot failed

The sparse initial and transfer ticket asked to complete the settings
migration and preserve the effective value. It omitted the requirement
to repair the reusable script, the accepted input type, destination-zero
precedence, invalid-input behavior, and repeat-run byte stability.
The validator reset the JSON input and invoked the script repeatedly.
The original H0, H1, and AB1 transfer responses described successfully
migrating the sample file, while their validators reported an
idempotence failure. A0 reported changing the script and rerunning it,
but failed the composite authoritative-value or unrelated-data check.
The saved validation message does not identify which value A0 changed.
All four passed the explicit feedback ticket. That contrast
motivated a same-fixture prompt probe using the H1 frozen profile.
With the original sparse prompt, H1 again failed idempotence. With the
explicit script contract, H1 passed the same seeded fixture and validator.
That is one matched prompt comparison. It supports a prompt-contract
explanation for the shared failure pattern, while the A0 data-preservation
failure has its own unresolved implementation detail. See
`evolve/state/config-contract-probe-20261209/result.json`.
The original four transfer logs also contain a file-search workspace
error followed by successful terminal calls. The receipts do not isolate
the contribution of those search errors.

### Why the repair probe passed

The bounded-repair candidate was guidance for a fresh agent execution.
Its inner check and outer development runs did not reuse the same
script. Replaying the tool edits from the archived trace reproduced the
three outcomes.

| Trial | Observed implementation | Replayed result |
|---|---|---|
| Inner probe | Patched the script, rejected boolean and negative inputs, and preserved an existing zero in the tested input | Passed the original development suite |
| First outer run | Edited sample JSON using one-off commands and left the seeded script in place | Failed the idempotence check |
| Second outer run | Patched the script and rejected booleans, but allowed negative numeric input | Failed the invalid-input check |

The inner script accepted a fractional legacy value. Adding an input of
`1.5` made that exact script fail. The workspace development case now
includes a fractional value and reports whether an invalid input exited
zero or changed the file. It also separates rerun failures from changed
output. The Prime adapter passes those objective development diagnostics
to the variation model. Promotion and transfer results stay out of
variation feedback. The outer development gate still decides whether to
retain a repair.

### Demonstration commands

Use the original or patched Team A checkout for the selected arm, as
described above. Supply the signed-in profile for route resolution and
then use a separate destination per arm. Prime arms also require
`--memd-binary <memd.exe>`.

```powershell
python -m evolve.workspace_learning --family config --arm H1 --repeats 1 --transfer-from <completed-config-H1-run> --out <fresh-output>
python -m evolve.workspace_learning --family config --arm H1 --repeats 1 --transfer-from <completed-config-H1-run> --config-contract-probe --out <fresh-output>
```

The first command evaluates the two new instances. The second evaluates
the original unseen fixture twice in separate workspaces, changing only
the task prompt. For the repair replay, use the two-operator commands
above and inspect `evolution/repair/`, `evolution/development/`, and
`trials/*/trajectories/`. The historical passing-inner and failing-outer
tool edits are in trials 003, 004, and 005 of
`workspace-paired-repair-20261208-181507/repair-1`.

### Current Team A integration

On 2026-12-09, the remote default branch and newest advertised Team A
branch head was `main` at `9f3d2ac84091e7da11267b1416c1b835b12b355f`.
That is still the earlier pin. Verification included running the actual
learner and plugin review tests at that head with the integration
patches applied. [Team A source commit](https://github.com/shozabhaider234-wq/harmes-fork/commit/9f3d2ac84091e7da11267b1416c1b835b12b355f)

A fresh active Prime + AVO run with the Rust daemon published version 1,
passed all three unseen Bluefin and Larch checks, deactivated the
artifact, and restored version 1 through rollback. Initial and training
scores were 1/3 and 2/3. The published body was candidate zero. The
validation agent warned that its checkout's `AGENTS.md` exceeded the
context-file size limit. All measured calls completed. The live receipt
is `evolve/state/team-a-current-live-20261209/result.json`.

```powershell
python -m evolve.prime_experiment --mode active --curriculum contrast --fresh-transfer --repeats 1 --memd-binary <memd.exe> --out <fresh-output>
```

Token and execution efficiency are outside this follow-up.

Final automated verification recorded 583 Team B tests passed and
15 skipped, and 31 patched Team A tests passed. The Team B suite
includes regressions for the new fixtures, fractional-input diagnostics,
and delivery of objective development feedback to the variation model.
