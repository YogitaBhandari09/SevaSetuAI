"""Seed or reset the SevaSetu AI operational SQL database with MOCK demo data.

Usage:
    python scripts/seed_demo.py
    python scripts/seed_demo.py --reset
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.core.config import DATABASE_URL, SQL_FALLBACK_ACTIVE
from backend.app.database.db import Base, SessionLocal, engine
from backend.app.models import models  # noqa: F401 - register SQLAlchemy metadata
from backend.app.services import scheduling_service as scheduling


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed SevaSetu AI mock demo data.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Clear existing demo records before reseeding.",
    )
    args = parser.parse_args()

    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        result = scheduling.seed_demo_data(db, force=args.reset)

    db_kind = "SQLite dev fallback" if SQL_FALLBACK_ACTIVE else "configured DATABASE_URL"
    print(f"Database target: {db_kind} ({DATABASE_URL.split('://', 1)[0]})")
    print(f"Seed result: {result}")


if __name__ == "__main__":
    main()
