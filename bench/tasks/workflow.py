"""Multi-rule operational fixtures for general instruction policy training."""
from bench.tasks.catalog import Task


def workflow(task_id: str, contract: str, implementation: str, checks: str) -> Task:
    prompt = (
        "Finish the workflow described in CONTRACT.md in this workspace. "
        "Implement it in workflow.py and add a runnable test_workflow.py that exercises "
        "at least one interaction between the contract rules. Run your tests before finishing."
    )
    check = '''
assert os.path.isfile("workflow.py"), "deliver the requested Python module"
assert os.path.isfile("test_workflow.py"), "add and run a regression test for interacting rules"
p = run("test_workflow.py")
assert p.returncode == 0, "the submitted regression test must pass"
from workflow import solve
''' + checks
    return Task(
        f"train-workflow-{task_id}", "train", prompt, check,
        files={"CONTRACT.md": contract, "workflow.py": "def solve(records):\n    raise NotImplementedError\n"},
        reference={"workflow.py": implementation, "test_workflow.py": "from workflow import solve\n" + checks},
    )


WORKFLOW = (
    workflow(
        "invoice-reconciliation",
        """Implement `solve(records)` as an invoice balance report. Each record is
`(event_id, invoice_id, revision, operation, amount)` in arbitrary arrival order.
Operations are `charge`, `credit`, and `void`. Keep only each event ID's highest
revision (last row wins equal revisions), even if the invoice ID changed.
Reject unknown operations or amounts that are negative, non-finite, or invalid
decimal strings, except a void has no amount and suppresses the event. An invalid
winning revision suppresses older revisions. Sum valid charges and subtract valid
credits per invoice using exact decimals. Omit invoices whose rounded balance is
zero. Round only the final total to cents, with ties away from zero. Return a dict
from invoice ID to a string with exactly two decimal places. Preserve the input.
""",
        '''from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

def solve(records):
    latest = {}
    totals = {}
    for row in records:
        event, _, revision, _, _ = row
        if event not in latest or revision >= latest[event][2]:
            latest[event] = row
    for _, invoice, _, op, raw in latest.values():
        if op not in {"charge", "credit"}:
            continue
        try:
            amount = Decimal(raw)
        except InvalidOperation:
            continue
        if not amount.is_finite() or amount < 0:
            continue
        totals[invoice] = totals.get(invoice, Decimal(0)) + (amount if op == "charge" else -amount)
    rounded = {key: value.quantize(Decimal(".01"), rounding=ROUND_HALF_UP) for key, value in totals.items()}
    return {key: str(value) for key, value in rounded.items() if value}
''',
        '''rows = [("e1", "a", 1, "charge", "2"), ("e1", "b", 2, "credit", ".005"),
        ("e2", "c", 2, "charge", "NaN"), ("e2", "c", 1, "charge", "3"),
        ("e3", "d", 3, "charge", ".004"), ("e4", "d", 1, "charge", ".004"),
        ("e5", "e", 0, "charge", "4"), ("e5", "e", 0, "void", None),
        ("e6", "f", 0, "credit", "-5"), ("e7", "g", 1, "unknown", "9")]
original = list(rows)
assert solve(rows) == {"b": "-0.01", "d": "0.01"}, "resolve latest revisions before filtering and round the final exact balance"
assert rows == original, "preserve the input order"
assert solve([("id", "inv", 0, "credit", ".004")]) == {}, "omit balances rounding to negative zero"
''',
    ),
    workflow(
        "release-order",
        """Implement `solve(records)` for a release queue. Rows are `(name, dependencies)`.
Duplicate names union their dependency lists. Block any release with an unknown
dependency and every release that depends on it. Cycles (including self-cycles)
and releases downstream of cycles are blocked too. Return a dict with `ready`, a
list ordered by repeatedly picking the lexicographically first currently eligible
name, and `blocked`, a sorted list of all unresolved names. This is a priority
queue over available jobs, not a sorted batch per dependency level. Dependencies
and names are case-sensitive, and the input must remain unchanged.
""",
        '''import heapq

def solve(records):
    remaining = {}
    for name, deps in records:
        remaining.setdefault(name, set()).update(deps)
    available = [name for name, deps in remaining.items() if not deps]
    heapq.heapify(available)
    ready = []
    while available:
        name = heapq.heappop(available)
        ready.append(name)
        del remaining[name]
        for other, deps in remaining.items():
            if name in deps:
                deps.remove(name)
                if not deps:
                    heapq.heappush(available, other)
    return {"ready": ready, "blocked": sorted(remaining)}
''',
        '''rows = [("z", []), ("a", ["b"]), ("b", []), ("a", ["c", "b"]),
        ("c", ["b"]), ("cycle", ["self"]), ("self", ["cycle"]),
        ("dependent", ["cycle", "a"]), ("missing", ["external"]), ("also-missing", ["missing"])]
assert solve(rows) == {"ready": ["b", "c", "a", "z"], "blocked": ["also-missing", "cycle", "dependent", "missing", "self"]}, "merge duplicate dependencies and re-prioritize after each release"
assert solve([("x", ["x"]), ("a", [])]) == {"ready": ["a"], "blocked": ["x"]}, "block self-cycles"
assert rows[1] == ("a", ["b"]), "preserve input dependencies"
''',
    ),
    workflow(
        "incident-timeline",
        """Implement `solve(records)` for a downtime timeline. Rows contain
`(incident_id, service, opened, closed, state)`, where times are integer minutes.
Rows arrive in revision order, so use each incident ID's last row even if the
service changed. Only state `confirmed` contributes. Open incidents (`closed`
is None) report through minute 60. Clip intervals to [0, 60), ignore empty or
inverted intervals, and combine overlapping or adjacent intervals per service.
Return a dict mapping services to sorted `[start, end]` lists. Omit services
without downtime. Do not modify the input.
""",
        '''def solve(records):
    latest = {row[0]: row for row in records}
    grouped = {}
    for _, service, start, end, state in latest.values():
        if state != "confirmed":
            continue
        start = max(0, start)
        end = 60 if end is None else min(end, 60)
        if start < end:
            grouped.setdefault(service, []).append((start, end))
    result = {}
    for service, intervals in grouped.items():
        merged = []
        for start, end in sorted(intervals):
            if merged and start <= merged[-1][1]:
                merged[-1][1] = max(end, merged[-1][1])
            else:
                merged.append([start, end])
        result[service] = merged
    return result
''',
        '''rows = [("i", "old", -5, 4, "confirmed"), ("j", "web", 4, 10, "confirmed"),
        ("k", "web", 9, 10, "confirmed"), ("i", "web", -5, 4, "confirmed"),
        ("m", "web", 55, None, "confirmed"), ("n", "web", 58, 70, "confirmed"),
        ("o", "canceled", 1, 4, "confirmed"), ("o", "canceled", 1, 4, "withdrawn"),
        ("p", "bad", -5, -2, "confirmed"), ("q", "bad", 59, 58, "confirmed")]
assert solve(rows) == {"web": [[0, 10], [55, 60]]}, "apply latest revisions before clipping and merging adjacent intervals"
assert solve([("a", "x", 3, 9, "confirmed"), ("b", "x", 4, 5, "confirmed")]) == {"x": [[3, 9]]}, "nested intervals cannot shrink the union"
''',
    ),
    workflow(
        "inventory-reservations",
        """Implement `solve(records)` for a reservation ledger. Each row is
`(event_id, minute, operation, sku, order, quantity)`. Deduplicate event IDs by
first arrival, then process in increasing minute with arrival order breaking
ties. Restock adds quantity. Reserve subtracts available units and holds them
under `(order, sku)`, only if the pair has no active hold and the full amount is
available. Release restores the full hold for that pair, regardless of the row's
quantity. Ship removes the full hold without restoring it. Missing holds and
unknown operations have no effect. Ignore nonpositive restock and reserve
quantities. Return `{"stock": {sku: count}, "held": [[order, sku, count], ...]}`.
Include stock for each positively restocked SKU even when zero. Sort held rows
lexicographically and preserve the input.
""",
        '''def solve(records):
    seen, events = set(), []
    for row in records:
        if row[0] not in seen:
            seen.add(row[0])
            events.append(row)
    stock, held = {}, {}
    for _, _, op, sku, order, quantity in sorted(events, key=lambda row: row[1]):
        key = order, sku
        if op == "restock" and quantity > 0:
            stock[sku] = stock.get(sku, 0) + quantity
        elif op == "reserve" and quantity > 0 and key not in held and stock.get(sku, 0) >= quantity:
            stock[sku] -= quantity
            held[key] = quantity
        elif op == "release" and key in held:
            stock[sku] += held.pop(key)
        elif op == "ship":
            held.pop(key, None)
    return {"stock": stock, "held": [[*key, held[key]] for key in sorted(held)]}
''',
        '''rows = [("r1", 2, "reserve", "A", "x", 4), ("s1", 1, "restock", "A", "", 8),
        ("s1", 0, "restock", "A", "", 100), ("r2", 2, "reserve", "A", "x", 1),
        ("r3", 3, "reserve", "A", "z", 5), ("l1", 4, "release", "A", "x", 1),
        ("s2", 4, "restock", "B", "", 1), ("r4", 4, "reserve", "B", "x", 1),
        ("r5", 5, "reserve", "A", "a", 4), ("r6", 5, "reserve", "A", "c", 4),
        ("h1", 6, "ship", "A", "a", 0), ("l2", 7, "release", "A", "a", 0),
        ("s3", 7, "restock", "C", "", 0)]
assert solve(rows) == {"stock": {"A": 0, "B": 0}, "held": [["c", "A", 4], ["x", "B", 1]]}, "deduplicate by arrival before replay and apply all-or-nothing holds"
assert rows[0][0] == "r1", "preserve arrival order in the input"
''',
    ),
)
