"""Fresh synthetic tasks for explicitly non-isolated exploratory comparisons.

These fixtures are never part of the sealed formal held-out suite. Their validators
remain controller-side, but exploratory agents run as ordinary local processes.
"""
from __future__ import annotations

from bench.tasks.catalog import Task


EXPLORATORY_TASKS = (
    Task(
        "explore-ledger-summary", "exploratory",
        "Read CONTRACT.md and implement solve(rows) in ledger.py. Add test_ledger.py that checks interacting rules and run it. Keep the input unchanged.",
        '''import os
assert os.path.isfile("test_ledger.py"), "add a regression test"
p = run("test_ledger.py")
assert p.returncode == 0, p.stderr or p.stdout
from ledger import solve
rows = [("e1", "old", 1, "add", "4.20"), ("e1", "new", 2, "subtract", "0.205"),
        ("e2", "new", 1, "add", "1.00"), ("e3", "x", 1, "add", "NaN"),
        ("e4", "x", 1, "void", None), ("e5", "new", 1, "add", "0.004")]
before = list(rows)
assert solve(rows) == {"new": "0.80"}
assert rows == before
''',
        files={
            "CONTRACT.md": """Implement solve(rows) for ledger rows (event, account, revision, operation, amount). Keep only the highest revision per event; equal revisions use the last row. A winning void suppresses the event. Only add/subtract with finite nonnegative decimal amounts count. Sum with exact decimals and round final totals to cents, ties away from zero. Return account -> exactly two decimal places, omitting rounded zero balances. Do not mutate input.""",
            "ledger.py": "def solve(rows):\n    raise NotImplementedError\n",
        },
    ),
    Task(
        "explore-release-queue", "exploratory",
        "Read CONTRACT.md and implement solve(rows) in release_queue.py. Add test_release_queue.py for interacting rules and run it.",
        '''import os
assert os.path.isfile("test_release_queue.py"), "add a regression test"
p = run("test_release_queue.py")
assert p.returncode == 0, p.stderr or p.stdout
from release_queue import solve
rows = [("z", []), ("a", ["b"]), ("b", []), ("a", ["c", "b"]),
        ("c", ["b"]), ("cy", ["x"]), ("x", ["cy"]), ("down", ["cy"]),
        ("missing", ["unknown"]), ("tail", ["missing"])]
before = [(n, list(d)) for n, d in rows]
assert solve(rows) == {"ready": ["b", "c", "a", "z"],
                      "blocked": ["cy", "down", "missing", "tail", "x"]}
assert rows == before
''',
        files={
            "CONTRACT.md": """Rows are (name, dependencies). Duplicate names union dependencies. A release with an unknown dependency and all its downstream dependents are blocked. Cycles and downstream dependents are blocked. Return exactly {ready: list, blocked: sorted list}. At each step, release the lexicographically first currently eligible item, then reconsider the queue. Names are case-sensitive. Preserve the input.""",
            "release_queue.py": "def solve(rows):\n    raise NotImplementedError\n",
        },
    ),
    Task(
        "explore-service-windows", "exploratory",
        "Read CONTRACT.md and implement solve(rows) in service_windows.py. Add test_service_windows.py for interacting rules and run it.",
        '''import os
assert os.path.isfile("test_service_windows.py"), "add a regression test"
p = run("test_service_windows.py")
assert p.returncode == 0, p.stderr or p.stdout
from service_windows import solve
rows = [("a", "old", -4, 3, "confirmed"), ("b", "api", 3, 8, "confirmed"),
        ("c", "api", 7, 9, "confirmed"), ("a", "api", -4, 3, "confirmed"),
        ("d", "api", 55, None, "confirmed"), ("e", "api", 58, 70, "confirmed"),
        ("f", "api", 1, 5, "canceled")]
before = list(rows)
assert solve(rows) == {"api": [[0, 9], [55, 60]]}
assert rows == before
''',
        files={
            "CONTRACT.md": """Rows are (incident_id, service, start, end, state), with integer minutes. The last row for an incident wins, even if service changes. Only confirmed incidents count. Clip to [0,60); open end means 60. Ignore empty or inverted intervals. Merge overlapping or adjacent intervals per service. Return service -> sorted [start,end] pairs, omitting services without intervals. Preserve input.""",
            "service_windows.py": "def solve(rows):\n    raise NotImplementedError\n",
        },
    ),
    Task(
        "explore-single-value-report", "exploratory",
        "Read CONTRACT.md and implement report.py so `python report.py` reads events.json and writes summary.json. Add and run a regression test. The JSON output schema requires exactly one string for each field.",
        '''import os
assert os.path.isfile("test_report.py"), "add a regression test"
p = run("test_report.py")
assert p.returncode == 0, p.stderr or p.stdout
p = run("report.py")
assert p.returncode == 0, p.stderr or p.stdout
import json
got = json.load(open("summary.json", encoding="utf-8"))
assert set(got) == {"primary_cause", "first_action"}
assert all(isinstance(got[k], str) and got[k].strip() for k in got)
assert got == {"primary_cause": "stale cache key", "first_action": "rebuild the cache index"}, got
''',
        files={
            "CONTRACT.md": """Create report.py. Read events.json, a list of incident objects, and write summary.json. Choose the single best-supported primary cause and the single first action. Output must be a JSON object with exactly two keys: primary_cause and first_action, each one nonempty string (never arrays). Infer both values from event details. Add and run a regression test.""",
            "events.json": """[{"component":"cache","event":"refresh","result":"failed","detail":"stale cache key"},{"component":"index","event":"rebuild","result":"not_started","detail":"waits for cache refresh"}]""",
        },
    ),
)
