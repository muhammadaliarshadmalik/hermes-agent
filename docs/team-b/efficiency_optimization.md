# AVO efficiency and integration report

**The live pilots found no correctness-preserving token savings.** The general policy candidate
that reached evaluation used 2.1% more tokens. Both variations of the archived Prime proposal
also used more tokens. All four proposed candidates were rejected. The original general policy
and the previously validated Prime guidance remain the fallbacks. No new artifact was published.

[Per-attempt measurements, candidate patches and decisions](evidence/efficiency_2026-12-13.json) ·
[Archived Prime proposal used as the seed](evidence/efficiency_prime_seed.json)

## Integration

| Reference | Commit |
| --- | --- |
| Team A main, confirmed against GitHub | `9f3d2ac84091e7da11267b1416c1b835b12b355f` |
| Requested Team B base, confirmed against GitHub | `cc2a136e546a2966d2ebb4d03dff053bb7c06fec` |
| Team B sibling containing the latest applicability and publication patch series | `e72adf03034ac5c910d02f1a526f72666705e8e1` |
| Original Hermes control | `d1b46d718ffe675427928eff7e5fff69bcb4519b` |

The delivery branch is `codex/avo-efficiency-integration` from the requested Team B base. The
sibling branch diverges at `b7946d84f720d62e1597bbfc2315b1c3a4e9dcff`. The existing compatibility
series applied in order to a clean Team A archive. It comprises `prime-avo.patch`,
`prime-avo-publication.patch`, `prime-applicability.patch`, `prime-publication-independence.patch`
and `prime-intent-filter.patch`. The 31 patched Team A learner and plugin-review tests passed,
including real loopback review and publication, manual and automatic triggers, applicability,
persistence, retrieval, and rollback coverage. More targeted tests on the Team B branch cover
context construction and existing fallback and promotion behavior. The six-arm replay and exact
Team A control exercised runtime guidance retrieval using Codex OAuth and local Rust daemons.
[Team A pin](https://github.com/shozabhaider234-wq/harmes-fork/commit/9f3d2ac84091e7da11267b1416c1b835b12b355f)
[Team B patch series and historical reports](https://github.com/muhammadaliarshadmalik/hermes-agent/tree/e72adf03034ac5c910d02f1a526f72666705e8e1/docs/team-b)

Rust memory records are stored in SQLite through `memd/crates/memcore/src/sqlite.rs`. Prime's
Python store remains authoritative for proposals, scoped versions, the active pointer, session
retrieval receipts and rollback at `<HERMES_HOME>/learning/prime.json`. The store uses locking
and atomic replacement. Efficiency trials used the existing procedural artifact envelope and
preserved its original scope, version reference and evidence IDs. The standalone evaluator
produces evidence for Prime. Live automatic Prime reviews still use the existing publication
path and its correctness gate. Its leaf evaluator lacks provider-verified token receipts for
the efficiency gate. No storage migration or main-branch merge was required.

### Previous findings checked

- Historical training was 4/12 to 8/12 with zero majority-status regressions. The earlier B0
  unseen comparison went from 9/9 to 8/9, and AB2 went from 8/9 to 7/9. The historical batching
  policy was an internal training winner. Its formal evaluation had infrastructure failures,
  and the incumbent remained authoritative. Local evidence includes
  `evolve/state/workflow-ceiling-20261210-115651/` and
  `evolve/state/closeout-20261210-114628/`. [Historical run report](../../memd/PRIME_LEARNING.md)
- The later exploratory incumbent passed 8/12 and the batching policy 7/12. Both arms recorded
  zero infrastructure failures. All 24 trajectory audits were inconclusive, with zero detected
  leakage. Checked against the local comparison and arm summaries in
  `evolve/state/avo-exploratory-20261212/comparison/`.
- The sibling follow-ups document live Prime procedural learning and no demonstrated incremental
  gain from AVO on naturally generated procedures. The independent workspace report records 6/6
  in each of H0, H1, A0 and AB1. Its 24 original trial files under
  `evolve/state/independent-transfer-20261209` were unavailable in this checkout. That
  comparison is historical report evidence. The reported 616 passed, 4 skipped and 19 checks
  passed are from the earlier Team B checkout.
  [Publication follow-up](https://github.com/muhammadaliarshadmalik/hermes-agent/blob/e72adf03034ac5c910d02f1a526f72666705e8e1/docs/team-b/procedural_effectiveness_final_followup.md)
  [Independent workspace report](https://github.com/muhammadaliarshadmalik/hermes-agent/blob/e72adf03034ac5c910d02f1a526f72666705e8e1/docs/team-b/workspace_learning.md)

## Objective and measurement

`correctness_only` remains the default. The YAML configuration opts into
`correctness_preserving_efficiency`, a primary metric, a minimum reduction and a minimum of
three matched repeats. The gate checks fixtures, settings, execution mode, provider/model and
mandatory outcomes. A correctness improvement uses the existing minimum gain and protected
majority rules. An efficiency-only tie preserves every previously passing matched task
execution. The final gate requires an aggregate and median repeat reduction above the
threshold, with positive savings in every repeat. The median condition prevents one expensive
incumbent repeat from carrying a decision. A separate held-out Docker promotion gate requires
matching provenance and all sealed cases to pass in the efficiency-only branch.

The pilot used three copies of the invoice reconciliation task and passed all three. The
repeats took 46,216, 31,378 and 31,657 tokens, with 8, 6 and 6 model step and tool starts
respectively. Mean cost was 36,417 tokens and sample SD was 8,487 tokens. The observed spread
informed a 20% aggregate threshold with positive savings in every repeat. The median check was
added after the pilot runs started. Reapplying it changes none of the observed decisions
because each candidate had already failed a preceding gate. The frozen primary metric was
total input plus output tokens. Cached input is a subset of input. The receipt carries a
separate cached field when the provider reports it.

The team uses ScoreReport v1 for correctness and version-independent `usage/` sidecars for
measurement. The new runner records response-reported model identity, provider route, input,
output, cached input, model responses, tool starts, step budget usage, duration and outcome.
An unmeasured total is null. The older pinned runtimes expose route identity and exact input
and output counts in their API-call logs. Their response-reported model and per-trial cached
input were unavailable in this replay. Reported totals cover the observed top-level responses.
Underlying HTTP retries that produced no response usage and incidental auxiliary tasks are
outside those totals. Consecutive identical tool invocations are an observable proxy for
redundancy. Tool names and paths stay in the local trajectories. Task duration is secondary.

Development validators inspect the actual deliverable and run submitted regression tests.
A controlled test confirms that the same correct outputs pass after a direct route or
additional inspection, while the seeded shortcut plus an empty regression test fails. The
validators measure independently reproducible state and test behavior. Where the agent's own
verification invocation is only visible in a trace, that evidence is retained separately.

## General policy optimization

The run started with the original `candidate-000`. Four development workflows ran with three
repeats, 12 steps, 120 seconds per trial and up to three repeat workers. Each trial used a fresh
external workspace and an ephemeral policy injection recorded by content hash. Codex OAuth
resolved `openai-codex/gpt-6-luna` in all scored runs. Two generations completed.

| Candidate | Task success | Execution tokens | Tokens/attempt | Tokens/success | Tool calls | Decision |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Incumbent | 10/12 | 481,092 | 40,091 | 48,109 | 94 | Baseline |
| 001 | — | — | — | — | — | Rejected by patch validation before execution |
| 002 | 11/12 | 491,229 | 40,936 | 44,657 | 92 | Rejected for insufficient correctness gain |

Candidate 002 gained one pass against a requirement of three. All failures were on inventory
reservations. It recovered two earlier failures and lost the third paired repeat. Sample SD
across repeat means was 3,376 tokens for the incumbent and 10,206 for candidate 002. Lower
tokens per success reflect the isolated additional pass despite higher tokens per attempt.

## Prime procedural optimization

The seed was the Python-import procedure captured before variation in a prior live Prime
review. Its three evidence references are present in the archived labeled source experiences.
The original and both text-only refinements saw the same three fixture cases across three
repeats, with an eight-step limit and 90 seconds per trial. The host used fresh workspaces and
deterministic validators. This was a replay of a naturally generated proposal. It did not
train Prime again or drive its production publisher. A new bounded agentic-repair run was
**NOT RUN**. In particular, the text-only measurements do not estimate inner agentic repair
cost or effect.

| Artifact | Correctness | Tokens | Tokens/attempt | Tokens/success | Token reduction vs original | Decision |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Original Prime proposal | 7/9 | 132,743 | 14,749 | 18,963 | — | Retained as development fallback |
| Text variation 001 | 7/9 | 133,356 | 14,817 | 19,051 | −0.46% | Paired correctness regression |
| Text variation 002 | 8/9 | 138,696 | 15,411 | 17,337 | −4.49% | Insufficient correctness gain |

The interpreter case accounted for all failures. Variation 001 gained the second repeat and
lost the third. Variation 002 gained one pass, below the three-pass threshold. The repeat
mean token SDs were 1,575, 1,535 and 929. Duration averaged 18.3, 14.8 and 17.9 seconds
respectively. No new AVO procedure qualified.

## Independent exploratory comparison

Three fresh, text-only task cases covered an in-scope import diagnosis, an unrelated request
and a SQLite migration decision, each with an objective JSON validator. All six arms received
the same case prompts and scored three repeats. They used separate learning profiles, the
same requested route, eight steps and an 85-second limit. Each scored trial made one model
response and zero tool calls, which limits discrimination on tool efficiency. H0 and B0 enabled
native learning during three preparation cases and recorded zero learning-tool starts. No
native artifact write was observed. A0 and AB1 replayed independently archived, previously
validated Prime stores. AB1 retained an original Prime procedure. A0, AB1 and AB2 use the
integrated port, with a separate check against exact Team A below. B0 and AB2 used the
pre-existing general incumbent because no new candidate qualified. A0, AB1 and AB2 all
retrieved a version-1 artifact in each scored session. That includes off-scope prompts in
this replay's legacy profile. Applicability patch tests cover fixture exclusions separately.

| Configuration | Success | Tokens/attempt | Tokens/success | Tool calls/attempt | Agent steps/attempt | Repeat-mean token SD |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| H0 · Original Hermes with native learning enabled | 6/9 | 1,005 | 1,508 | 0 | 1 | 2 |
| H1 · Original Hermes without learning | 6/9 | 1,032 | 1,548 | 0 | 1 | 19 |
| A0 · Team A integration, Prime only | 9/9 | 1,090 | 1,090 | 0 | 1 | 2 |
| AB1 · Prime + AVO integration, original Prime guidance | 9/9 | 1,117 | 1,117 | 0 | 1 | 10 |
| B0 · Original Hermes, incumbent general policy | 6/9 | 1,044 | 1,567 | 0 | 1 | 22 |
| AB2 · Combined integration, both fallbacks | 9/9 | 1,165 | 1,165 | 0 | 1 | 31 |

The separately archived exact Team A runtime passed 8/9 at 1,130 tokens/attempt and
1,272 tokens/success, with one model response and zero tool calls per case. Its first launch
stopped at profile binding before any trial. The retry bound the single profile through the
pin's supported runtime and completed all nine trials. The integrated controls and the exact
Team A control scored higher than H0 in this small pilot, which cannot establish broader
superiority. A0 versus AB1 and AB1 versus AB2 show no token saving. H0 versus B0 tied on
correctness, and B0 spent 39 more tokens per attempt. H0 versus AB2 changes several system
components and used more tokens per attempt. The scored rows completed with zero trial
infrastructure failures.

An early original-Hermes replay resolved the agent from the archive but could resolve provider
code from the Team B checkout. The table uses the replacement runs, which recorded and
verified both import origins against the unmodified archive. The early receipt set is kept
separately. One early H0 process raised a Windows log-lock cleanup error after writing all
nine receipts. The runner now releases its profile log handlers before cleanup.

## Learning overhead and amortization

| Stage | Provider-reported tokens |
| --- | ---: |
| General incumbent profiling and all candidate development evaluations | 972,321 |
| General AVO variation, including the rejected patch | 3,157 |
| Procedural seed profiling and both candidate evaluations | 404,795 |
| Procedural AVO variation | 2,862 |
| **Measured AVO learning total** | **1,383,135** |
| Six-arm exploratory task execution | 58,079 |
| **Measured combined total for those two sets** | **1,441,214** |

Each development evaluation includes failed task attempts. The candidate-only portion of AVO
learning, excluding incumbent and seed profiling, was 769,300 tokens. The calibration run
used 109,251 tokens and the separate exact Team A reference used 10,173 outside the combined
total. The six-arm preparation cases added 29,726 observed tokens across H0, H1 and B0.
The excluded early Hermes replay used 27,806 scored-task tokens and 29,606 preparation tokens.
Historical Prime extraction and review costs remain unavailable for the frozen profiles.
There were no candidate evaluation retries in these completed development runs. The failed
preflight and the exact Team A initial launch had no scored model execution. No inner agentic
repair, model-generated benchmark, or formal promotion evaluation was run this iteration.

**No positive break-even point was demonstrated.** The evaluated general candidate spent 845
additional tokens per attempt. Both refined procedure trials spent more than the original and
no candidate qualified for deployment. The calculation uses additional learning cost divided
by comparable per-task savings, rounded up, only when savings are positive and paired task
outcomes are preserved.

## Promotion and conclusions

| Question | Status | Result |
| --- | --- | --- |
| Integration compatibility | VERIFIED | Five patches applied to the confirmed Team A head. Targeted tests passed. Live controls exercised retrieval and matching route configuration. |
| Efficiency acceptance mechanism | VERIFIED | Repeated savings on a perfect baseline pass the automated contract. Missing usage, a paired regression, a low reduction and an outlier-driven result fail. |
| Live correctness-preserving optimization | NOT DEMONSTRATED | Neither optimization run produced a qualifying candidate. |
| Improvement to a Prime artifact | NOT DEMONSTRATED | Both refinements spent more tokens. Prime retained existing publication authority. |
| General-policy execution savings | NOT DEMONSTRATED | The evaluated candidate spent more per attempt and was rejected. |
| Efficiency transfer | NOT DEMONSTRATED | The six-arm pilot measured incumbent and previously validated fallback behavior. |
| Outperformance versus original Hermes | INCONCLUSIVE | A small text-only pilot was close to the correctness ceiling, and runtime and training histories differ across the arms. |
| Recovery of learning cost | NOT DEMONSTRATED | No qualifying positive savings from which to project amortization. |
| Formal verification and deployment | BLOCKED | Docker's engine pipe was unavailable. Sealed suites remained closed for this iteration. Every new live comparison was non-isolated. |

The workflow and procedural development audits were inconclusive and reported zero detected
leakage. The six-arm replay provides matched outcome and usage evidence on synthetic prompts
and no host isolation proof. The original fallback remains active. Live automatic
efficiency-aware Prime review, complete historical Prime cost accounting, bounded agentic
variation and a formally isolated transfer measurement remain incomplete.

## Reproduction

Run from the Team B checkout with the PM-built interpreter and an already signed-in Hermes
Codex profile. Output paths must be fresh. The following uses the checked-in development
configuration. Leave `HERMES_BENCH_ALLOW_HELDOUT` unset throughout exploratory work.

```powershell
$py = '.venv/Scripts/python.exe'
& $py -m bench run --candidate evolve/artifacts/candidate-000 --split train --train-suite workflow --task-id train-workflow-invoice-reconciliation --repeat 3 --max-steps 10 --timeout 100 --provider openai-codex --model gpt-6-luna --confirm-non-isolated --out evolve/state/repro-efficiency-pilot
$bootstrap = 'from agent.ssl_verify import install_truststore; install_truststore(); from evolve.__main__ import main; raise SystemExit(main())'
& $py -c $bootstrap --provider openai-codex --model gpt-6-luna --train-suite workflow --repeat 3 --workers 3 --generations 2 --timeout 120 --max-steps 12 --objective-config bench/config/avo_efficiency_development.yaml --confirm-non-isolated --out evolve/state/repro-efficiency-workflow
& $py -c $bootstrap --provider openai-codex --model gpt-6-luna --procedure docs/team-b/evidence/efficiency_prime_seed.json --family python-imports --repeat 3 --generations 2 --timeout 90 --max-steps 8 --objective-config bench/config/avo_efficiency_development.yaml --confirm-non-isolated --out evolve/state/repro-efficiency-procedure
& $py -m evolve.measurement --execution evolve/state/efficiency-six-arm/H0/unseen --learning evolve/state/efficiency-workflow-dev
```

The persisted variation-usage JSONL is available in new runs. This iteration's launched
workers predated that writer. Their lineage has the per-candidate variation totals used above.
The checked-in evidence includes receipt-level timing and usage, all outcomes, patches for
the evaluated variations, and frozen candidate policy hashes. Full raw logs, audit files,
isolated-profile receipts, generated outputs and lineage are available in the local
`evolve/state/efficiency-measurement-pilot`, `efficiency-workflow-dev`,
`efficiency-prime-procedure-dev`, `efficiency-six-arm`, `efficiency-pinned-replay` and
`efficiency-team-a-reference-retry` directories.

For exploratory replay, extract original Hermes with
`git archive --format=zip --output=original.zip d1b46d718ffe675427928eff7e5fff69bcb4519b`.
Run `python -m bench.continual --configuration H0 --original <archive-directory>
--efficiency-transfer . --repeat 3 --max-steps 8 --timeout 85 --out <fresh-output>`, substituting
H1 or B0 for the other original arms. Pass `--general-policy evolve/artifacts/candidate-000/policy.md`
for the B0 fallback. For A0, AB1 and AB2 start separate local memd instances with
`memd --tcp 127.0.0.1:<port> --synthetic --store <fresh-arm.sqlite>` and pass
`--memd-endpoint tcp:127.0.0.1:<port>` instead of `--original`. Use
`--efficiency-transfer evolve/state/continual-a0/learning/prime.json` for A0 and
`evolve/state/strategy-p2/learning/prime.json` for AB1 and AB2. AB2 also takes the B0 incumbent
policy. These two frozen profiles are local historical inputs. For the supplemental exact
Team A replay, use `--prime-source <Team-A-archive-directory>`.

To verify the integration series, export those five patches and the sibling's `evolve/` and
`bench/` directories from `e72adf03034ac5c910d02f1a526f72666705e8e1` into a separate
Team A archive. Run `git apply --check` and `git apply` for each patch in the listed order.
Then run `scripts/run_tests.sh memd/tests/test_prime_learning.py
tests/plugins/memory/test_prime_review_e2e.py` from the patched checkout.

Team B's regression command was `scripts/run_tests.sh tests/evolve bench/tests memd/tests
tests/agent/test_turn_usage_log_line.py tests/agent/test_codex_usage_attribution.py`.
It reported 695 passed, 0 failed, 11 skipped and 0 errors. The patched Team A tests reported
31 passed, 0 failed, 0 skipped and 0 errors. The repository check `python scripts/check`
reported 19 checks passed with four existing advisories. The Git whitespace check passed.
