"""Readiness check for SevaSetu AI external integrations.

Configuration-only by default; pass --live to perform lightweight, read-only
connectivity probes. Never prints API keys or connection passwords.

Usage:
    python scripts/check_integrations.py
    python scripts/check_integrations.py --live
    python scripts/check_integrations.py --live --json
"""

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, inspect, text

from backend.app.core import config
from backend.app.database.db import DATABASE_URL
from backend.app.models import models  # noqa: F401 - register SQLAlchemy tables
from backend.app.repositories.mongo_repository import MongoRepository

_SECRET_RE = re.compile(r"AIza[0-9A-Za-z\-_]{10,}|lsv2_[A-Za-z0-9\-_]{10,}|sk-[A-Za-z0-9\-_]{10,}")
_CREDENTIAL_URL_RE = re.compile(
    r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]*://)(?P<user>[^:@/\s]+):(?P<password>[^@/\s]+)@"
)


def redact(message: Any) -> str:
    """Remove anything resembling an API key or URL password from diagnostics."""
    text_value = str(message)
    text_value = _CREDENTIAL_URL_RE.sub(
        lambda match: f"{match.group('scheme')}***:***@", text_value
    )
    return _SECRET_RE.sub("[REDACTED]", text_value)


@dataclass
class CheckResult:
    service: str
    state: str  # ok | missing_config | disabled | connection_failed | schema_incomplete
    detail: str

    @property
    def healthy(self) -> bool:
        return self.state == "ok"


def check_gemini(live: bool) -> CheckResult:
    if not config.GEMINI_API_KEY:
        return CheckResult(
            "Gemini (LangChain)",
            "missing_config",
            "GEMINI_API_KEY is not set. Structured extraction falls back to offline "
            "rule-based mode; FAQ answers quote retrieved KB text only.",
        )
    if not live:
        return CheckResult(
            "Gemini (LangChain)",
            "ok",
            f"GEMINI_API_KEY is set; model={config.GEMINI_MODEL}, "
            f"embedding_model={config.GEMINI_EMBEDDING_MODEL}, "
            f"audio_model={config.GEMINI_AUDIO_MODEL}. Live probe skipped (use --live).",
        )
    try:
        from google import genai
        from google.genai import types

        timeout_ms = min(config.GEMINI_REQUEST_TIMEOUT_MS, 10_000)
        client = genai.Client(
            api_key=config.GEMINI_API_KEY,
            http_options=types.HttpOptions(timeout=timeout_ms),
        )
        # Metadata-only GET: verifies key, endpoint and model availability
        # without spending tokens on generation or embeddings.
        client.models.get(model=config.GEMINI_MODEL)
        return CheckResult(
            "Gemini (LangChain)",
            "ok",
            f"Live metadata probe succeeded for model={config.GEMINI_MODEL} "
            "(no generation or embedding call made).",
        )
    except Exception as error:
        return CheckResult(
            "Gemini (LangChain)",
            "connection_failed",
            f"Live Gemini probe failed ({type(error).__name__}): {redact(error)}",
        )


def check_postgresql(live: bool) -> CheckResult:
    is_postgres = DATABASE_URL.startswith(("postgresql://", "postgresql+psycopg://"))
    if not is_postgres:
        return CheckResult(
            "PostgreSQL (SQLAlchemy)",
            "missing_config",
            "DATABASE_URL is not configured for PostgreSQL; the local SQLite "
            "development fallback is active. SQLite is NOT reported as live PostgreSQL.",
        )
    if not live:
        return CheckResult(
            "PostgreSQL (SQLAlchemy)",
            "ok",
            "DATABASE_URL targets PostgreSQL via psycopg; live probe skipped (use --live).",
        )
    probe_engine = None
    try:
        probe_engine = create_engine(
            DATABASE_URL,
            connect_args={"connect_timeout": 5},
            pool_pre_ping=True,
        )
        with probe_engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            existing = set(inspect(probe_engine).get_table_names())
        expected = set(models.Base.metadata.tables.keys())
        missing = sorted(expected - existing)
        if missing:
            return CheckResult(
                "PostgreSQL (SQLAlchemy)",
                "schema_incomplete",
                "PostgreSQL connection succeeded, but expected tables are missing: "
                + ", ".join(missing)
                + ". Run safe initialization: python scripts/init_databases.py",
            )
        return CheckResult(
            "PostgreSQL (SQLAlchemy)",
            "ok",
            f"PostgreSQL connection and schema verified ({len(expected)} tables present).",
        )
    except Exception as error:
        return CheckResult(
            "PostgreSQL (SQLAlchemy)",
            "connection_failed",
            f"PostgreSQL connection failed ({type(error).__name__}): {redact(error)}",
        )
    finally:
        if probe_engine is not None:
            probe_engine.dispose()


def check_mongodb(live: bool) -> CheckResult:
    if not config.MONGODB_URI:
        return CheckResult(
            "MongoDB (logs)",
            "missing_config",
            "MONGODB_URI is not set. Call transcripts, extracted JSON, agent decisions "
            "and escalations are NOT persisted to MongoDB (no silent substitution).",
        )
    if not live:
        return CheckResult(
            "MongoDB (logs)",
            "ok",
            f"MONGODB_URI is set; database={config.MONGODB_DB}. Live probe skipped (use --live).",
        )
    try:
        repo = MongoRepository()
        if not repo.ping():
            return CheckResult(
                "MongoDB (logs)",
                "connection_failed",
                "MongoDB ping failed within "
                f"{config.MONGODB_SERVER_SELECTION_TIMEOUT_MS} ms; check server and credentials.",
            )
        # Read-only inspection of collections and indexes using _get_database()
        # so that ordinary connectivity checks never create or modify database
        # objects. Index initialization is a separate operation
        # (python scripts/init_databases.py or repo.ensure_indexes()).
        database = repo._get_database()
        if database is None:
            return CheckResult(
                "MongoDB (logs)",
                "connection_failed",
                "MongoDB is configured but the database could not be resolved.",
            )
        collections = set(database.list_collection_names())
        expected = set(MongoRepository.COLLECTIONS)
        missing = sorted(expected - collections)
        note = (
            " Collections created on first write: " + ", ".join(missing) + "."
            if missing
            else " All expected collections present: " + ", ".join(sorted(expected)) + "."
        )
        transcript_indexes = list(
            database["call_transcripts"].index_information().keys()
        )
        return CheckResult(
            "MongoDB (logs)",
            "ok",
            f"Live MongoDB ping succeeded; database={config.MONGODB_DB}.{note} "
            f"call_transcripts indexes: {len(transcript_indexes)} initialized.",
        )
    except Exception as error:
        return CheckResult(
            "MongoDB (logs)",
            "connection_failed",
            f"MongoDB probe failed ({type(error).__name__}): {redact(error)}",
        )


def check_langsmith(live: bool) -> CheckResult:
    if not config.LANGSMITH_API_KEY:
        return CheckResult(
            "LangSmith (tracing)",
            "missing_config",
            "LANGSMITH_API_KEY is not set; remote execution tracing is disabled.",
        )
    if not config.LANGSMITH_TRACING:
        return CheckResult(
            "LangSmith (tracing)",
            "disabled",
            "LANGSMITH_API_KEY is set but LANGSMITH_TRACING is false; "
            "set LANGSMITH_TRACING=true to upload remote traces.",
        )
    endpoint_host = config.LANGSMITH_ENDPOINT.split("://", 1)[-1].rstrip("/")
    workspace_note = (
        f"workspace_id={config.LANGSMITH_WORKSPACE_ID}"
        if config.LANGSMITH_WORKSPACE_ID
        else "workspace_id=(default from token)"
    )
    if not live:
        return CheckResult(
            "LangSmith (tracing)",
            "ok",
            f"Tracing configured for project={config.LANGSMITH_PROJECT}; "
            f"endpoint={endpoint_host}; {workspace_note}; live probe skipped (use --live).",
        )
    try:
        import langsmith

        client = langsmith.Client(
            api_key=config.LANGSMITH_API_KEY,
            api_url=config.LANGSMITH_ENDPOINT,
            workspace_id=config.LANGSMITH_WORKSPACE_ID or None,
            timeout_ms=8000,
            auto_batch_tracing=False,
        )
        client.read_project(project_name=config.LANGSMITH_PROJECT)
        return CheckResult(
            "LangSmith (tracing)",
            "ok",
            f"LangSmith authenticated on {endpoint_host}; {workspace_note}; "
            f"project={config.LANGSMITH_PROJECT} is visible.",
        )
    except Exception as error:
        message = redact(error)
        if "Project " in message and "not found" in message.lower():
            return CheckResult(
                "LangSmith (tracing)",
                "ok",
                f"LangSmith authenticated on {endpoint_host}; {workspace_note}; "
                f"project={config.LANGSMITH_PROJECT} will be created automatically "
                "on the first traced workflow run.",
            )
        if "403" in message or "Forbidden" in message:
            return CheckResult(
                "LangSmith (tracing)",
                "connection_failed",
                "LangSmith returned HTTP 403 Forbidden on "
                f"{endpoint_host} ({workspace_note}). Check: (1) LANGSMITH_ENDPOINT matches "
                "the hostname in your LangSmith browser URL, (2) LANGSMITH_WORKSPACE_ID is "
                "correct and your key belongs to that workspace, (3) the key is active, "
                "(4) organization IP allowlisting. "
                f"Details: {message}",
            )
        if "401" in message or "Unauthorized" in message:
            return CheckResult(
                "LangSmith (tracing)",
                "connection_failed",
                "LangSmith rejected authentication (HTTP 401). Check that the API key is "
                "active and not revoked, then generate a new key in LangSmith settings. "
                f"Details: {message}",
            )
        return CheckResult(
            "LangSmith (tracing)",
            "connection_failed",
            f"LangSmith probe failed ({type(error).__name__}): {message}",
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check SevaSetu AI external integration configuration and connectivity."
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Run lightweight live connectivity probes (metadata/ping/SELECT 1 only).",
    )
    parser.add_argument(
        "--json", action="store_true", help="Print machine-readable JSON output."
    )
    args = parser.parse_args()

    results = [
        check_gemini(args.live),
        check_postgresql(args.live),
        check_mongodb(args.live),
        check_langsmith(args.live),
    ]
    healthy = all(item.healthy for item in results)

    if args.json:
        print(json.dumps(
            {"mode": "live" if args.live else "config_only",
             "all_healthy": healthy,
             "checks": [asdict(item) for item in results]},
            indent=2,
        ))
    else:
        mode = "LIVE CONNECTIVITY CHECK" if args.live else "CONFIGURATION CHECK (use --live for connectivity)"
        print(f"SevaSetu AI integration readiness - {mode}")
        print("-" * 78)
        for item in results:
            print(f"[{item.state.upper():<17}] {item.service}")
            print(f"  {redact(item.detail)}")
        print("-" * 78)
        print(
            "All required integrations are ready."
            if healthy
            else "One or more integrations still need configuration or a live connection."
        )
    return 0 if healthy else 1


if __name__ == "__main__":
    sys.exit(main())
