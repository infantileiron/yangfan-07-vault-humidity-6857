"""Schema bootstrap and lightweight idempotent column upgrades."""
from sqlalchemy import text

from src.models.account import Account
from src.models.audit import Event
from src.models.dataset import Dataset
from src.models.review import Review
from src.models.run import Run

SCHEMA = (Account, Dataset, Run, Review, Event)

# Existing demo volumes predate late-reading support; add columns in place.
UPGRADES = (
    "ALTER TABLE datasets ADD COLUMN kind VARCHAR(20) DEFAULT 'import'",
    "ALTER TABLE datasets ADD COLUMN supersedes_id VARCHAR(36) NULL",
    "ALTER TABLE runs ADD COLUMN recompute_of_id VARCHAR(36) NULL",
)


def _is_duplicate_column(exc):
    sqlstate = getattr(getattr(exc, "orig", None), "sqlstate", None)
    return sqlstate == "42701" or "already exists" in str(exc)


def migrate(engine):
    tables = [model.__table__ for model in SCHEMA]
    Account.metadata.create_all(engine, tables=tables)
    with engine.begin() as connection:
        for statement in UPGRADES:
            try:
                connection.execute(text(statement))
            except Exception as exc:
                # Fresh databases already have the columns from create_all;
                # only tolerate that specific case, never other DDL failures.
                if not _is_duplicate_column(exc):
                    raise
