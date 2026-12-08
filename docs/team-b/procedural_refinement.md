# Procedural refinement

The Team B development base is `b7946d84f720d62e1597bbfc2315b1c3a4e9dcff`.
The original Hermes benchmark baseline remains pinned to
`d1b46d718ffe675427928eff7e5fff69bcb4519b` in `bench/config/baseline.json`.
Team A's inspected Prime implementation is at
`9f3d2ac84091e7da11267b1416c1b835b12b355f`.

## Standalone run

With a configured Hermes model, use a manually supplied plain Markdown procedure as
candidate zero. The standalone command uses the existing Team B development tasks.

```sh
python -m evolve --procedure ./procedure.md --family sqlite-migration --out evolve/state/procedure-run
```

The available fixed families are `python-debugging`, `sqlite-migration`, and
`structured-data`. They reuse the standalone runner's objective workspace validators.
Omit `--procedure` and `--family` for the existing general policy experiment. The command writes
candidate snapshots, benchmark reports, and lineage under the output directory.
The result identifies the development winner, which may be the original procedure.

## Prime integration point

On Team A, `memd/clients/python/prime_integration.py` defines a generator and a leaf
evaluator inside `_review`. The leaf evaluator supplies guidance via the launch
context, suppresses ordinary Prime capture, and checks the response against objective
fixtures. `PrimeLearner.learn` in `memd/clients/python/prime_learning.py` checks
evidence references before calling `propose`, then calls `validate`. That last
method evaluates the proposal and can publish the artifact for its scope.

The [Team A compatibility patch](prime-avo.patch) wires the Team B adapter into
both review triggers at the pinned Team A revision. Apply it in a separate Team A
checkout. Put the Team B checkout on its import path so it can import `evolve.prime`.
For test runs that clear `PYTHONPATH`, copy the Team B `evolve/` directory to the
temporary Team A checkout. Run the following from that checkout.

```sh
git apply /path/to/hermes-agent/docs/team-b/prime-avo.patch
scripts/run_tests.sh memd/tests/test_prime_learning.py tests/plugins/memory/test_prime_review_e2e.py
```

Set `learning.prime.avo.mode` to `off`, `shadow`, or `active`. In shadow mode
Prime validates its own original proposal while AVO saves separate evidence.
In active mode AVO hands only a promotion-approved finalist to Prime. Prime
publishes only after its own final validation and checks the active version
against the version seen before refinement and again before activation. Scope
and originally cited experience references remain unchanged. Each AVO run
records its lineage and uses a run-qualified candidate ID in Prime.

For a fixed suite, set `benchmark_strategy: fixed`, `suite_version`, and
`development_tasks` and `promotion_tasks` using the same fixture format as
`learning.prime.validation_tasks`. All three groups require distinct task IDs.
Set `minimum_evidence`, `generations`, or `repeats` as needed. For
`benchmark_strategy: dynamic`, configure `development_templates`. A template
has `task_id`, `match_terms`, `instructions` with one `{input}` slot, and
`cases` with `id`, `input`, and a curated `expected` answer. The adapter
selects applicable templates from the original body and freezes the generated
cases before variation. Hybrid uses both fixed and generated development cases.
Prime's fixture evaluator checks response contents. Use the standalone families
for tasks whose workspace state needs validation.

The lower-level `refine_procedure(..., resume=True)` API resumes an existing
development checkpoint created with `promote=False`. It requires the original
body, active baseline, suite, repeat count, and evidence references from the
original call. It verifies the accepted parent snapshot and uses its saved
development evaluation. Once a run opens promotion, the same output directory
cannot resume development. See the [follow-up report](procedural_effectiveness_followup.md).
Prime uses a fresh output directory for each automatic or manual review.
Use narrow Prime scopes because the pinned store versions guidance per scope.

## Validation status

The checked-in Team B tests use scripted outcomes to exercise original-proposal
wins, improved candidates, failed promotion, lineage, and isolation of promotion
feedback from variation. Run them with
`scripts/run_tests.sh tests/evolve bench/tests`.
The final Windows run passed 563 tests with 15 skipped and zero failures. A separate
standalone smoke run loaded a manually written procedure into the benchmark's
mock runner and completed 12 development tasks with 10 passes and zero
infrastructure errors. The mocked scores measure runner plumbing.

The combined offline test uses a loopback model with the real Prime review,
leaf-agent evaluation, activation, and next-session retrieval paths. The
patched pinned Team A checkout passed all 28 selected tests. The deploy
proposal scored 0/1 in development and its variation scored 1/1. The variation
passed promotion (1/1 versus 0/1 for empty guidance), passed Prime's independent
final validation, and became version 1. A fresh session received the new body
once. Separate Prime tests covered rollback and blocked a finalist when the
active version changed during refinement. These controlled responses leave
open whether refinement improves real task performance.

## Live experiments

The live runs use `openai-codex` and `gpt-6-luna`. The standalone SQLite
smoke case passed. In the subsequent three-repeat standalone run, both
the imported procedure and its live-generated variation passed all six
development trials with zero infrastructure errors. The variation added
transactional execution and row-count verification. Evolution recorded
`rejected_tie` and kept the original procedure. Raw reports, candidate text,
the diff, and lineage are under `evolve/state/sqlite-live-20261207-203445`.

The small continual-learning experiment uses a synthetic release protocol.
Its initial, experience, development, promotion, Prime validation, and future
fixtures have distinct task IDs. The control and learning profiles receive
the same objective training inputs. The contrast pilot adds a trial that
omits the protocol and records its observed outcome. Access tokens are held
in memory and experiment data is written to a separate home per run.

Put Team B on `PYTHONPATH` and run from the intended source checkout.
Use `native` and `disabled` on the unmodified pinned Hermes
revision. Use `off` for Prime-only and `active` for Prime plus AVO on the
patched Team A revision. Use a new output directory each time.

```powershell
$env:PYTHONPATH = 'C:/path/to/team-b'
& 'C:/path/to/team-b/.venv/Scripts/python.exe' -c 'import runpy, sys; sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name=""__main__"")' 'C:/path/to/team-b/evolve/prime_experiment.py' --mode active --repeats 3 --out 'C:/path/to/evidence/prime-active'
```

Run `--curriculum contrast` in a separate output directory to reproduce the
contrast pilot. Its results use a different training set and should be reported
separately from the three-repeat comparison.
Use `--mode replay` to compare development strategies around one manually
supplied seed. Replay uses the same promotion and future tasks for each
strategy and loads no Prime learning state. Pass `--seed-artifact` with a
previous Prime candidate body to replay the exact generated proposal. The
replay also checks Prime's final-validation criterion before scoring the
guidance that would remain active.

### Live contrast pilot

Prime-only and Prime plus AVO both passed 1/3 initial trials, 2/3 labeled
training trials, and 3/3 future trials. Both activated version 1. In the
combined arm Prime proposed the procedure below from the labeled experiences.

> For Bluefin release records, use the approved protocol exactly: output
> `BLUEFIN-ACCOUNTED DEFER <release ID>` for a delayed release or
> `BLUEFIN-ACCOUNTED CLOSE <release ID>` for a completed release. Return only
> that line.

AVO's variation explicitly said to determine the release status and use the
release ID as given. Both passed 2/2 development trials, so AVO retained
candidate zero and rejected the variation as a tie. The unchanged Prime
proposal passed 2/2 promotion trials against 1/2 for empty guidance. Final
Prime validation went from 0/1 to 1/1. All three future sessions recorded
the same active candidate. Rollback off and restoration of version 1
succeeded. A separate Hermes process reopened the store, applied version 1,
and passed a fourth unseen task. Its receipt is `restart.json` in the
combined contrast directory. This verifies the optional AVO path and
persistence through Prime's JSON store. No running Rust daemon was
available in this environment.

The raw contrast receipts are under
`evolve/state/prime-active-contrast-20261207-204016` and
`evolve/state/prime-only-contrast-20261207-204333`. The one-repeat contrast
pilot demonstrates transfer on a synthetic task family. The equal scores
offer no evidence of additional gains from AVO.

### Limits of the measured comparison

The [earlier general-policy run](week3_live_run.md) retained its original
policy after every candidate scored 12/12 on development. No improved general
policy was available for B0 or AB2. The SQLite procedure (6/6 versus 6/6) and
the contrast pilot's Bluefin procedure (2/2 versus 2/2) also reached their
development ceilings. The task results cannot establish how AVO behaves when
an original procedural proposal has a meaningful correctness gap.

In the separate one-repeat replay with a deliberately incomplete manual seed,
fixed, dynamic, and hybrid strategies each declined promotion. Empty guidance
then passed 1/3 future trials in each strategy. This manual-seed run is
stored under `evolve/state/strategy-replay-20261207-204214`.

### Frozen Prime proposal strategy replay

All replay arms used the original Bluefin candidate from the live contrast
pilot. The AVO arms each generated a variation and rejected it as a tie.
Their promotion baseline passed 1/2 trials, and each original candidate
passed 2/2. The same body passed the final validation criterion in every
arm.

| Strategy | Development original / variation | Future success |
|---|---:|---:|
| Prime validation only | No evolutionary evaluation | 3/3 |
| Fixed | 2/2 and 2/2 | 2/3 |
| Dynamic | 2/2 and 2/2 | 3/3 |
| Hybrid | 4/4 and 4/4 | 3/3 |

The single-repeat future scores varied with identical guidance. They do
not establish a strategy ranking. Raw evidence is under
`evolve/state/strategy-frozen-prime-20261207-204512`.

### Three-repeat continual-learning comparison

Each arm ran three initial and three unseen tasks, with three repeats per
task. Each completed the same two labeled example tasks. All completed
trials resolved to `openai-codex` and `gpt-6-luna`. Prime produced no
proposal from the two successes in either Prime arm. The native control
had its built-in memory and skill tools available and saved no memory
file on these tasks. The native and disabled controls ran from a source
archive of the pinned original Hermes revision.

| Configuration | Initial successes | Unseen successes | Regressions vs H0 | Change |
|---|---:|---:|---:|---:|
| H0 Original Hermes with native learning | 3/9 | 3/9 | 0 | 0 pp |
| H1 Original Hermes with learning disabled | 3/9 | 3/9 | 0 | 0 pp |
| A0 Prime only | 3/9 | 3/9 | 0 | 0 pp |
| B0 AVO general policy | Unavailable | Unavailable | Unavailable | Unavailable |
| AB1 Prime plus procedural AVO | 3/9 | 3/9 | 0 | 0 pp |
| AB2 Combined with optimized general policy | Unavailable | Unavailable | Unavailable | Unavailable |

The observed per-repeat standard deviation was zero in each completed
arm, with zero incomplete trials. Regressions count trials that passed in
H0 and failed in another arm on the same unseen task and repeat. B0 and
AB2 require an improved general policy that the general-policy experiment
did not produce. This small synthetic comparison detected no improvement
over original Hermes or Prime alone.

The raw `result.json` receipts are in these directories under `evolve/state/`.

- H0 in `hermes-native-tools-20261207-204700`.
- H1 in `hermes-disabled-20261207-203936`.
- A0 in `prime-only-20261207-203755`.
- AB1 in `prime-active-20261207-203659`.
