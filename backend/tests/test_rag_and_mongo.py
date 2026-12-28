"""Tests for ChromaDB/lexical RAG, MongoDB repository contract, and env config."""

import json
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.dialects import postgresql

from backend.app.core import config
from backend.app.models.models import TechnicianSlot
from backend.app.repositories.mongo_repository import InMemoryMongoRepository, MongoRepository
from backend.app.schemas.schemas import RepairExtraction
from backend.app.services.rag_service import RepairKnowledgeIndex

BASE_DIR = Path(__file__).resolve().parents[2]


def _index() -> RepairKnowledgeIndex:
    index = RepairKnowledgeIndex(BASE_DIR / "knowledge_base", BASE_DIR / "data" / "test_chroma", min_score=0.18)
    index.ensure_index(rebuild=True)
    return index


def test_knowledge_files_present_and_mocked():
    kb = BASE_DIR / "knowledge_base"
    files = {p.name for p in kb.iterdir() if p.is_file()}
    assert {"repair_faqs.md", "appliance_categories.md", "supported_services.md",
            "service_policies.md", "mock_price_list.md", "categories.json"} <= files
    assert "MOCK" in (kb / "mock_price_list.md").read_text(encoding="utf-8")


def test_rag_retrieves_sources_and_refuses_unsupported():
    index = _index()
    results = index.retrieve("washing machine water leakage repair mock price INR", limit=3)
    sources = {item["source"] for item in results}
    assert "mock_price_list.md" in sources
    assert all(item["text"] and item["source"] for item in results)
    assert index.retrieve("how much to rent a helicopter for a wedding") == []


def test_rag_hindi_query_refuses_rather_than_invents():
    # The knowledge base is English-only and retrieval is lexical, so a purely
    # Hindi query must return no chunks (refuse) rather than fabricate an answer.
    index = _index()
    results = index.retrieve("वॉशिंग मशीन पानी लीक की मरम्मत कितना खर्च", limit=3)
    assert results == []


def test_postgres_ddl_includes_partial_unique_index():
    from sqlalchemy.schema import CreateTable, CreateIndex
    ddl = str(CreateTable(TechnicianSlot.__table__).compile(dialect=postgresql.dialect()))
    assert "UNIQUE (" in ddl and "technician_id" in ddl and "slot_date" in ddl and "slot_code" in ddl
    indexes = [str(CreateIndex(idx).compile(dialect=postgresql.dialect())) for idx in TechnicianSlot.__table__.indexes]
    assert any("UNIQUE" in i and "status = 'reserved'" in i for i in indexes)


def test_mongo_repository_unconfigured_does_not_substitute_postgres():
    repo = MongoRepository(uri="")
    assert repo.configured() is False
    assert repo.db is None
    assert repo.ping() is False
    assert repo.save_transcript("c1", 1, 1, "en", []) is None
    assert repo.get_escalations() == []


def test_mongo_repository_initializes_indexes_without_recursion():
    class _FakeCollection:
        def __init__(self):
            self.created = []

        def create_index(self, keys, unique=False):
            self.created.append((keys, unique))
            return "idx"

    class _FakeDatabase:
        def __init__(self):
            self.collections = {name: _FakeCollection() for name in MongoRepository.COLLECTIONS}
            self.commands = []

        def __getitem__(self, name):
            return self.collections[name]

        def command(self, command):
            self.commands.append(command)
            return {"ok": 1}

    class _FakeClient:
        def __init__(self, database):
            self.database = database

        def __getitem__(self, _name):
            return self.database

    database = _FakeDatabase()
    repo = MongoRepository(
        uri="mongodb://localhost:27017", db_name="sevasetu_ai", client=_FakeClient(database)
    )
    assert repo.ping() is True
    assert database.commands == ["ping"]
    assert repo.db is database
    transcripts = database.collections["call_transcripts"].created
    assert transcripts[0] == ([("call_id", 1), ("visit_id", 1)], True)
    assert sum(len(c.created) for c in database.collections.values()) == 10
    _ = repo.db  # idempotent: indexes are created only once
    assert sum(len(c.created) for c in database.collections.values()) == 10


def test_mongo_repository_documents_and_escalation_query():
    repo = InMemoryMongoRepository()
    assert repo.configured() and repo.ping()
    repo.save_transcript("CALL-1", 1, 1, "en", [{"role": "agent", "content": "Hello!"}])
    repo.save_extraction("CALL-1", 1, 1, {"appliance": "washing_machine"}, "washing machine", True, [])
    repo.save_agent_decision("CALL-1", 1, 1, "calling_agent", "confirm", "Customer pressed 1")
    repo.save_escalation("CALL-2", 2, 2, "urgent_safety", "Burning smell reported")

    transcript = repo.get_transcript("CALL-1")
    assert transcript["call_id"] == "CALL-1" and transcript["messages"][0]["role"] == "agent"
    assert isinstance(transcript["created_at"], datetime)
    assert repo.get_decisions(visit_id=1)[0]["reason"] == "Customer pressed 1"
    open_cases = repo.get_escalations(status="open")
    assert len(open_cases) == 1 and open_cases[0]["reason_category"] == "urgent_safety"
    assert repo.resolve_escalation(2, "Supervisor inspected") == 1
    assert repo.get_escalations(status="open") == []
    assert repo.get_escalations(status="resolved")[0]["resolution_note"] == "Supervisor inspected"


def test_env_files_have_no_hardcoded_keys():
    env_example = (BASE_DIR / ".env.example").read_text(encoding="utf-8")
    for name in ("GEMINI_API_KEY", "GEMINI_MODEL", "LANGSMITH_API_KEY", "LANGSMITH_TRACING",
                 "LANGSMITH_PROJECT", "DATABASE_URL", "MONGODB_URI"):
        assert name in env_example
    assert "LANGSMITH_PROJECT=SevaSetuAI" in env_example
    for line in env_example.splitlines():
        if "=" in line and not line.strip().startswith("#"):
            key, value = line.split("=", 1)
            assert not value.strip() or "your_" in value.lower() or "localhost" in value.lower() or \
                key in {"LANGSMITH_TRACING", "GEMINI_MODEL", "LANGSMITH_PROJECT", "MONGODB_DB",
                        "MONGODB_SERVER_SELECTION_TIMEOUT_MS", "FRONTEND_URL", "ENVIRONMENT",
                        "VITE_API_URL", "GEMINI_EMBEDDING_MODEL", "GEMINI_AUDIO_MODEL",
                        "GEMINI_REQUEST_TIMEOUT_MS", "GEMINI_MAX_ATTEMPTS", "LANGSMITH_ENDPOINT",
                        "RAG_USE_SEMANTIC", "RAG_TOP_K", "RAG_MIN_SCORE", "RATE_LIMIT_PER_MINUTE",
                        "MAX_AUDIO_BYTES", "FOLLOW_UP_MAX_ATTEMPTS"}
    assert config.LANGSMITH_PROJECT == "SevaSetuAI"


def test_training_examples_jsonl_exactly_ten_and_schema_valid():
    lines = (BASE_DIR / "data" / "training_examples.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 10
    scenarios = []
    for line in lines:
        row = json.loads(line)
        model = RepairExtraction.model_validate(row)
        assert set(RepairExtraction.model_fields) <= set(row)
        assert model.language in {"en", "hi"}
        scenarios.append(row["scenario"])
    assert len(set(scenarios)) == 10
    assert any("urgent" in s for s in scenarios)
    assert any("ambiguous" in s for s in scenarios)
    assert any("cancellation" in s for s in scenarios)
    assert any("reschedule" in s for s in scenarios)


def test_hindi_and_english_ambiguous_time_detection():
    from backend.app.agents.validation import is_vague_time, validate_extraction

    for phrase in (
        "sometime after lunch, maybe",
        "दोपहर के बाद आ जाना",
        "कभी भी आ सकते हैं",
        "शाम को किसी समय",
    ):
        assert is_vague_time(phrase), f"Expected vague time match for: {phrase}"

    extraction = RepairExtraction(
        appliance="microwave",
        problem="not_heating",
        address="12 Demo Lane",
        preferred_time_slot=None,
        language="hi",
    )
    result = validate_extraction(extraction, "कभी भी आ सकते हैं")
    assert result["validation_status"] == "ambiguous_time"
    assert result["requires_human"] is True
    assert result["escalation_reason"] == "ambiguous_preferred_time"


def test_detail_collection_faq_routes_to_rag_node():
    from backend.app.agent.graph import route_after_detail_collection

    assert route_after_detail_collection({"is_faq": True}) == "rag_node"
    assert route_after_detail_collection({"is_faq": False}) == "validate_extracted_details"
    assert route_after_detail_collection({}) == "validate_extracted_details"


def test_unsupported_faq_creates_single_mongo_escalation(deps, mongo_repo):
    from backend.app.agent.graph import invoke_workflow

    class EmptyKnowledge:
        def retrieve(self, query, limit=3):
            return []

    deps["knowledge"] = EmptyKnowledge()
    result = invoke_workflow(
        {
            "session_id": "FAQ-ONCE",
            "call_id": "CALL-FAQ-ONCE",
            "visit_id": 1,
            "customer_id": None,
            "language": "en",
            "input_type": "text",
            "user_input": "How much will the repair cost?",
            "stage": "calling",
            "transcript": [],
            "confirmed_this_call": False,
            "raw_text_accumulated": "",
            "extracted": None,
            "dependencies": deps,
        }
    )
    assert result["final_status"] == "human_review"
    assert result["rag_supported"] is False
    escalations = [e for e in mongo_repo.get_escalations() if e["call_id"] == "CALL-FAQ-ONCE"]
    assert len(escalations) == 1
    assert escalations[0]["reason_category"] == "unsupported_faq"
