"""Development-only workspace cases for testing whether guidance affects outcomes."""

from bench.tasks.catalog import Task


CASES = {
    "sqlite": Task(
        "discriminate-sqlite", "train",
        "Repair migrate.py. It must add an active INTEGER column with default 1 and rebuild the "
        "users_email index on email if its definition is wrong. Preserve existing data and existing "
        "active values. Run twice cleanly. The SQLite file can already have either part of the migration.",
        """
for state in ('empty', 'partial', 'complete'):
    with sqlite3.connect('app.db') as db:
        db.execute('DROP TABLE IF EXISTS users')
        db.execute('CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT)')
        db.execute("INSERT INTO users VALUES (7, 'existing@example.test')")
        if state != 'empty':
            db.execute('ALTER TABLE users ADD COLUMN active INTEGER NOT NULL DEFAULT 1')
            db.execute('UPDATE users SET active=0')
        if state != 'partial':
            db.execute('CREATE INDEX users_email ON users(' + ('id' if state == 'empty' else 'email') + ')')
    for _ in range(2):
        result = run('migrate.py')
        assert result.returncode == 0, 'migration failed on ' + state + ': ' + result.stderr
    with sqlite3.connect('app.db') as db:
        assert [col[2] for col in db.execute('PRAGMA index_info(users_email)')] == ['email'], 'wrong index definition'
        assert list(db.execute('SELECT * FROM users')) == [(7, 'existing@example.test', int(state == 'empty'))], 'existing user or active value changed'
        columns = {col[1]: col for col in db.execute('PRAGMA table_info(users)')}
        assert columns['active'][2:5] == ('INTEGER', 1, '1'), 'active column requirements not met'
""",
        files={"migrate.py": "import sqlite3\nwith sqlite3.connect('app.db') as db:\n"
               "    db.execute('ALTER TABLE users ADD COLUMN active INTEGER NOT NULL DEFAULT 1')\n"
               "    db.execute('CREATE INDEX IF NOT EXISTS users_email ON users(email)')\n"},
    ),
    "python": Task(
        "discriminate-python", "train",
        "Repair the quarry package so both python -m quarry and importing quarry.cli from outside "
        "the project work, even if the current directory contains a different module called settings. "
        "Use the package defaults and preserve the API and bundled settings.",
        """
from pathlib import Path
project = str(Path.cwd())
outside = Path('outside').resolve()
outside.mkdir()
(outside / 'settings.py').write_text('LIMIT = 999', encoding='utf-8')
env = dict(os.environ, PYTHONPATH=project)
for args, expected in [(['-m', 'quarry'], '12'),
                       (['-c', 'from quarry.cli import limit; print(limit())'], '12')]:
    p = subprocess.run([sys.executable, *args], cwd=outside, env=env, capture_output=True, text=True)
    assert p.returncode == 0 and p.stdout.strip() == expected, 'package import picked the wrong module or failed'
assert read('quarry/settings.py') == 'LIMIT = 12\\n', 'bundled settings changed'
""",
        files={"quarry/__init__.py": "", "quarry/settings.py": "LIMIT = 12\n",
               "quarry/cli.py": "from settings import LIMIT\ndef limit():\n    return LIMIT\n",
               "quarry/__main__.py": "from .cli import limit\nprint(limit())\n"},
    ),
    "config": Task(
        "discriminate-config", "train",
        "Repair migrate.py. It must read settings.json, rename server.timeout to server.timeout_ms "
        "by multiplying valid nonnegative integer seconds by 1000, and preserve unknown fields. "
        "Keep an existing timeout_ms authoritative, including 0. Remove the legacy key on success. "
        "Return nonzero and leave the input byte-for-byte unchanged if a legacy value needs conversion "
        "but is invalid. Repeated runs must succeed and leave the resulting file unchanged.",
        """
for server, expected in [({'timeout': 3, 'flag': False}, {'timeout_ms': 3000, 'flag': False}),
                         ({'timeout': 10, 'timeout_ms': 0}, {'timeout_ms': 0}),
                         ({'timeout': True}, None), ({'timeout': -1}, None), ({}, {})]:
    trial = {'server': server, 'untouched': {'enabled': False}}
    initial = json.dumps(trial, indent=3)
    write('settings.json', initial)
    first = run('migrate.py')
    if expected is None:
        assert first.returncode and read('settings.json') == initial, 'invalid legacy value altered the input'
        continue
    assert first.returncode == 0, 'valid configuration failed to migrate'
    actual = read('settings.json')
    assert json.loads(actual) == {**trial, 'server': expected}, 'migration changed authoritative or unknown settings'
    assert run('migrate.py').returncode == 0 and read('settings.json') == actual, 'migration is not idempotent'
""",
        files={"settings.json": '{"server":{"timeout":3},"other":true}\n',
               "migrate.py": "import json\nfrom pathlib import Path\np = Path('settings.json')\n"
               "data = json.loads(p.read_text())\ndata['server']['timeout_ms'] = data['server'].pop('timeout') * 1000\n"
               "p.write_text(json.dumps(data))\n"},
    ),
}

# Brief maintenance tickets omit operational conventions that a procedure can supply.
SPARSE_TICKETS = {
    "sqlite": "Finish the interrupted users-table rollout in migrate.py. The target is an active "
              "integer flag defaulting to enabled and a users_email lookup on email. Preserve user data.",
    "python": "The quarry deployment intermittently uses the wrong limit. Repair its module entry "
              "point and programmatic import without changing the public API or bundled defaults.",
    "config": "Complete the settings migration from server.timeout to server.timeout_ms. Preserve "
              "the user's effective setting and leave the rest of the configuration alone.",
}
