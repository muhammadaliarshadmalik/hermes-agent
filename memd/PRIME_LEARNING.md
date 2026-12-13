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

| Strategy for `python-imports` | Seed development | Variation 1 | Variation 2 | Finalist development | Sealed comparison | Promotion | Unseen |
| --- | ---: | ---: | ---: | ---: | --- | --- | ---: |
| P0, Prime only | — | — | — | — | 3/6 → 6/6 | Original activated | 9/9 |
| P1, fixed | 7/9 | 6/9 | 6/9 | 7/9 | 3/6 → 5/6 | Rejected | 9/9 |
| P2, dynamic | 2/6 | 2/6 | 1/6 | 2/6 | 0/6 → 6/6 | Original activated | 8/9 |
| P3, hybrid | 2/9 | 2/9 | 4/9 | 2/9 | 3/6 → 5/6 | Rejected | 9/9 |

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

### Closeout on `adding_skills_as_an_artifact`

The closeout used implementation revision `9218b9e48f2037dd73f1e9b8af6b96ddc353adee`
with changes to the two test fixtures described below. The model was
`openai-codex` / `gpt-6-luna`. Both incumbent-policy controls used three repeats,
a 90-second trial limit, fresh profiles, and the same initial and unseen cases
as the original comparison. The combined control used its own daemon and
SQLite store with synthetic embeddings.

| Run | Initial successes | Unseen successes | Unseen sample SD | Regressions vs. H0 | Unseen change vs. H0 |
| --- | ---: | ---: | ---: | ---: | ---: |
| B0 harness with incumbent `candidate-000` | 4/6 | 9/9 | 0.000 | 0 | 0 pp |
| AB2 harness with incumbent `candidate-000` | 3/6 | 8/9 | 0.192 | 1 | −11.1 pp |
| AB1, fresh dynamic run | 4/6 | 8/9 | 0.192 | 1 | −11.1 pp |

Both controls reported zero trial errors. The AB2 control captured and
labeled three experiences. Prime's review returned no new refinement, and
the unseen sessions received no active procedural artifact.

At that closeout B0 and AB2 still lacked an accepted general-policy
replacement. The frozen acceptance rule in the completed
general-policy trial required four additional passes. Its incumbent scored
34/36, leaving two possible additional passes. The best proposed variants
scored 36/36 and were rejected, so `candidate-000` stayed active. An earlier
replication also scored 36/36 with the incumbent. A fresh baseline attempt
was stopped before completing once the ceiling in the existing comparison
was confirmed. Its partial reports are excluded from the results. The two
incumbent controls verify that both configurations execute and provide a
reference for a future comparison with a qualifying policy.

The fresh dynamic AB1 run produced proposal `e66f3c006c934fbdaed4fd3e146ad683`
from recorded experiences. It recommended checking the execution interpreter,
local module shadowing, and the first missing dependency in the traceback
before choosing a fix. The seed scored 0/6 in development. The three AVO
variants scored 0/6, 1/6, and 0/6. The second variant's single additional
pass fell below the configured gain threshold. The original advanced to
sealed promotion and tied empty guidance at 5/6. Prime rejected it. All
nine unseen sessions recorded no active procedural guidance, and the run
reported zero trial errors. The earlier A0 and P2 runs supply the positive
restart and rollback evidence for Prime-authored guidance. Live activation
and future-session retrieval of an AVO-authored variation remain unobserved.

These results establish functional integration for this task family. Across
the recorded runs, neither the general-policy variants nor the procedural
variants qualified as a replacement. The data leave the incremental learning
benefit of AVO and the relative ranking of the three benchmark strategies
inconclusive.

The background-review test now holds the fake provider request open until
the live turn begins awaiting cancellation acknowledgement, then checks the
order of acknowledgement, relay acquisition, and turn setup. The subagent
steering test holds the child open until the steering checks finish and
replaces transcript finalization with the controlled child runner. These
changes affect test fixtures only. With file retries disabled, the focused
suite passed 794 tests with 14 skips across 46 files. Three additional runs
of the two affected files passed 30 tests each without retries. All 19
repository checks passed.

Raw closeout evidence is under `evolve/state/closeout-20261210-114628/`.
To reproduce the incumbent controls, use the pinned Hermes source archive
and a fresh isolated daemon store. Each output directory must be new.

```powershell
.venv/Scripts/python.exe -m bench.continual --configuration B0 --out evolve/state/b0-control-replay --original evolve/state/continual-original-source --general-policy evolve/artifacts/candidate-000/policy.md --repeat 3
.venv/Scripts/python.exe -m bench.continual --configuration AB2 --out evolve/state/ab2-control-replay --general-policy evolve/artifacts/candidate-000/policy.md --memd-endpoint tcp:127.0.0.1:7777 --repeat 3
.venv/Scripts/python.exe -m bench.continual --configuration AB1 --out evolve/state/ab1-dynamic-replay --memd-endpoint tcp:127.0.0.1:7777 --repeat 3 --generations 3 --benchmark-mode dynamic
```

### General-policy workflow benchmark

The `workflow` training suite covers invoice reconciliation, release ordering,
incident timelines, and inventory reservations. Each task supplies a workspace
contract with interacting rules and asks for a working module and a runnable
regression test. The runner executes the submitted test and independently checks
the implementation against deterministic cases. The five-iteration budget gives
the policy an opportunity to improve how the agent plans inspection,
implementation, and verification in the same turn. The original `classic`
suite remains available for historical comparisons.

Training, evaluation retries, and proposal validation use the selected suite.
The held-out suites and acceptance rule stay fixed. The loop stops if a perfect
score cannot clear the frozen gain threshold. The release decision still
requires the configured gain and zero majority-pass regressions.

Training feedback includes observed iteration exhaustion so the proposal model
can address missing deliverables caused by inefficient tool ordering. Three
workers run the three repeat arms in separate processes, each giving every
trial its own workspace and Hermes profile. On Windows, point the temporary
directory at a workspace-local scratch directory when the terminal cannot
write through the system temporary directory.

```powershell
$scratch = (New-Item -ItemType Directory -Force evolve/state/workflow-scratch).FullName
$env:TEMP = $env:TMP = $env:TMPDIR = $scratch
.venv/Scripts/python.exe -m bench run --candidate evolve/artifacts/candidate-000 --split train --train-suite workflow --repeat 3 --workers 3 --max-steps 5 --timeout 120 --provider openai-codex --model gpt-6-luna --out evolve/state/workflow-baseline
.venv/Scripts/python.exe -m evolve --train-suite workflow --baseline-run evolve/state/workflow-baseline --repeat 3 --workers 3 --max-steps 5 --timeout 120 --provider openai-codex --model gpt-6-luna --generations 3 --out evolve/state/workflow-evolution
```

The first workflow attempt exposed a host issue. The Windows file tool could
read the system temporary workspace but failed to create files through its
shell path. An atomic-write probe reproduced the failure there and passed in
workspace-local scratch. The affected training runs are excluded. Both the
fresh baseline and the comparison candidates used workspace-local scratch,
with the same model, five iterations, three workers, and 120-second limits.
The Windows bootstrap was initialized inside a temporary profile before
resolving the configured model's credentials.

The clean incumbent benchmark passed 4/12 trials, with repeat totals of 1, 2,
and 1, and zero errors or timeouts. The frozen formula required four additional
passes, so a candidate needed at least 8/12. Release ordering was the incumbent's
only majority-pass workflow and therefore had to remain a majority pass.

| Workflow | Incumbent | Hermes-generated variation | Accepted batching policy |
| --- | ---: | ---: | ---: |
| Invoice reconciliation | 1/3 | 0/3 | 2/3 |
| Release ordering | 2/3 | 1/3 | 2/3 |
| Incident timeline | 1/3 | 1/3 | 3/3 |
| Inventory reservations | 0/3 | 1/3 | 1/3 |
| **Total** | **4/12** | **3/12** | **8/12** |

The first Hermes-generated variation lost the protected release-ordering
majority and was rejected. The accepted candidate was authored for this
investigation from the training failures. It directs the agent to read named
inputs in parallel, write the implementation and runnable regression test
together, and reserve a tool round to fix failures and rerun. The candidate
earned exactly the required four additional passes, with zero regressions
and zero errors. One timed-out trial counted as a failure under the existing
rule. The accepted bundle is in
[`evolve/artifacts/workflow-v1/candidate-001`](../evolve/artifacts/workflow-v1/candidate-001/).

Both evaluations wrote all twelve reports and their completion traces before
worker shutdown stalled. The summaries were rebuilt from those unchanged
reports after checking the complete task and repeat matrix, policy hashes,
and recorded trial settings. The existing acceptance function made both
decisions from the recovered summaries. The runner now closes completed
repeat workers through the process pool's termination path after results
have been collected.

The raw workflow results are under `evolve/state/workflow-ceiling-20261210-115651/`.
`clean-batch-policy/recovered-decision.json` records the acceptance decision,
and `deployed-lineage.json` records the verified bundle used by B0 and AB2.

#### B0 and AB2 with the accepted general policy

Both configurations used the same accepted policy, three repeats, and the
existing continual-learning tasks with a 90-second limit and ten maximum
iterations. B0 ran against pinned original Hermes. AB2 used an isolated
daemon store with synthetic embeddings. Both completed with zero trial errors.

| Configuration | Initial passes | Unseen passes | Unseen sample SD | Earlier incumbent control on unseen cases |
| --- | ---: | ---: | ---: | ---: |
| B0, accepted general policy | 3/6 | 8/9 | 0.192 | 9/9 |
| AB2, accepted general policy plus Prime and AVO | 3/6 | 7/9 | 0.192 | 8/9 |

In that first AB2 run, Prime reviewed only three labeled experiences and
generated no procedural proposal. The run below supersedes that no-proposal
result. Both follow-up runs had one fewer unseen pass than their earlier
incumbent controls, so those small runs provide no evidence of improved unseen
performance.

#### AB2 learning-flow follow-up

The first AB2 run exposed a benchmark wiring gap: `--repeat 3` repeated the
initial and unseen measurements but ran each training case only once. Prime's
review prompt requires repeated evidence before proposing reusable guidance,
so its no-candidate decision was consistent with the three labels it received.
`bench.continual` now repeats the labeled training set the configured number
of times and records each training repeat. A focused test covers that contract.

The rerun used the same accepted general policy, fixed AB2 cases, three repeats,
and isolated synthetic-embedding daemon. It captured nine labeled training
experiences (three cases × three repeats), then generated one procedural
candidate and sent it through Prime validation and the configured AVO
refinement. AVO evaluated two variants; one was rejected for insufficient
training gain and the other tied its baseline, so Prime retained its original
candidate. The unchanged promotion rule then rejected it: held-out candidate
scores were 5/6 versus a 2/6 baseline, but one repeated case regressed, violating
`no_fixture_regression_and_strict_mean_improvement`. The rejection correctly
left the active artifact unset; the run did not expose unaccepted guidance to
unseen sessions.

| AB2 learning-flow run | Initial | Training labels | Candidate | Promotion | Unseen |
| --- | ---: | ---: | --- | --- | ---: |
| Fresh run, three repeats | 3/6 | 9 (3/9 training tasks passed) | 1 generated and AVO-refined | Rejected: repeated held-out regression | 9/9, no procedural artifact active |

All stages completed with zero trial errors. The raw evidence, including the
proposal, per-repeat validation checks, Prime state, and unseen results, is at
`evolve/state/workflow-ceiling-20261210-115651/ab2-learning-flow/run/`.
This verifies capture → explicit labels → candidate generation → AVO
refinement → held-out acceptance decision → safe non-activation. It does not
claim a successful procedural promotion; a new candidate must pass the existing
acceptance rule before activation.

The earlier benchmark/evolution run passed 592 tests with four skips. The latest
focused benchmark/evolution/Docker-configuration run passed 608 tests with four
skips and no failures. All 19 repository checks passed with four advisory
findings. A separate two-worker live smoke test completed after the shutdown
fix and wrote its summary with zero errors or timeouts; it ran a task subset and
was excluded from acceptance.

```powershell
$policy = 'evolve/artifacts/workflow-v1/candidate-001/policy.md'
.venv/Scripts/python.exe -m bench.continual --configuration B0 --out evolve/state/b0-accepted-replay --original evolve/state/continual-original-source --general-policy $policy --repeat 3
.venv/Scripts/python.exe -m bench.continual --configuration AB2 --out evolve/state/ab2-accepted-replay --general-policy $policy --memd-endpoint tcp:127.0.0.1:7777 --repeat 3
```

#### General policy deployment comparison

The accepted batching policy explains parallel input reads and an implement/test/fix loop, but it does not explicitly require a single value when a task requests a constrained schema. In the B0 `namespace` case, the model returned arrays of distractor causes/actions instead of one string each (one failure in three repeats). In AB2's `editor` case it returned the same kind of arrays (two failures in three repeats). Both task contracts asked for one best-supported cause and one first action.

The independent `bench.promotion` gate is separate from training acceptance. It requires complete live held-out runs on the sealed suite, at least three repeats, identical model and execution settings, zero errors/timeouts, no regression on majority-passing incumbent tasks, and strict total improvement. The original policy at [`evolve/artifacts/candidate-000`](../evolve/artifacts/candidate-000/) remains unchanged as the safe fallback.

Live benchmark trials now use fresh temporary workspaces outside the checkout and a workspace-only Docker execution mode. The container receives only that task's workspace at `/workspace`; the runner overrides user volumes and forwarded environment, skips implicit credential/skill/cache and egress-proxy mounts, disables container networking and persistent storage, and tears down the per-task container. The task catalog and validators remain in the host-side evaluator process and are not mounted into the agent container. Startup fails closed when Docker is unavailable. Unit tests verify the effective Docker config and external temp-root selection.

#### Fresh matched held-out run and promotion result

Both complete runs used the same sealed four-task manifest, three repeats, seed 42, `gpt-6-luna` via `openai-codex`, 180-second task timeout, ten-step cap, Windows/Python runtime, Docker backend, and `nousresearch/hermes-sandbox:desktop` image.

| Run | Passes | Infrastructure failures |
| --- | ---: | ---: |
| Incumbent (`candidate-000`) | 0/12 | 12/12 |
| Optimized batching policy (`candidate-001`) | 0/12 | 12/12 |

All trials stopped before model execution because Docker Desktop's daemon was unavailable. The independent gate ran on the completed artifacts and returned **`rejected_infrastructure`** (incumbent 0 passes, candidate 0 passes, delta 0). This is an actual gate result, but it is not evidence about either policy's task performance. The optimized policy is not approved for deployment; the incumbent remains the fallback.

Run summaries, per-trial reports, trajectories, and the gate decision are under `evolve/state/workflow-policy-promotion-20261211/`; the decision is `promotion.json`. The previous 7/12 vs 6/12 table is excluded because those earlier trials could reach `C:/NEW_HARNESS` from a checkout-nested workspace. No source/hidden-material exposure was observed in these new runs because no agent trial started; the workspace-only container boundary is covered by configuration tests, pending a successful daemon-backed mount audit.

The focused benchmark/evolution/Docker configuration suite passed 608 tests with four skips and zero failures. `scripts/check` passed all 19 checks with four advisory findings. A valid policy comparison still requires rerunning the same paired suite after Docker Desktop is available, checking the actual container mounts and workspace paths, then rerunning the promotion gate. Do not interpret the infrastructure rejection as an optimized-policy regression or gain.

#### Publication and integration status

The isolation implementation and the requested `d51359d0e6` commit are published on `adding_skills_as_an_artifact` (the report update is at branch tip `3cd6f1bbab`). Synchronizing to `b2/week1-setup` was attempted against its current remote tip, but the merge conflicts across the evolution engine, candidate/lineage formats, and corresponding tests. That integration update was aborted without rewriting remote history; the branch requires a deliberate reconciliation before it can safely receive this implementation. The remote `main` branch was left unchanged.

## Docker-free restricted-local follow-up — 2026-12-12

The requested Docker-free backend and valid AVO held-out comparison are **blocked**. No `restricted_local` backend exists in this checkout, and the existing benchmark executor hard-selects the Docker terminal backend. A temp directory outside the checkout is only workspace placement; Hermes file tools execute in the controller process, and unrestricted local shell/Python would still reach other host files. Turning off Docker or changing `cwd` would therefore not meet the required isolation boundary.

Environment checks found no `WindowsSandbox.exe`; querying Windows optional features required elevation and was denied. WSL is present but inaccessible (`Wsl/ E_ACCESSDENIED`), and is explicitly outside the requested solution. I derived a disposable Windows AppContainer SID, granted it access only to disposable probe directories, and attempted to start a restricted child process. `CreateProcessW` failed with `WinError 2` before a child started. This did not establish an AppContainer sandbox. The disposable probe directories and script were removed. No system permissions or personal files were changed.

Since there is no proven OS-enforced local boundary and no restricted-process smoke test passed, no incumbent or optimized model trial was started. The previous Docker-based attempts remain the only held-out artifacts: 12 scheduled per policy, zero model executions, 24 infrastructure failures, and gate decision `rejected_infrastructure`. There is no valid held-out success rate, no evidence of generalization, and no deployment approval. The incumbent remains active. The prior 608-pass/four-skip focused suite and 19 passing repository checks cover the earlier Docker implementation; they do not verify a Docker-free backend.

### Isolation verification status

| Check | Result | Evidence |
|---|---|---|
| Repository and source access blocked | Not verified | No restricted child process started; local `cwd` alone is insufficient. |
| Hidden validator access blocked | Not verified | No process boundary was established. |
| Parent/absolute path escape blocked | Not verified | No process boundary was established. |
| Symlink/junction escape blocked | Not verified | No process boundary was established. |
| Subprocess escape blocked | Not verified | AppContainer `CreateProcessW` failed with `WinError 2`; no child test ran. |
| Cross-trial access blocked | Not verified | No restricted trial executed. |
| Authorized task operations work | Not verified | No restricted-process smoke test executed. |
| Network restricted while controller remains online | Not verified | No restricted process existed to test. |

### Held-out comparison and promotion

| Metric | Incumbent | AVO optimized |
|---|---:|---:|
| Scheduled trials | 12 | 12 |
| Model executions | 0 | 0 |
| Valid completed trials | 0 | 0 |
| Task passes / failures | Not applicable | Not applicable |
| Infrastructure failures | 12 | 12 |
| Valid success rate | Not available | Not available |
| Regressions | Not measurable | Not measurable |

The promotion gate's recorded decision remains **`rejected_infrastructure`**; it is not a performance comparison. The AVO policy did not receive deployment approval and the incumbent stays active.

### Reproduction and next requirement

There is currently no supported Docker-free backend selector or restricted-local smoke-test command. The Docker attempt can be inspected with:

```powershell
.venv/Scripts/python.exe -m bench run --candidate evolve/artifacts/candidate-000 --split heldout --repeat 3 --out evolve/state/workflow-policy-promotion-20261212/incumbent-docker-reproduction --timeout 180 --max-steps 10 --provider openai-codex --model gpt-6-luna
.venv/Scripts/python.exe -m bench run --candidate evolve/artifacts/workflow-v1/candidate-001 --split heldout --repeat 3 --out evolve/state/workflow-policy-promotion-20261212/optimized-docker-reproduction --timeout 180 --max-steps 10 --provider openai-codex --model gpt-6-luna
$env:HERMES_BENCH_ALLOW_HELDOUT='1'
.venv/Scripts/python.exe -m bench.promotion evolve/state/workflow-policy-promotion-20261212/incumbent-docker-reproduction evolve/state/workflow-policy-promotion-20261212/optimized-docker-reproduction --out evolve/state/workflow-policy-promotion-20261212/promotion.json
scripts/run_tests.sh bench/tests tests/evolve tests/tools/test_docker_network_config.py --file-retries 0 -j 4
python scripts/check
```

Those commands reproduce the Docker-bound path and infrastructure rejection; they do not select `restricted_local`. A future evaluation needs an available OS sandbox whose child-process, filesystem, environment, and network boundaries pass real escape probes, followed by a live smoke test and all 24 matched trials. Until then, do not run held-out evaluation through the unrestricted local terminal.

## Exploratory local execution and matched comparison (2026-12-12)

The Docker-free mode is now an explicit `bench explore --mode exploratory_local --confirm-non-isolated` path. It reuses Hermes live execution with Docker terminal mode disabled, provides only the file and terminal tools, injects the candidate policy for that trial, and uses a unique temporary `HERMES_HOME` and fresh task workspace outside the checkout. The controller freezes synthetic task fixtures and their manifest before execution, retains validators outside the agent workspace, collects generated outputs, validates them in the controller, and records reports, trajectories, and audit summaries. The formal `bench run` path remains Docker-backed and fail-closed. No fallback between modes was added.

Every report records `execution_mode=exploratory_local`, `isolation_enforced=false`, and `promotion_eligible=false`. The promotion gate now requires explicit isolated-Docker provenance, so missing, mixed, or exploratory provenance is rejected; strong exploratory scores cannot satisfy it. The incumbent remains the active fallback. No sealed held-out task material was used. The exploratory suite is synthetic and has manifest SHA256 `dabaeed11076375205da16d629196c0d2af4439edccd304443bda6693660f032`.

### Live smoke

One real Hermes smoke run passed `explore-release-queue` using provider `openai-codex`, configured model `gpt-6-luna`, and the existing Codex OAuth. It made 9 model API calls, used the incumbent policy, executed without Docker, and passed the independent validator. The report, output, trajectory, and audit are under `evolve/state/avo-exploratory-20261212/smoke/smoke/`. Its provenance says non-isolated and promotion-ineligible. The trajectory showed no detected path or tool leakage; as with all local audits, this is not proof that leakage was impossible.

### Matched results

The frozen 4-task suite was run three times per task for both policies (24 total trials), using the same provider/model, tools, prompts, fixture state, 10-step maximum, 180-second timeout, and scoring rules. Policy order was randomized within each matched task/repeat pair. Both candidates received 12 actual model executions; neither policy was edited during evaluation.

| Metric | Incumbent | AVO optimized |
|---|---:|---:|
| Scheduled trials | 12 | 12 |
| Actual model executions | 12 | 12 |
| Completed exploratory trials | 12 | 12 |
| Tasks passed | 8 | 7 |
| Tasks failed | 4 | 5 |
| Infrastructure failures | 0 | 0 |
| Detected leakage incidents | 0 | 0 |
| Inconclusive audits | 12 | 12 |
| Exploratory success rate | 66.7% | 58.3% |

| Task | Incumbent passes | Optimized passes | Difference (pass rate) |
|---|---:|---:|---:|
| `explore-ledger-summary` | 3/3 | 3/3 | 0 pp |
| `explore-release-queue` | 2/3 | 2/3 | 0 pp |
| `explore-service-windows` | 3/3 | 2/3 | -33.3 pp |
| `explore-single-value-report` | 0/3 | 0/3 | 0 pp |

Overall difference was **-8.3 percentage points** for the optimized policy. It improved no task and regressed on one. Repeat-level suite pass rates were 50%, 75%, and 75% for the incumbent versus 75%, 75%, and 25% for optimized; the small sample shows substantial run-to-run variability. The exploratory result does not suggest transfer of the training improvement (4/12 to 8/12); on this suite, the incumbent scored one additional pass. This is preliminary evidence of degradation, not a formal generalization result.

Failure review: both policies failed the queue task once on an independent assertion. The optimized policy failed one service-windows repeat with a Python `SyntaxError` (“unexpected character after line continuation character”), consistent with an incorrect generated edit; the incumbent passed all three. Both policies failed all single-value-report repeats. Recorded assertions included “add a regression test” and mismatched primary-cause/first-action values, indicating unmet output/content constraints; the optimized wording did not resolve the constrained single-value weakness. There were no infrastructure errors, timeouts, or detected leakage events. The audit classified all 24 runs as `inconclusive_audit` because terminal or subprocess behavior outside recorded tool calls cannot be completely observed.

The policy content hashes were:

- Incumbent `evolve/artifacts/candidate-000/policy.md`: `aa783c74df8dbf44871aaba2766179f337b9ff7ab2ab714cab18f1f00f1e3316`.
- AVO optimized `evolve/artifacts/workflow-v1/candidate-001/policy.md`: `b3d2540b483b92242de9017c803e9af38476304fb6e0e63a9d26b2788bd98c27`.

The trial-level reports, trajectories, collected outputs, and audits are in `evolve/state/avo-exploratory-20261212/comparison/{incumbent,optimized}/`; paired outcomes and execution order are in `comparison.json` and `execution_order.json`. Exploratory evidence cannot authorize deployment. The independent promotion gate remains restricted to complete, explicitly eligible isolated-Docker evidence, and the incumbent remains active.

### Limitations and reproduction

The temporary directories are not an OS security boundary. The agent process can potentially access host files or services through local execution; trajectory auditing cannot prove absence of such access, and zero detected leakage is not a security claim. Tasks are synthetic, only four task types with three repetitions each were used, model behavior is variable, and the local tool/runtime setup differs from formal Docker isolation. These results must not be described as research-grade evidence or used for promotion.

From the repository root in PowerShell, the smoke and complete matched comparison can be repeated with:

```powershell
.venv\Scripts\python.exe -m bench explore --mode exploratory_local --confirm-non-isolated --incumbent evolve/artifacts/candidate-000 --optimized evolve/artifacts/workflow-v1/candidate-001 --out-root evolve/state/avo-exploratory-20261212/smoke --repeat 3 --seed 42 --timeout 180 --max-steps 10 --provider openai-codex --model gpt-6-luna --smoke-policy incumbent
.venv\Scripts\python.exe -m bench explore --mode exploratory_local --confirm-non-isolated --incumbent evolve/artifacts/candidate-000 --optimized evolve/artifacts/workflow-v1/candidate-001 --out-root evolve/state/avo-exploratory-20261212/comparison --repeat 3 --seed 42 --timeout 180 --max-steps 10 --provider openai-codex --model gpt-6-luna
```

The second command runs both policy conditions with matched fixtures and writes each policy's trajectories and audit evidence. For formal evaluation on a machine with working isolation, prepare the repository's pinned PM development and test environments, install Docker, and make the configured benchmark sandbox image available. Configure the provider through the existing Hermes profile and OAuth flow; do not place credentials in commands or reports. Then run the unchanged formal commands, substituting output directories as desired:

```powershell
.venv\Scripts\python.exe -m bench run --candidate evolve/artifacts/candidate-000 --split heldout --repeat 3 --out evolve/state/formal-avo/incumbent --timeout 180 --max-steps 10 --provider openai-codex --model gpt-6-luna
.venv\Scripts\python.exe -m bench run --candidate evolve/artifacts/workflow-v1/candidate-001 --split heldout --repeat 3 --out evolve/state/formal-avo/optimized --timeout 180 --max-steps 10 --provider openai-codex --model gpt-6-luna
$env:HERMES_BENCH_ALLOW_HELDOUT='1'
.venv\Scripts\python.exe -m bench.promotion evolve/state/formal-avo/incumbent evolve/state/formal-avo/optimized --out evolve/state/formal-avo/promotion.json
```

Only the formal isolated run and its independent promotion decision can provide deployment evidence. Do not pass exploratory report directories to promote a candidate.

### Verification

The canonical benchmark/evolution test runner completed **616 passed, 0 failed, 4 skipped** across 31 test files, including the exploratory execution and promotion-gate tests. `python scripts/check` completed **19 checks, 0 blocking failures, 4 existing advisories**. `git diff --check` passed. On Windows, the test runner was invoked through Git Bash with `HERMES_PYTHON` set to the repository's PM-built `.venv` interpreter; no direct `pytest` invocation was used.

The [next integration and efficiency report](../docs/team-b/efficiency_optimization.md) records
provider token counts, paired general-policy and Prime-procedure development decisions, the
six-arm exploratory comparison, and learning overhead.
