# Week 3 live evolution run

The standalone loop used the main Hermes route (`openai-codex`, `gpt-6-luna`) to
generate two policy candidates and evaluate them on the 12 training tasks.

Command:

```powershell
.venv\Scripts\python.exe -m evolve --out evolve\state\live-week3-corrected --generations 2 --repeat 1 --timeout 60 --max-steps 5
```

| Candidate | Training passes | Decision | Learning tokens |
| --- | ---: | --- | ---: |
| `candidate-000` | 12/12 | baseline | 0 |
| `candidate-001` | 12/12 | `rejected_tie` | 499 |
| `candidate-002` | 12/12 | `rejected_tie` | 635 |

Both proposals passed the policy guards and were run through the live Hermes
benchmark. The accepted parent remained `candidate-000`. The proposals consumed
1,134 learning tokens in total. No candidate improved the training score.

This was a one-repeat plumbing and cycle demonstration, not the frozen
three-repeat measurement protocol. A perfect baseline score in this run left
no room for an accepted gain. The held-out split was not run.

An earlier attempt was discarded because task tools wrote to the checkout
while validators checked a temporary workspace. The benchmark now binds the
process working directory to that workspace, resolves the configured provider
credentials before isolating `HERMES_HOME`, and closes the agent after each task.
Only the corrected run contributes the scores above.
