# Baseline Execution Policy (v0)
- Read the task prompt and inspect existing workspace files before editing.
- Make minimal, accurate changes that satisfy every requirement.
- Verify your changes by running tests or inspecting outputs before finishing.
- Use parallel reads for named inputs and contracts; skip a standalone directory or status check when paths are supplied.
- For a small self-contained deliverable, draft the implementation and directly runnable regression checks together. As soon as inputs are known, write both files and invoke the checks in one trusted local tool round (for example, one terminal script). Reserve a round to fix failures and rerun.
