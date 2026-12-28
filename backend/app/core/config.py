"""Environment-based configuration for SevaSetu AI.

All secrets are read from environment variables or a local .env file (never committed).
"""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[3]
load_dotenv(BASE_DIR / ".env")


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int, minimum: int = 0, maximum: int = 100_000) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(value, maximum))


# --- Operational SQL database (PostgreSQL in production) ---
# PostgreSQL is the configured production target via DATABASE_URL.
# When unset, a clearly logged local SQLite file is used so evaluators can run
# the demo without provisioning a server; set DATABASE_URL to PostgreSQL to use it.
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
if not DATABASE_URL:
    DATABASE_URL = f"sqlite:///{BASE_DIR / 'data' / 'sevasetu_dev.db'}"
    SQL_FALLBACK_ACTIVE = True
else:
    SQL_FALLBACK_ACTIVE = False

# --- MongoDB (transcripts, extracted JSON, decisions, escalations) ---
MONGODB_URI = os.getenv("MONGODB_URI", "").strip()
MONGODB_DB = os.getenv("MONGODB_DB", "sevasetu_ai").strip()
MONGODB_SERVER_SELECTION_TIMEOUT_MS = _env_int(
    "MONGODB_SERVER_SELECTION_TIMEOUT_MS", 2000, 200, 30_000
)

# --- Google Gemini via LangChain ---
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = (
    os.getenv("GEMINI_MODEL")
    or os.getenv("GEMINI_TEXT_MODEL")
    or "gemini-3.5-flash"
).strip()
GEMINI_EMBEDDING_MODEL = os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001").strip()
GEMINI_AUDIO_MODEL = (
    os.getenv("GEMINI_AUDIO_MODEL") or os.getenv("GEMINI_TEXT_MODEL") or GEMINI_MODEL
).strip()
GEMINI_REQUEST_TIMEOUT_MS = _env_int("GEMINI_REQUEST_TIMEOUT_MS", 30_000, 1000, 120_000)
GEMINI_MAX_ATTEMPTS = _env_int("GEMINI_MAX_ATTEMPTS", 2, 1, 5)

# --- LangSmith tracing ---
LANGSMITH_API_KEY = os.getenv("LANGSMITH_API_KEY", "").strip()
LANGSMITH_WORKSPACE_ID = os.getenv("LANGSMITH_WORKSPACE_ID", "").strip()
LANGSMITH_PROJECT = os.getenv("LANGSMITH_PROJECT", "SevaSetuAI").strip() or "SevaSetuAI"
LANGSMITH_TRACING = _env_bool("LANGSMITH_TRACING", bool(LANGSMITH_API_KEY))
LANGSMITH_ENDPOINT = os.getenv(
    "LANGSMITH_ENDPOINT", "https://aws.api.smith.langchain.com"
).strip()

# Configure LangSmith via standard environment variables so LangChain and
# LangGraph automatically emit traces when credentials are available.
# The LangSmith SDK reads LANGSMITH_WORKSPACE_ID and sends X-Tenant-Id for
# personal tokens and workspace-scoped service keys; no custom auth headers.
if LANGSMITH_API_KEY:
    os.environ["LANGSMITH_API_KEY"] = LANGSMITH_API_KEY
    os.environ["LANGSMITH_PROJECT"] = LANGSMITH_PROJECT
    os.environ["LANGSMITH_ENDPOINT"] = LANGSMITH_ENDPOINT
    if LANGSMITH_WORKSPACE_ID:
        os.environ["LANGSMITH_WORKSPACE_ID"] = LANGSMITH_WORKSPACE_ID
    if LANGSMITH_TRACING:
        os.environ["LANGSMITH_TRACING"] = "true"

# --- Application settings ---
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173").strip()
ENVIRONMENT = os.getenv("ENVIRONMENT", "development").strip()
RAG_USE_SEMANTIC = _env_bool("RAG_USE_SEMANTIC", False)
RAG_TOP_K = _env_int("RAG_TOP_K", 3, 1, 8)
RAG_MIN_SCORE = float(os.getenv("RAG_MIN_SCORE", "0.18"))
RATE_LIMIT_PER_MINUTE = _env_int("RATE_LIMIT_PER_MINUTE", 120, 10, 10_000)
MAX_AUDIO_BYTES = _env_int("MAX_AUDIO_BYTES", 8 * 1024 * 1024, 4096, 32 * 1024 * 1024)
FOLLOW_UP_MAX_ATTEMPTS = _env_int("FOLLOW_UP_MAX_ATTEMPTS", 2, 1, 5)

SLOTS = (
    "09:00-11:00",
    "11:00-13:00",
    "14:00-16:00",
    "16:00-18:00",
)


@dataclass(frozen=True)
class ServiceStatus:
    postgres_configured: bool
    sql_fallback_active: bool
    mongodb_configured: bool
    gemini_configured: bool
    langsmith_tracing: bool
    rag_semantic: bool


def service_status() -> ServiceStatus:
    return ServiceStatus(
        postgres_configured=DATABASE_URL.startswith(("postgresql://", "postgresql+psycopg://")),
        sql_fallback_active=SQL_FALLBACK_ACTIVE,
        mongodb_configured=bool(MONGODB_URI),
        gemini_configured=bool(GEMINI_API_KEY),
        langsmith_tracing=bool(LANGSMITH_API_KEY and LANGSMITH_TRACING),
        rag_semantic=bool(GEMINI_API_KEY and RAG_USE_SEMANTIC),
    )
