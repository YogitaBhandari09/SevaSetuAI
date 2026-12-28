"""Safe, idempotent database initialization for SevaSetu AI.

Creates missing SQL tables, initializes MongoDB indexes when configured, and
seeds MOCK demo data only if the database is empty. Never drops databases,
tables, collections or existing rows.

Usage:
    python scripts/init_databases.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.core import config
from backend.app.database.db import DATABASE_URL, Base, SessionLocal, engine
from backend.app.models import models  # noqa: F401 - register tables
from backend.app.services import scheduling_service as scheduling
from backend.app.repositories.mongo_repository import MongoRepository

POSTGRES_PREFIXES = ("postgresql://", "postgresql+psycopg://")


def main() -> None:
    dialect = (
        "PostgreSQL (psycopg)"
        if DATABASE_URL.startswith(POSTGRES_PREFIXES)
        else "SQLite local development fallback"
    )
    print(f"SQL target: {dialect}")
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        counts = scheduling.seed_demo_data(db)  # force=False: never deletes data
    print(f"SQL schema ready; demo seed: {counts}")

    if config.MONGODB_URI:
        repo = MongoRepository()
        if repo.ping():
            repo.ensure_indexes()
            print(f"MongoDB indexes ready in database '{config.MONGODB_DB}'.")
        else:
            print("MongoDB is configured but unreachable; indexes were not initialized.")
    else:
        print("MONGODB_URI is not set; MongoDB indexes skipped (no fallback substitution).")


if __name__ == "__main__":
    main()
