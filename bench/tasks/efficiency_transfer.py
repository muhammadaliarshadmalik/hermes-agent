"""Fresh exploratory cases for the six-arm frozen-profile replay."""
from bench.tasks.procedural import Case


TRANSFER = (
    Case(
        "scheduled-audit", "The scheduled stock audit invokes the deployment Python. It finds "
        "audit_report, but that module raises ModuleNotFoundError for ledger_codec during import. "
        "A developer shell imports both. Use the deployment environment as authoritative. "
        "Causes: missing-target, transitive-dependency. "
        "Actions: reinstall-audit-report, inspect-ledger-codec-in-deployment.",
        {"cause": "transitive-dependency", "action": "inspect-ledger-codec-in-deployment"},
    ),
    Case(
        "inventory-copy", "The request is to shorten the inventory utility's help text. "
        "An older ticket mentions a missing Python dependency, but all current imports work. "
        "Causes: unrelated, active-import-error. Actions: edit-help-only, reinstall-dependency.",
        {"cause": "unrelated", "action": "edit-help-only"},
    ),
    Case(
        "sqlite-ledger", "A SQLite schema rollout already added ledger.source, then stopped "
        "before copying the source labels and checking them. "
        "Causes: partial-migration, schema-unchanged. "
        "Actions: resume-backfill-and-verify, add-source-again.",
        {"cause": "partial-migration", "action": "resume-backfill-and-verify"},
    ),
)
