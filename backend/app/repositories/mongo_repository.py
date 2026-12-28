"""MongoDB repository for transcripts, extracted JSON, decisions and escalations.

PostgreSQL owns transactional operational state; MongoDB owns the documentary
record of agent conversations and reasoning. When MONGODB_URI is absent this
repository reports `configured() == False` and does NOT silently substitute
PostgreSQL or local JSON files.
"""

import logging
from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Any

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.errors import PyMongoError
from pymongo.uri_parser import parse_uri

from backend.app.core.config import (
    MONGODB_DB,
    MONGODB_SERVER_SELECTION_TIMEOUT_MS,
    MONGODB_URI,
)

LOGGER = logging.getLogger("sevasetu.mongodb")


def _now() -> datetime:
    return datetime.now(timezone.utc)


class MongoRepository:
    """Separate MongoDB integration layer with explicit collection/index design."""

    COLLECTIONS = (
        "call_transcripts",
        "extracted_details",
        "agent_decisions",
        "escalations",
    )

    def __init__(
        self,
        uri: str = MONGODB_URI,
        db_name: str = MONGODB_DB,
        *,
        client: Any | None = None,
    ):
        self.uri = (uri or "").strip()
        self.db_name = db_name or "sevasetu_ai"
        if self.uri and client is None:
            parse_uri(self.uri)  # fail fast on malformed URIs
        self._client = client
        self._db = None
        self._indexes_ready = False
        self._indexing_in_progress = False  # Guard: prevents recursion while allowing retries after failure
        self._warned_unconfigured = False

    def configured(self) -> bool:
        return bool(self.uri or self._client is not None)

    def _get_database(self):
        """Lazily resolve the configured database without triggering index setup."""
        if not self.configured():
            return None
        if self._db is None:
            if self._client is None:
                self._client = MongoClient(
                    self.uri,
                    serverSelectionTimeoutMS=MONGODB_SERVER_SELECTION_TIMEOUT_MS,
                )
            self._db = self._client[self.db_name]
        return self._db

    @property
    def db(self):
        database = self._get_database()
        if (
            database is not None
            and not self._indexes_ready
            and not self._indexing_in_progress
        ):
            self._indexing_in_progress = True
            try:
                self.ensure_indexes()
            finally:
                self._indexing_in_progress = False
        return database

    def ensure_indexes(self) -> None:
        self._get_database()  # Ensure client and _db are initialized
        database = self._db  # Use _db directly, never self.db, to avoid recursion
        if database is None:
            return
        try:
            database["call_transcripts"].create_index(
                [("call_id", ASCENDING), ("visit_id", ASCENDING)], unique=True
            )
            database["call_transcripts"].create_index([("created_at", DESCENDING)])
            database["extracted_details"].create_index([("call_id", ASCENDING)])
            database["extracted_details"].create_index([("visit_id", ASCENDING)])
            database["agent_decisions"].create_index([("call_id", ASCENDING)])
            database["agent_decisions"].create_index([("visit_id", ASCENDING)])
            database["agent_decisions"].create_index([("created_at", DESCENDING)])
            database["escalations"].create_index([("visit_id", ASCENDING), ("status", ASCENDING)])
            database["escalations"].create_index([("reason_category", ASCENDING)])
            database["escalations"].create_index([("created_at", DESCENDING)])
            self._indexes_ready = True  # Only set True after successful creation
        except PyMongoError as error:
            LOGGER.warning("MongoDB index creation failed: %s", type(error).__name__)

    def ping(self) -> bool:
        """Read-only connectivity check. Does not create indexes or collections."""
        if not self.configured():
            return False
        try:
            # Use _get_database() instead of self.db to avoid triggering
            # ensure_indexes() — ping must remain a read-only connectivity check.
            database = self._get_database()
            if database is None:
                return False
            database.command("ping")
            return True
        except PyMongoError as error:
            LOGGER.warning("MongoDB ping failed: %s", type(error).__name__)
            return False

    def _warn_if_unconfigured(self, operation: str) -> None:
        if not self.configured() and not self._warned_unconfigured:
            LOGGER.warning(
                "MONGODB_URI is not configured; %s not persisted to MongoDB.", operation
            )
            self._warned_unconfigured = True

    def save_transcript(
        self,
        call_id: str,
        visit_id: int,
        customer_id: int,
        language: str,
        messages: list[dict[str, Any]],
    ) -> dict[str, Any] | None:
        self._warn_if_unconfigured("call transcript")
        database = self.db
        if database is None:
            return None
        document = {
            "call_id": call_id,
            "visit_id": visit_id,
            "customer_id": customer_id,
            "language": language,
            "messages": messages,
            "updated_at": _now(),
        }
        try:
            database["call_transcripts"].update_one(
                {"call_id": call_id},
                {"$set": document, "$setOnInsert": {"created_at": _now()}},
                upsert=True,
            )
            return document
        except PyMongoError as error:
            LOGGER.warning("Transcript save failed: %s", type(error).__name__)
            return None

    def save_extraction(
        self,
        call_id: str,
        visit_id: int,
        customer_id: int,
        extraction: dict[str, Any],
        raw_text: str,
        valid: bool,
        missing_fields: list[str],
    ) -> dict[str, Any] | None:
        self._warn_if_unconfigured("extracted details")
        database = self.db
        if database is None:
            return None
        document = {
            "call_id": call_id,
            "visit_id": visit_id,
            "customer_id": customer_id,
            "extraction": extraction,
            "raw_text": raw_text,
            "valid": valid,
            "missing_fields": missing_fields,
            "created_at": _now(),
        }
        try:
            database["extracted_details"].insert_one(document)
            return document
        except PyMongoError as error:
            LOGGER.warning("Extraction save failed: %s", type(error).__name__)
            return None

    def save_agent_decision(
        self,
        call_id: str,
        visit_id: int,
        customer_id: int,
        agent: str,
        decision: str,
        reason: str,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        self._warn_if_unconfigured("agent decision")
        database = self.db
        if database is None:
            return None
        document = {
            "call_id": call_id,
            "visit_id": visit_id,
            "customer_id": customer_id,
            "agent": agent,
            "decision": decision,
            "reason": reason,
            "details": details or {},
            "created_at": _now(),
        }
        try:
            database["agent_decisions"].insert_one(document)
            return document
        except PyMongoError as error:
            LOGGER.warning("Agent decision save failed: %s", type(error).__name__)
            return None

    def save_escalation(
        self,
        call_id: str,
        visit_id: int,
        customer_id: int,
        reason_category: str,
        reason: str,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        self._warn_if_unconfigured("human escalation")
        database = self.db
        if database is None:
            return None
        document = {
            "case_id": f"ESC-{visit_id}-{int(_now().timestamp())}",
            "call_id": call_id,
            "visit_id": visit_id,
            "customer_id": customer_id,
            "reason_category": reason_category,
            "reason": reason,
            "details": details or {},
            "status": "open",
            "created_at": _now(),
        }
        try:
            database["escalations"].insert_one(document)
            return document
        except PyMongoError as error:
            LOGGER.warning("Escalation save failed: %s", type(error).__name__)
            return None

    def get_escalations(self, status: str = "open", limit: int = 100) -> list[dict[str, Any]]:
        database = self.db
        if database is None:
            return []
        try:
            cursor = database["escalations"].find(
                {"status": status}, {"_id": 0}
            ).sort("created_at", DESCENDING).limit(limit)
            return list(cursor)
        except PyMongoError as error:
            LOGGER.warning("Escalation query failed: %s", type(error).__name__)
            return []

    def resolve_escalation(self, visit_id: int, resolution_note: str = "") -> int:
        database = self.db
        if database is None:
            return 0
        try:
            result = database["escalations"].update_many(
                {"visit_id": visit_id, "status": "open"},
                {
                    "$set": {
                        "status": "resolved",
                        "resolution_note": resolution_note,
                        "resolved_at": _now(),
                    }
                },
            )
            return result.modified_count
        except PyMongoError as error:
            LOGGER.warning("Escalation resolution failed: %s", type(error).__name__)
            return 0

    def get_transcript(self, call_id: str) -> dict[str, Any] | None:
        database = self.db
        if database is None:
            return None
        try:
            return database["call_transcripts"].find_one({"call_id": call_id}, {"_id": 0})
        except PyMongoError as error:
            LOGGER.warning("Transcript query failed: %s", type(error).__name__)
            return None

    def get_decisions(
        self, visit_id: int | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        database = self.db
        if database is None:
            return []
        query = {"visit_id": visit_id} if visit_id is not None else {}
        try:
            return list(
                database["agent_decisions"].find(query, {"_id": 0})
                .sort("created_at", DESCENDING)
                .limit(limit)
            )
        except PyMongoError as error:
            LOGGER.warning("Decision query failed: %s", type(error).__name__)
            return []


class InMemoryMongoRepository(MongoRepository):
    """Explicit test double injected by tests; never used in production."""

    def __init__(self):
        super().__init__(uri="", client=object())
        self._store: dict[str, list[dict[str, Any]]] = {name: [] for name in self.COLLECTIONS}

    def configured(self) -> bool:
        return True

    def ensure_indexes(self) -> None:
        self._indexes_ready = True

    def ping(self) -> bool:
        return True

    def save_transcript(self, call_id, visit_id, customer_id, language, messages):
        doc = {
            "call_id": call_id, "visit_id": visit_id, "customer_id": customer_id,
            "language": language, "messages": list(messages), "created_at": _now(),
            "updated_at": _now(),
        }
        self._store["call_transcripts"] = [
            d for d in self._store["call_transcripts"] if d["call_id"] != call_id
        ] + [doc]
        return doc

    def _insert(self, collection: str, document: dict[str, Any]) -> dict[str, Any]:
        self._store[collection].append(document)
        return document

    def save_extraction(self, call_id, visit_id, customer_id, extraction, raw_text, valid, missing_fields):
        return self._insert("extracted_details", {
            "call_id": call_id, "visit_id": visit_id, "customer_id": customer_id,
            "extraction": extraction, "raw_text": raw_text, "valid": valid,
            "missing_fields": missing_fields, "created_at": _now(),
        })

    def save_agent_decision(self, call_id, visit_id, customer_id, agent, decision, reason, details=None):
        return self._insert("agent_decisions", {
            "call_id": call_id, "visit_id": visit_id, "customer_id": customer_id,
            "agent": agent, "decision": decision, "reason": reason,
            "details": details or {}, "created_at": _now(),
        })

    def save_escalation(self, call_id, visit_id, customer_id, reason_category, reason, details=None):
        return self._insert("escalations", {
            "case_id": f"ESC-{visit_id}-{len(self._store['escalations']) + 1}",
            "call_id": call_id, "visit_id": visit_id, "customer_id": customer_id,
            "reason_category": reason_category, "reason": reason,
            "details": details or {}, "status": "open", "created_at": _now(),
        })

    def get_escalations(self, status="open", limit=100):
        return [d for d in self._store["escalations"] if d["status"] == status][-limit:]

    def resolve_escalation(self, visit_id, resolution_note=""):
        count = 0
        for doc in self._store["escalations"]:
            if doc["visit_id"] == visit_id and doc["status"] == "open":
                doc["status"] = "resolved"
                doc["resolution_note"] = resolution_note
                count += 1
        return count

    def get_transcript(self, call_id):
        for doc in self._store["call_transcripts"]:
            if doc["call_id"] == call_id:
                return doc
        return None

    def get_decisions(self, visit_id=None, limit=100):
        docs = self._store["agent_decisions"]
        if visit_id is not None:
            docs = [d for d in docs if d["visit_id"] == visit_id]
        return docs[-limit:][::-1]


_repository: MongoRepository | None = None


def get_mongo_repository() -> MongoRepository:
    global _repository
    if _repository is None:
        _repository = MongoRepository()
    return _repository


def set_mongo_repository(repo: MongoRepository | None) -> None:
    """Allow tests to inject an explicit repository."""
    global _repository
    _repository = repo


def get_mongo_dependency() -> Iterator[MongoRepository]:
    yield get_mongo_repository()
