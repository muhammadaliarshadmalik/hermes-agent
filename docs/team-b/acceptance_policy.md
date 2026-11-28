# Acceptance Policy Design Note (B2)

Save as `docs/team-b/acceptance_policy.md`. Author: B2. Status: **Proposed**, to be agreed with B1 and frozen before the first evolution run. This note settles decision D12 (acceptance rule) and part of D13 (errors and timeouts) and D14 (noise threshold) in `docs/team-b/decision_log.md`.

Labels: **[README]** = stated by the Team B README. **[B1]** = stated in B1's locked answers. **[Proposed]** = B2's recommendation, not yet agreed. **[Open]** = needs a decision or data.

---

## 1. What this note decides

When the variation agent proposes a candidate, the loop must answer one question: **accept it (it becomes the new parent) or reject it (the parent stays)?** This note defines:

1. The **main metric** the decision uses.
2. How **errors and timeouts** are treated.
3. The **regression guard**.
4. How much a candidate must **improve**, and what happens on **ties**.
5. What is **recorded** for every decision.
6. What the **held-out set** may and may not do.

The rule is written down before any evolution run and is **never tuned after looking at candidate results or held-out results** [README].

## 2. What the README requires

- A pre-declared main metric must improve enough [README].
- No unacceptable regression on tasks that previously passed [README].
- Thresholds are not tuned on held-out results [README].
- Official measurements use at least 3 repeats and report mean and spread [README].
- Tokens, steps, time and learning cost are tracked as extra measures [README].
- Every candidate, accepted or rejected, is recorded in the lineage [README].

The README does **not** define the exact metric, the tolerance, the tie policy, or the improvement margin. Everything below those four is a proposal.

## 3. Inputs this policy relies on (from B1, confirmed in his latest replies)

- Each task run produces a `ScoreReport` with `outcome` of `passed`, `failed`, `error` or `timeout`. `passed` is true only for `passed`. Score is 1.0 for a pass and 0.0 otherwise [B1].
- **Reports layout:** one JSON file per task run at `reports/<task_id>__rN.json`, repeats numbered from 1. A `--repeat 1` run writes `reports/<task_id>.json` with **no suffix, which means repeat 1**. No task id contains `__`, so names parse unambiguously. There is no repeat field in `ScoreReport` [B1].
- **Exit codes** (final since commit `c6141da1fd`): 0 = no task error or timeout (tasks may still fail). 1 = at least one task error or timeout; all reports and `summary.json` are still written. 2 = abort (bad arguments, held-out gate, invalid bundle, unknown task id). A run killed midway writes no `summary.json`: **no evidence** [B1].
- **`summary.json`:** `finished_at` marks a completed run. `partial` is true only when `--task-id` was passed (a subset of the split): **a partial run is no evidence for accept or reject**, though it is fine for sanity runs. `error_or_timeout` is the integer number of reports (across all repeats) with outcome error or timeout. `candidate_hash` uses the agreed `sha256:<hex>` form [B1].
- **Error attribution** (merged, commit `809da60de2`): `failure_reason` for outcome `error` starts with `[hermes]` (exception from the agent run, including provider problems such as rate limits, outages and auth), `[harness]` (workspace, validator, infrastructure) or `[mock]` [B1].
- **Baseline measurements:** `--repeat 3` on train; B1 shares per-task pass rate, standard deviation and a `flaky` flag once a baseline exists [B1].
- **Determinism:** `AIAgent` has no seed or temperature parameter, so `--seed` only affects `--mock` and **temperature 0.0 is not enforced**. Runs are not reproducible; B1 will test `request_overrides` on the first live run [B1].
- **Timeouts** are decided by elapsed time against the budget, so a CPU-noise timeout looks the same as a candidate-caused one; `time_seconds` is in every report [B1].
- **Held-out gate:** train never touches the held-out manifest; held-out needs `HERMES_BENCH_ALLOW_HELDOUT=1`; a violation exits with code 2 [B1].
- **Environment:** native Windows. No model is configured yet on either side, so nothing live has run [B1].
- **Decisions are B2's.** B1 provides measurements only; reruns happen in B2's layer, not in the runner [B1].

## 4. Definitions

| Symbol | Meaning |
|---|---|
| N | Number of train tasks |
| R | Repeats per evaluation, at least 3 (same R for parent and candidate) |
| task-run | One task in one repeat |
| passes(c, t) | Number of repeats in which candidate c passed task t |
| total(c) | Sum of passes(c, t) over all train tasks (an integer from 0 to N times R) |
| S_r(c) | Number of tasks candidate c passed in repeat r |
| mean_S(c) | total(c) divided by R: the average number of tasks passed per repeat |
| PASS status | A task has PASS status for candidate c if passes(c, t) is at least the majority of R (for R = 3, that is 2 or more) |
| parent | The current accepted candidate, evaluated under identical conditions |

**Compute everything from `outcome`, never by averaging the `score` field.** Error and timeout reports have score 0.0, so a plain average would silently treat errors and timeouts as failures without telling you how many there were.

## 5. Main metric [Proposed]

**Main metric: total passed task-runs on the train split, `total(c)`, over R repeats.**

- Equivalent to the mean train pass rate over all task-runs, but kept as an integer so comparisons are exact and free of rounding errors.
- Errors and timeouts count as failures in `total` for **both** parent and candidate (conservative and symmetric). A candidate cannot gain by crashing or timing out on hard tasks.
- Also reported, never used to decide: the **completed-task pass rate** (passed divided by passed plus failed) and the **error and timeout counts**.

## 6. Errors, timeouts and incomplete runs [Agreed with B1]

What counts against a candidate: outcome `failed` and outcome `timeout`. Outcome `error` says nothing about the policy, because errors include provider problems (rate limit, outage, auth) that carry the `[hermes]` prefix, so errors are handled separately.

1. **Errors: rerun once, then crashed.** Every task run with outcome `error` is rerun one time, by B2's layer (the runner does not rerun, because B1's aggregates and flaky flags assume exactly one report per task per repeat). If the rerun completes, its outcome replaces the error. **If any error remains, the candidate is recorded as `crashed` and is not judged**: `evaluation_status` is `crashed`, `accepted` is false, `score` is null, and the reason is `crashed_infrastructure`. This applies to `[hermes]` and `[harness]` errors alike.
2. **Timeouts are not rerun.** They count as failures. Rerunning only some outcomes would hide noise and favor candidates; the same rule applies to parent and candidate. A timeout caused by CPU noise (for example a leftover Windows process) looks the same as a candidate-caused one, so B1's `time_seconds` and the noise measurements are what show how often it happens.
3. **Incomplete runs.** A run with no `summary.json` (killed midway, exit code 2) is no evidence. Rerun the whole evaluation once; if it is incomplete again, record the candidate as `crashed` with reason `crashed_incomplete_run`, even if no reports exist at all.
4. **Partial runs** (`partial: true`, a `--task-id` subset) are never used to accept or reject. They are for sanity checks only; `decide` refuses them.
5. **Parent reliability.** The parent's evaluation must be complete, not partial, and free of `error` outcomes; otherwise it is re-evaluated before any candidate is judged. A parent with timeouts is fine.
6. Parent and candidate must be evaluated under identical settings. If the environment, model or timeout changes, the parent is re-baselined first.

**Retired:** the earlier 20 percent infrastructure cap. It is replaced by the rule above, which is simpler and stricter for errors and gentler for timeouts.

## 7. Regression guard [Proposed, rule from README]

- A task is **previously passing** if it has PASS status for the **parent**.
- A **regression** is a previously passing task that does **not** have PASS status for the candidate.
- **Tolerance: zero.** Any regression rejects the candidate, even if its total is higher.
- **Exemption list [Open]:** after B1 measures baseline noise, tasks B1 flags `flaky: true` in the baseline summary may be listed as exempt from the guard. The list is written down and committed **before** evolution starts and is never edited afterwards. Default until B1's data arrives: empty list, so every PASS task is protected.

Limitation, stated honestly: a task that goes from 3 passes to 2 out of 3 keeps PASS status, so it is not a regression. That drop still lowers `total`, so the improvement test in section 8 accounts for it.

## 8. Improvement threshold and ties [Proposed]

A candidate must beat the parent by more than noise:

**Accept only if `total(candidate) - total(parent)` is at least `ceil(T * R)`**, where

**T = max(1, 2 * s)** tasks per repeat, and **s** is the sample standard deviation of S_r across the R repeats of the **baseline** (version 0), supplied by B1 and fixed before evolution starts.

- Until B1's noise data exists, use **T = 1**: the candidate must pass at least one more task per repeat on average, which is R more task-runs in total.
- **Ties and anything below the threshold are rejected.** A candidate that merely equals the parent does not replace it.
- **Secondary metrics never rescue a rejected candidate** (no accepting a tie because it uses fewer tokens). This keeps the rule simple and hard to game.
- A candidate whose **policy text hash** (`policy_hash`) equals the parent's or an earlier candidate's is rejected as a duplicate without evaluation. The directory hash cannot be used for this, because `bundle.json` holds a different `candidate_id` and `parent_id` for every candidate.

## 9. Decision procedure

```
decide(parent, candidate):
    1. if scope guard or patch validation fails      -> reject, not evaluated
    2. if policy_hash equals the parent's or any earlier candidate's -> reject (duplicate), not evaluated
       (compare the policy TEXT hash, not the directory hash: bundle.json differs for every candidate)
    3. verify the candidate hash against meta.json    -> if mismatch, abort (data integrity)
    4. evaluate on train, R repeats; rerun outcome=error runs once (not timeouts)
    5. if the run is incomplete or any error remains   -> crashed (partial runs are refused)
    6. regressions = previously passing tasks that lost PASS status
       if regressions not empty                       -> reject (regression)
    7. delta = total(candidate) - total(parent)
       if delta >= ceil(T * R)                        -> ACCEPT
       elif delta == 0                                -> reject (tie)
       else                                           -> reject (not enough improvement)
    8. write the lineage record (always), including rejected and crashed
```

On acceptance the candidate becomes the parent, and its just-measured results become the reference for the next comparison. Each candidate gets one evaluation (R repeats) before the decision.

## 10. Decision reasons and lineage mapping

Use fixed reason codes in `decision_reason` so results can be counted:

| Outcome | `accepted` | `evaluation_status` | `decision_reason` |
|---|---|---|---|
| Accepted | true | completed | `accepted_improved` |
| Regression | false | completed | `rejected_regression: task_07, task_12` |
| Tie | false | completed | `rejected_tie` |
| Below threshold | false | completed | `rejected_insufficient_gain` |
| Any `error` outcome left after the rerun | false | crashed | `crashed_infrastructure` |
| Run with no `summary.json` after one redo (killed midway, exit code 2), even with no reports at all | false | crashed | `crashed_incomplete_run` |
| Scope or patch failure | false | **not evaluated** | `rejected_scope_violation` or `rejected_invalid_patch` |
| Duplicate artifact | false | **not evaluated** | `rejected_duplicate` |
| Baseline (candidate-000) | true | completed | `baseline` |

**Schema gap [Resolved in the lineage draft]:** `evaluation_status` now allows `completed`, `crashed` and `not_evaluated`. A `not_evaluated` record has `accepted` false, a null score and no report references; `artifact_hash` and `policy_hash` may be null only when no candidate directory exists. B1 must approve the schema before the freeze.

## 11. Secondary metrics (recorded, not used to decide)

Per candidate, recorded from the score reports: mean tokens per task-run, mean steps, mean time, error count, timeout count, completed-task pass rate, and the variation agent's learning tokens (already in the lineage).

**Optional budget guard [Proposed, optional]:** reject a candidate whose mean task tokens exceed twice the parent's, labeled `rejected_cost_blowup`. Default: off. Turn it on only if the team agrees before evolution starts.

## 12. Held-out set [README]

- Held-out tasks and results play **no part** in accepting or rejecting a candidate.
- The variation agent never sees them.
- They are run **once at the end**: for version 0 and for the final selected candidate, under identical settings, with the same R.
- Do not evaluate intermediate accepted candidates on held-out data; doing so leaks information into later choices.
- The thresholds in this note (T, the exemption list) are frozen before the final held-out evaluation.

## 13. Worked examples (illustrative numbers only)

Setup: N = 10 train tasks, R = 3 repeats, T = 1 (so the required gain is 3 task-runs). Parent: 26 of 30 task-runs passed (S_r = 9, 9, 8). Tasks 1 to 8 pass 3 of 3, task 9 passes 2 of 3 (PASS status), task 10 passes 0 of 3.

| Candidate | What happened | Totals | Decision |
|---|---|---|---|
| A | Task 10 now passes 3 of 3, nothing else changes | 29, gain 3 | **Accept** (gain meets 3, no regression) |
| B | Task 10 improves to 3 of 3 but task 4 drops to 1 of 3 | 27, gain 1 | Reject: regression on task_04 |
| C | One extra pass on task 10 (1 of 3), nothing else changes | 27, gain 1 | Reject: insufficient gain |
| D | Identical results to the parent | 26, gain 0 | Reject: tie |
| E | A single task run still has outcome `error` after the rerun | not judged | Crashed (`crashed_infrastructure`) |
| F | Patch edits a file outside the allowed scope | not run | Reject: scope violation, not evaluated |
| G | Task 10 improves to 3 of 3 (+3) but task 9 drops from 2 of 3 to 1 of 3 (loses PASS status, -1) | 28, gain 2 | Reject: regression on task_09 (and the gain is also below 3) |
| H | Task 10 improves to 3 of 3 (+3) and task 9 improves to 3 of 3 (+1) | 30, gain 4 | **Accept** |

## 14. Parameters to fix before evolution starts

| Parameter | Proposed value | Owner | Fixed by |
|---|---|---|---|
| R (repeats per evaluation) | 3 | B1 + B2 | Week 3 |
| Main metric | `total` of passed task-runs on train | B2 | Now |
| Regression tolerance | Zero | B2 | Now |
| Improvement threshold T | max(1, 2 * s) tasks per repeat; 1 until B1's data | B1 provides s | Week 3 |
| Tie policy | Reject | B2 | Now |
| Exemption list for unstable tasks | Empty by default | B1 provides data | Week 3 |
| Budget guard | Off | Team | Week 3 |
| Seeds | Same seed list for parent and candidate if Hermes honors seeds | B1 | Week 3 |

## 15. Assumptions and open questions

Answered by B1:
1. Task ids are stable; repeats are numbered from 1 and a `--repeat 1` run has no suffix.
2. `partial` means a `--task-id` subset; `error_or_timeout` is an integer count.
3. Errors carry `[hermes]`, `[harness]` or `[mock]`; B2 reruns errors, not the runner.
4. `AIAgent` has no seed or temperature parameter; temperature 0.0 is not enforced.
5. Windows orphan processes are not handled yet; they can only add CPU noise.
6. Policy size: the runner only enforces a 64 KB backstop, so B2's 8192 bytes is fine.

Still open:
1. The baseline summary (per-task pass rate, standard deviation, flaky flags), needed for the threshold T and the exemption list.
2. How much run-to-run noise appears once a live model runs, and whether R = 3 is enough.
3. Which provider and model both sides will use. **Neither side has one yet.**
4. Whether `request_overrides` can enforce a temperature, and what the provider default is.

## 16. Risks

| Risk | Effect | Mitigation |
|---|---|---|
| Noise looks like improvement | A lucky candidate is accepted and becomes the parent (winner's curse) | Threshold above measured spread; optional confirmation run with fresh seeds before promotion; report held-out results at the end |
| Rule too strict | Few or no candidates are accepted | Report it as a result; tune T only from baseline noise data before evolution, never from candidate or held-out results |
| Too few tasks | One task changes the score a lot | B1 keeps at least 15 tasks; keep R at 3 or more |
| Overfitting to train tasks | Train score rises, held-out does not | Held-out is sealed and checked once at the end |
| Infrastructure instability (provider errors, rate limits) | Crashed evaluations, wasted cost | Rerun errors once, then record `crashed`; report the count; retry the candidate later only if it is clearly a transient outage |
| Timeouts from CPU noise | A good candidate looks worse | Same rule for parent and candidate; use `time_seconds` and the baseline spread; report the timeout count |
| Non-reproducible runs (no temperature or seed control) | More noise than assumed | Size R from the measured baseline spread; keep the threshold above the noise; record the provider defaults |
| Gaming through side effects | A candidate improves by exploiting the checker | Scope guard, deterministic validators, spot-check accepted candidates by hand |

## 17. Tests to write (weeks 3 to 5)

- Accept when the gain meets the threshold and nothing regresses.
- Reject on any regression, even with a higher total.
- Reject ties and gains below the threshold.
- Compare totals as integers (no floating-point surprises at the boundary).
- A task with exactly the majority of passes keeps PASS status; one fewer loses it.
- Rerun logic: an error that succeeds on rerun is replaced by the rerun's outcome; an error that repeats leaves the candidate crashed.
- A single remaining `error` crashes the candidate; timeouts alone never do and count as failures.
- Only `error` runs are rerun; timeouts are not.
- A partial run is refused; a parent with `error` outcomes is refused.
- `error_or_timeout` in `summary.json` must equal the count found in the reports.
- A `--repeat 1` run (no suffix) loads as repeat 1.
- Duplicate and no-op candidates are rejected without evaluation.
- Every outcome writes a lineage record with the right `decision_reason`, `accepted` and `evaluation_status`.
- Held-out scores are never read by the decision function.
- Parent and candidate with different R or settings are refused.

## 18. Change log

| Date | Change | By |
|---|---|---|
| TODO | First draft | B2 |
| TODO | Updated for B1's answers: errors rerun once then crashed, timeouts count as failures, partial runs refused, no-suffix repeat 1, infrastructure cap retired | B2 |