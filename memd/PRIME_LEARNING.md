# Prime-inspired procedural learning

This is a small architectural adaptation, not a claim to reproduce Prime Agent.
Ordinary memories and transcripts remain in their existing stores. Learning data is
written separately to `<HERMES_HOME>/learning/prime.json` for the active profile.

## Runtime configuration

Learning is disabled by default. Set `learning.provider: prime` to enable turn capture,
manual labeling, review, and guidance injection. Trigger modes are `disabled`, `manual`,
`after_objective`, and `after_n_experiences`; automatic modes require explicit known labels,
and persistent trigger claims prevent duplicate jobs. `minimum_experiences` controls the
number of labeled experiences needed before review. `experience_threshold` controls the
after-N trigger. The normal memory-provider configuration must also load the memd plugin.

Hermes records a durable primary turn once using stable session/turn identifiers. Each
experience includes task text, final response, completion status, API call count, and
trajectory/tool references. Outcomes remain unknown until explicitly labeled with
`/memd-learn label <experience-id> success|failure|unknown`.

`/memd-learn list` shows recent experience IDs and labels. `/memd-learn review` generates a procedural
candidate through the host-managed auxiliary LLM route, then runs configured validation tasks
as actual Hermes leaf subagents, first with existing guidance and then with candidate guidance.
Objective checks are evaluated locally and are not included in task or reviewer input. Both
runs use the configured validation provider and model. The leaf trials have an
explicit step limit, no tools, and no ordinary memory writes. The
learner accepts only when no task regresses and at least one objective check improves. Run
evidence stores provider/model, execution state, check results, and output hashes. Failed or
rejected candidates do not become active. `/memd-learn status` reports the
current active version, and `/memd-learn rollback <version|off>` changes activation without
deleting history.

Accepted guidance is rendered through Hermes's system-prompt plugin section and frozen
for each session. The recorded session-to-artifact mapping makes later trajectory capture
identify the version that the session actually received. New guidance applies to later
sessions, preserving prompt stability and caching.

## Provider API

`memd.clients.python.prime_learning` exports a provider boundary with `none` and `prime`
modes. It rejects unknown providers. AVO is an optional refinement step within Prime.
`PrimeLearner.observe()` is
idempotent for identical experience IDs and rejects conflicting reuse. Unknown outcomes
are stored as `null`; a natural-language final response alone is never treated as success.

`TaskHarness` remains available for controlled executor integrations. It passes accepted
guidance to an execution callback and records objective results plus trajectory, tool,
memory, model, and applied-artifact references without copying large transcripts.

`PrimeLearner.learn(scope, candidate_generator, fixtures, evaluator)` provides the same
candidate lifecycle to other executors. The Hermes integration executes both variants and
applies the fixture's local `contains`, `not_contains`, `equals`, and `json_equals` checks. The store accepts
only when every task is non-regressing and the mean strictly improves. Evaluation occurs
outside the store lock; activation checks that the
baseline version did not change during evaluation. JSON writes use atomic replacement and
a cross-process lock. Rollback reactivates a prior version or disables guidance without
deleting history.

## Functional checks

From the repository root on the prepared Windows environment:

```powershell
$env:HERMES_PYTHON = (Resolve-Path .venv/Scripts/python.exe).Path
& "C:/Program Files/Git/bin/bash.exe" scripts/run_tests.sh memd/tests/test_prime_learning.py tests/evolve/test_procedural.py
```

Fixtures cover experience deduplication, unknown outcomes, controlled acceptance and
rejection, one-shot automatic triggers, failure handling, persistence, rollback, provider
selection, concurrent writes, turn-hook capture, and frozen guidance. The deterministic
Hermes execution test uses a fake lifecycle service; it verifies baseline and candidate calls
at the Hermes execution boundary but is not a real-model validation receipt. These checks do
not measure memory retrieval or storage performance.

## Prime and AVO integration

Set `learning.prime.refinement: avo` and `learning.avo.enabled: true` to opt in.
Set `learning.prime.capture: false` to stop recording new experiences while
keeping active guidance available. Set `learning.prime.trigger: disabled` to
stop background review during a frozen evaluation.
Use a narrow procedure scope such as `python-imports`. Prime stores one active
version per scope in the profile's `learning/prime.json`. The Rust daemon
persists memory separately. Use independent scopes for unrelated procedures.

`prime_integration.py` captures experiences, renders session guidance, and
supplies the leaf evaluator. `prime_refinement.py` runs AVO through
`evolve/procedural.py`, with the Prime proposal as candidate zero.
Development evaluation records lineage without changing the active artifact.
Prime owns final publication and checks that the baseline is still current.

### Source audit

| Component | Entry points and ownership |
| --- | --- |
| Pinned Hermes | `tools/memory_tool.py:memory_tool` updates native memory. `tools/skill_manager_tool.py:skill_manage` writes skills. `tools/skills_tool.py:skill_view` loads them, and `agent/prompt_builder.py:build_skills_system_prompt` builds their prompt index. |
| Prime | `prime_integration.capture_turn` records experiences. `_review` generates a proposal from labeled experiences. `PrimeEvaluator` uses bounded leaf agents. `PrimeLearner.validate` owns the sealed comparison and the atomic version update. |
| AVO | `EvolutionLoop.run` evaluates the seed and variations. `VariationAgent` receives development feedback without tools. `evolve.acceptance.decide` applies the internal gain and regression rules. `LineageStore` records candidate decisions and ancestry. |
| Benchmark runner | `bench.runner.executor.run_task` creates a fresh working directory and scores its final state. `run_split` enforces the held-out switch. The Prime leaf evaluator uses deterministic checks on structured responses because those children run without workspace tools. |

Dynamic development cases are generated from fixed incident templates chosen by
the proposal and its training evidence. Their identifiers and expected actions
are generated together. Hybrid adds a fixed regression case. The selected cases
are frozen and hashed before the first candidate evaluation.

### Validation status

The pinned original Hermes revision is
`d1b46d718ffe675427928eff7e5fff69bcb4519b`. Remote HEAD checks verified Team B
at `b7946d84f720d62e1597bbfc2315b1c3a4e9dcff` and Team A at
`9f3d2ac84091e7da11267b1416c1b835b12b355f`. The combined implementation
was tested from the working tree of `adding_skills_as_an_artifact`.

The live comparisons used `openai-codex` / `gpt-6-luna`, three repeats,
a 90 second limit and 10 maximum steps. The daemon used synthetic embeddings
and a separate SQLite store per experiment. These trials evaluate procedural
guidance and do not measure semantic recall quality.

| Configuration | Initial successes | Unseen successes | Unseen sample SD | Regressions vs. H0 | Unseen change vs. H0 |
| --- | ---: | ---: | ---: | ---: | ---: |
| H0, native learning | 5/6 | 9/9 | 0.0 | 0 | 0 pp |
| H1, no learning | 6/6 | 8/9 | 0.192 | 1 | −11.1 pp |
| A0, Prime learning | 3/6 | 7/9 | 0.192 | 2 | −22.2 pp |
| B0, AVO general policy | UNAVAILABLE | UNAVAILABLE | — | — | — |
| AB1, Prime and AVO fixed | 6/6 | 8/9 | 0.192 | 1 | −11.1 pp |
| AB2, full combined | UNAVAILABLE | UNAVAILABLE | — | — | — |

The runs in the table with scores reported zero trial errors. H0 created and
revised a native skill. Prime captured and labeled three training experiences
in each live Prime configuration. A0 generated guidance to verify the task's
interpreter, check the resolved file for shadowing, and inspect the first missing
transitive dependency before changing packages. Prime accepted it at 2/2 on
promotion versus 1/2 for empty guidance. A0's first run used one promotion repeat.
The matched strategy replay below uses three repeats for each promotion arm.

AB1's original proposal scored 8/9 in development. The two variations scored
6/9 and 5/9 and were rejected after regressions on the interpreter case. The
first variation added a `sys.executable` check and explicit interpreter-scoped
installation and verification. The second also added virtual environment and
shebang checks. Neither edit improved the measured procedure. The
original won development and scored 5/6 on promotion against 4/6 with empty
guidance. Prime requires a perfect sealed score for an AVO finalist, so it
activated nothing in that run. As a result, AB1's 8/9 unseen score cannot be
attributed to evolved or activated guidance.

The original Team B general policy comparison obtained 36/36 for both policies
on replication. Its subsequent evolution run accepted no replacement. B0
and AB2 need an accepted general policy, so they were unavailable. See
[Team B's decision log](../docs/team-b/decision_log.md).

### Matched replay with the recorded A0 proposal

| Strategy for `python-imports` | Seed development | Finalist development | Sealed comparison | Promotion | Unseen |
| --- | ---: | ---: | --- | --- | ---: |
| P0, Prime only | — | — | 3/6 → 6/6 | Original activated | 9/9 |
| P1, fixed | 7/9 | 7/9 | 3/6 → 5/6 | Rejected | 9/9 |
| P2, dynamic | 2/6 | 2/6 | 0/6 → 6/6 | Original activated | 8/9 |
| P3, hybrid | 2/9 | 2/9 | 3/6 → 5/6 | Rejected | 9/9 |

Each AVO strategy evaluated two variations. None replaced the original.
Hybrid's second variation scored 4/9 and did not meet the configured acceptance
threshold. The independently started AB1 run also generated two variations and
accepted neither. The baseline sealed scores varied between strategies, and
the final comparison contains three tasks. The runs establish that Prime and
AVO integrate and that the promotion gate enforces its policy. They do not
establish that AVO improves Prime or that one suite strategy performs best.

The standalone procedure run used a manually supplied seed and real file
validators. Empty guidance scored 6/9 and the original scored 7/9. One
variation tied at 7/9 and the other scored 6/9. This was a component run
independent of Prime.

In a separate fixed-suite discrimination probe, empty and Prime guidance each
scored 6/9. A deliberately weakened instruction scored 7/9 and a manually
strengthened instruction scored 8/9. The strongest probe required exactly one
cause and action, so some differences reflect adherence to the output format.
The probe provides no evidence that either manual variant was learned.

### Persistence and regression tests

The accepted A0 and P2 artifacts were restored after starting a new Hermes
process and restarting the daemon. Both probes recorded version 1, then no
guidance after `rollback off`, then version 1 after reactivation. Rejected
finalists stayed inactive. Prime's active procedure versions live in the
profile JSON store, separate from the daemon's SQLite data. The Rust protocol
and storage tests exercised database persistence separately.

The Rust workspace passed 35 tests with optional model features disabled. Team
A's original Python suite passed 60 tests with 7 skips. The combined Python
regression run passed 607 tests with 10 skips and 5 failures. The failures
were in the imported native-memory review and migration suite. The combined
branch now carries Team A's durable review scheduler and native backend
selection. All five tests in that suite passed after porting the host paths.
The experimental profiles leave native review disabled and use Prime's
procedural review, so that port does not change the study configuration.

Raw evidence is under `evolve/state/` in `continual-h0`, `continual-h1`,
`continual-a0`, `continual-ab1-fixed`, `strategy-p0` through
`strategy-p3`, `procedure-discrimination`, and
`standalone-procedure-fixed-isolated`. Each combined
run preserves the Prime proposal, candidate bodies, diffs, lineage, and
validation results in its output.

With a running isolated daemon and provider access for Prime review:

```powershell
.venv/Scripts/python.exe -m bench.continual --configuration AB1 --out evolve/state/ab1-fixed --memd-endpoint tcp:127.0.0.1:7777 --repeat 3 --benchmark-mode fixed
```

Use a fresh output directory and daemon store for each configuration. See
[the daemon build instructions](README.md). H0, H1, and B0 require
`--original` pointing to an archive of the pinned source. B0 and AB2
require an accepted `--general-policy`.

Pass `--frozen-from evolve/state/continual-a0` to replay one recorded Prime
proposal under A0 or AB1. Use AB1 with each of `--benchmark-mode fixed`,
`dynamic`, and `hybrid` for the matched strategy comparison. To verify
publication and rollback in a fresh process, start the daemon against the
previous database and pass `--resume-active` with the accepted run's path.
Use `--frozen-from` with `--discrimination` to run the four guidance controls
without training or publishing an artifact.
