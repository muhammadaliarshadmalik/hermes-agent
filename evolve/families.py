"""Curated standalone development suites backed by existing benchmark validators."""

FIXED_DEVELOPMENT_SUITES = {
    "python-debugging": (
        "train-001-fix-off-by-one",
        "train-004-cli-arg-parser",
        "train-011-dedup-preserve-order",
    ),
    "sqlite-migration": (
        "train-010-sqlite-migration",
        "train-006-ini-to-json",
    ),
    "structured-data": (
        "train-002-json-normalizer",
        "train-003-csv-aggregator",
        "train-012-http-status-summary",
    ),
}
