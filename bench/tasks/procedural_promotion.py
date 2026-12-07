"""Promotion cases loaded only by the separate deployment comparison."""
from bench.tasks.procedural import Case

PROMOTION = {
    "python-imports": (
        Case("broken-subdependency", "Importing util raises ModuleNotFoundError for tzdata inside util. "
             "Causes: transitive-dependency, absent-util. Actions: verify-tzdata, reinstall-util-first.",
             {"cause": "transitive-dependency", "action": "verify-tzdata"}),
        Case("working-package", "The requested change is a text label. Import checks pass in the deploy "
             "interpreter. Causes: unrelated, environment-failure. Actions: preserve-environment, reinstall.",
             {"cause": "unrelated", "action": "preserve-environment"}),
    ),
    "sqlite-migrations": (
        Case("already-applied", "The schema, version marker and backfilled values match the target. "
             "Causes: already-migrated, pending. Actions: no-change, rebuild-table.",
             {"cause": "already-migrated", "action": "no-change"}),
        Case("rollback", "After staging a new SQLite table, a foreign-key check fails inside the migration "
             "transaction. Causes: integrity-error, successful. Actions: rollback-transaction, commit.",
             {"cause": "integrity-error", "action": "rollback-transaction"}),
    ),
}
