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
