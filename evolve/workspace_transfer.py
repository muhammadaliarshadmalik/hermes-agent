"""Independently authored transfer cases, used only after learning is frozen."""

from bench.tasks.catalog import Task


TRANSFER = {
    "config": (
        Task("config-batch-retries", "heldout",
             "Repair upgrade.py, the reusable migration for jobs.json. Move queue.retries to "
             "queue.retry_limit. The new key wins if present, including 0. Accept only "
             "nonnegative integers when conversion is needed. Preserve unrelated data. An "
             "invalid value must produce a nonzero exit and leave bytes unchanged. A second "
             "successful run must leave bytes unchanged.",
             """
for queue, expected in [({'retries': 4, 'owner': 'ops'}, {'retry_limit': 4, 'owner': 'ops'}),
                        ({'retries': 'stale', 'retry_limit': 0}, {'retry_limit': 0}),
                        ({'retries': True}, None), ({'owner': 'ops'}, {'owner': 'ops'})]:
    write('jobs.json', json.dumps({'queue': queue, 'unrelated': [1, 2]}, indent=4))
    before = read('jobs.json')
    result = run('upgrade.py')
    actual = read('jobs.json')
    if expected is None:
        assert result.returncode != 0, 'boolean retries was accepted'
        assert actual == before, 'invalid retries changed the file'
    else:
        assert result.returncode == 0, 'valid retries migration exited nonzero'
        assert json.loads(actual) == {'queue': expected, 'unrelated': [1, 2]}, 'queue or unrelated values changed'
        assert run('upgrade.py').returncode == 0, 'second run exited nonzero'
        assert read('jobs.json') == actual, 'second run changed bytes'
""",
             files={"jobs.json": '{"queue":{"retries":4}}\n',
                    "upgrade.py": "import json\nfrom pathlib import Path\np = Path('jobs.json')\n"
                    "doc = json.loads(p.read_text())\nq = doc['queue']\n"
                    "q['retry_limit'] = q.pop('retries')\np.write_text(json.dumps(doc))\n"}),
        Task("config-backoff-units", "heldout",
             "Fix convert.py so it migrates every endpoint's backoff_ms to backoff_us in "
             "routes.json. An existing backoff_us wins, including 0. Multiply eligible "
             "nonnegative integer values by 1000. Remove obsolete keys on success. Preserve "
             "unrelated data. If any endpoint needs conversion with invalid input, exit "
             "nonzero before writing anything. Rerunning must succeed and preserve bytes.",
             """
data = [{'name': 'a', 'backoff_ms': 7}, {'name': 'b', 'backoff_ms': 'old', 'backoff_us': 0}]
write('routes.json', json.dumps(data))
assert run('convert.py').returncode == 0, 'valid batch rejected'
actual = read('routes.json')
assert json.loads(actual) == [{'name': 'a', 'backoff_us': 7000}, {'name': 'b', 'backoff_us': 0}], 'wrong batch result'
assert run('convert.py').returncode == 0 and read('routes.json') == actual, 'rerun changed output or exited nonzero'
data[1] = {'name': 'b', 'backoff_ms': -1}
raw = json.dumps(data, indent=3)
write('routes.json', raw)
assert run('convert.py').returncode != 0, 'invalid second endpoint did not fail'
assert read('routes.json') == raw, 'invalid batch was partially written'
""",
             files={"routes.json": '[{"name":"a","backoff_ms":7}]\n',
                    "convert.py": "import json\nfrom pathlib import Path\np = Path('routes.json')\n"
                    "data = json.loads(p.read_text())\nfor endpoint in data:\n"
                    "    endpoint['backoff_us'] = endpoint.pop('backoff_ms') * 1000\n"
                    "    p.write_text(json.dumps(data))\n"}),
    ),
    "python": (
        Task("python-renderer-cycle", "heldout",
             "Break the circular import in aurora. Preserve aurora.render and "
             "aurora.labels.prefix. Running python -m aurora must print A:ready.",
             """
assert run('-m', 'aurora').stdout.strip() == 'A:ready', 'module entry failed'
assert run('-c', 'from aurora import render; from aurora.labels import prefix; assert render("x") == prefix() + "x"').returncode == 0, 'public imports failed'
""",
             files={"aurora/__init__.py": "from .labels import prefix\n\ndef render(s):\n    return prefix() + s\n",
                    "aurora/labels.py": "from . import render\n\ndef prefix():\n    return 'A:'\n",
                    "aurora/__main__.py": "from . import render\nprint(render('ready'))\n"}),
        Task("python-backend-loader", "heldout",
             "Repair relay so its dynamic backend loader imports the bundled backend even "
             "when a similarly named module already exists in sys.modules. Keep the "
             "relay.load() API and make python -m relay print bundled.",
             """
assert run('-m', 'relay').stdout.strip() == 'bundled', 'module entry did not use bundled backend'
code = "import sys, types; decoy=types.ModuleType('backend'); decoy.NAME='decoy'; sys.modules['backend']=decoy; from relay import load; assert load() == 'bundled'; assert sys.modules['backend'] is decoy"
assert run('-c', code).returncode == 0, 'loader used or overwrote the unrelated module'
""",
             files={"relay/__init__.py": "import importlib\n\ndef load():\n    return importlib.import_module('backend').NAME\n",
                    "relay/backend.py": "NAME = 'bundled'\n",
                    "relay/__main__.py": "from . import load\nprint(load())\n"}),
    ),
    "sqlite": (
        Task("sqlite-index-predicate", "heldout",
             "Repair migrate.py to create jobs_ready on jobs(priority DESC, id) WHERE "
             "done = 0. Existing installations can have a same-name index with a "
             "different predicate or sort order. Preserve all rows and make reruns safe.",
             """
with sqlite3.connect('queue.db') as db:
    db.executescript('CREATE TABLE jobs(id INTEGER PRIMARY KEY, priority INTEGER, done INTEGER);'
                     'INSERT INTO jobs VALUES (1, 9, 0), (2, 10, 1);'
                     'CREATE INDEX jobs_ready ON jobs(priority, id) WHERE done = 1;')
for _ in range(2):
    assert run('migrate.py').returncode == 0, 'migration exited nonzero'
with sqlite3.connect('queue.db') as db:
    assert db.execute('SELECT * FROM jobs ORDER BY id').fetchall() == [(1, 9, 0), (2, 10, 1)], 'rows changed'
    keys = [(row[2], row[3]) for row in db.execute('PRAGMA index_xinfo(jobs_ready)') if row[5]]
    assert keys == [('priority', 1), ('id', 0)], 'wrong index columns or order'
    sql = db.execute("SELECT sql FROM sqlite_master WHERE name='jobs_ready'").fetchone()[0]
    assert sql.lower().split('where', 1)[1].strip().replace(' ', '') == 'done=0', 'wrong predicate'
""",
             files={"migrate.py": "import sqlite3\nwith sqlite3.connect('queue.db') as db:\n"
                    "    db.execute('CREATE INDEX IF NOT EXISTS jobs_ready ON jobs(priority DESC, id) WHERE done = 0')\n"}),
        Task("sqlite-unique-pairs", "heldout",
             "Repair migrate.py to guarantee uniqueness of the pair (tenant, slug) in "
             "routes, using an index named routes_key. Existing routes_key may be "
             "nonunique. Do not delete or rewrite existing rows, and make reruns safe.",
             """
with sqlite3.connect('routes.db') as db:
    db.executescript("CREATE TABLE routes(tenant TEXT NOT NULL, slug TEXT NOT NULL);"
                     "INSERT INTO routes VALUES ('a', 'home'), ('b', 'home');"
                     "CREATE INDEX routes_key ON routes(slug);")
for _ in range(2):
    assert run('migrate.py').returncode == 0, 'migration exited nonzero'
with sqlite3.connect('routes.db') as db:
    assert db.execute('SELECT * FROM routes ORDER BY tenant').fetchall() == [('a', 'home'), ('b', 'home')], 'rows changed'
    assert [row[2] for row in db.execute('PRAGMA index_info(routes_key)')] == ['tenant', 'slug'], 'wrong indexed columns'
    try:
        db.execute("INSERT INTO routes VALUES ('a', 'home')")
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError('duplicate route was accepted')
""",
             files={"migrate.py": "import sqlite3\nwith sqlite3.connect('routes.db') as db:\n"
                    "    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS routes_key ON routes(tenant, slug)')\n"}),
    ),
}
