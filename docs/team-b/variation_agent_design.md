# Variation Agent Design Note (B2, week 3)

Save as `docs/team-b/variation_agent_design.md`. Status: **Proposed**, implemented and tested on fakes. Settles decision D17 (implementation choice), D18 (stopping rule) and D19 (learning-cost accounting) in `docs/team-b/decision_log.md`.

Labels: **[README]** stated by the Team B README. **[B1]** agreed with B1. **[Proposed]** B2's recommendation. **[Open]** needs an answer or a decision.

## 1. What the agent is, and what it is not

The variation agent is a **separate, small program** that proposes ONE change to the candidate's `policy.md`. It is not Hermes, and it does not run tasks. Hermes runs the benchmark tasks (through B1's runner); the variation agent only reads feedback and writes policy text.

**Implementation choice [Proposed]:** a standalone Python loop that calls a model through a small `ModelClient` interface (`complete(system, user) -> text and token counts`). Not built on Hermes' agent loop, because (1) the agent needs no tools, so reusing a tool-calling loop adds risk for no benefit, (2) it keeps the experiment clean (the thing being graded is not the thing editing the policy), and (3) it can be tested with no model at all. A new agent framework is not justified [README: avoid unnecessary frameworks].

**No shell, no files, no tools [README safety rule].** The agent receives text and returns text. Everything it knows comes from the prompt. This matters because B1's held-out gate (`HERMES_BENCH_ALLOW_HELDOUT`) protects against accidental runs, not against an agent that can run commands.

## 2. One generation

```
parent policy + TRAIN feedback + history
        |
        v
  variation agent  --(JSON: full new policy + one-line description)-->  parse
        |
        v
  proposal checks  (before anything is created)
     scope: no held-out, benchmark or task-id mentions     -> rejected_scope_violation
     size, changed lines, description, NUL                 -> rejected_invalid_patch
     same text as parent or any earlier candidate          -> rejected_duplicate
        |  (all pass)
        v
  create child candidate (bundle.json written by the SYSTEM, policy.md = new text)
  scope check of child against parent, then seal (read-only) and hash
        |
        v
  evaluate on TRAIN (R repeats; incomplete run redone once; outcome=error runs rerun once, timeouts are not)
        |
        v
  decide(parent, candidate)  -> accepted / rejected / crashed (any error left after the rerun)
        |
        v
  lineage record for EVERY outcome  ->  accepted candidate becomes the parent
```

## 3. What the agent sees (inputs) [Proposed]

- The current parent's policy text.
- Feedback from the **train split only**: for each task that did not pass in every repeat, how many repeats passed and up to two short failure reasons (truncated to 300 characters; timeouts and errors labeled). `build_feedback` raises `HeldoutLeak` for any non-train result.
- Up to the last 5 attempts: candidate id, description, decision reason, train pass rate. Rejected attempts stay in the history so the agent does not repeat them.
- The limits: size, number of changed lines, and the rule that it must not mention task ids, tests, benchmark internals or held-out data.

## 4. What the agent returns (output) [Proposed]

A JSON object with exactly two strings: `policy` (the COMPLETE new policy text) and `description` (one sentence). The **system** computes the diff, so the agent can never produce a malformed patch. A malformed reply is retried once with the error message; if it fails again the candidate is recorded as `rejected_invalid_patch` (not evaluated).

## 5. Guards [Proposed values, to confirm]

| Guard | Default | Where |
|---|---|---|
| Maximum policy size | 8192 bytes [Open: B1 to confirm] | `ProposalRules`, `ScopeRules` |
| Maximum changed lines (an edited line counts as two) | 6 | `ProposalRules` |
| Description length | 1 to 200 characters | `ProposalRules` |
| Forbidden terms | heldout, held-out, held out, hermes_bench, bench/ | `ProposalRules` |
| Task ids | all task ids in the train set (to be passed in) | `ProposalRules.task_ids` |
| Files the child may differ in | only the policy file; `bundle.json` only in `candidate_id`, `parent_id`, `description` | `guard/scope.py` |

## 6. Duplicates

`bundle.json` holds a different `candidate_id` and `parent_id` for every candidate, so the directory hash never repeats. Duplicates are detected with `policy_hash`: a hash of the policy text in canonical form (LF line endings, exactly one trailing newline). The loop remembers the hash of **every** policy it has seen, including rejected ones.

## 6a. Stopping rules (D18) [Proposed]

The loop stops at the first of: `max_generations` (default 5), `max_consecutive_rejections` (default 3, reset by an accepted candidate), `max_learning_tokens` (off by default). The stop reason is returned. A proposal rejected before evaluation counts as a rejection.

## 7. Learning-cost accounting (D19) [Proposed]

- Every model call is one ledger entry (candidate id, purpose, prompt tokens, completion tokens). **Retries and proposals that are later rejected also cost tokens and are counted.**
- A record's `learning_tokens` is the sum for its candidate. Task tokens (from B1's reports) are never mixed in.
- Metric for week 7: total learning tokens divided by the number of accepted candidates. The comparison with Hermes' own review loop is optional and must be labeled as such.

## 8. Held-out protection [README, B2's part]

- The agent has no tools and receives only train feedback (`HeldoutLeak` otherwise).
- `clean_runner_env()` removes `HERMES_BENCH_ALLOW_HELDOUT` (any letter case) from the environment passed to the runner. The evolve process never sets it.
- The lineage store refuses any record whose `score_split` is not `train`.
- The decision function refuses non-train results.

## 9. What is built, and what is not

Built and tested on fakes: results reader, `decide`, proposal parsing and checks, prompt builder and agent, token ledger, record builders, the loop, held-out protections, `make_candidate`.

**Not built (needs answers from B1 or a provider):**
- the real `ModelClient` for the chosen provider and model;
- the real evaluator that calls `python -m bench run ... --repeat 3`, passes `clean_runner_env()`, reads `reports/` and `summary.json`, and handles exit codes 0, 1 and 2 (week 4);
- the improvement threshold T and the exemption list, which come from B1's baseline summary;
- the confirmation that `policy.md` really reaches the agent (on hold until `candidate-001` exists and B1 replies).

## 10. Risks specific to this design

| Risk | Mitigation |
|---|---|
| The model proposes tiny or irrelevant edits | Ties and small gains are rejected; the history shows what failed |
| The model overfits to train task wording | Task ids and benchmark terms are forbidden; held-out check at the end |
| The model's reply is unusable | One retry, then a recorded `rejected_invalid_patch` |
| Learning costs more than it saves | Every call is counted; the result is reported either way |
| A noisy evaluation accepts a lucky candidate | Threshold above baseline spread (needs B1's data) |

## 11. Where the code lives

`evolve/variation.py` (agent, prompt, feedback), `evolve/proposal.py` (parsing, checks), `evolve/acceptance.py` (decision), `evolve/results.py` (reading B1's output), `evolve/loop.py` (the loop), `evolve/records.py`, `evolve/ledger.py`, `evolve/isolation.py`, `evolve/fakes.py` (test stand-ins), `evolve/make_candidate.py` (hand-made candidates).