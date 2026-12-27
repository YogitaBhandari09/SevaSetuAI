"""Run two representative SevaSetu LangGraph simulations for LangSmith tracing.

When LANGSMITH_API_KEY and LANGSMITH_TRACING=true are set, LangChain/LangGraph
automatically emit traces to the configured LANGSMITH_PROJECT. Without external
credentials this script still runs offline using an isolated in-memory SQLite DB
and the deterministic offline extractor so no paid API calls are made.

Usage:
    python scripts/demo_langsmith_traces.py
"""

import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.agent.graph import build_dependencies, invoke_workflow
from backend.app.ai.llm import SevaSetuLLM
from backend.app.ai.offline_extractor import extract_offline
from backend.app.core.config import LANGSMITH_PROJECT, service_status
from backend.app.database.db import Base
from backend.app.models import models  # noqa: F401
from backend.app.repositories.mongo_repository import InMemoryMongoRepository
from backend.app.services import scheduling_service as scheduling
from backend.app.services.rag_service import RepairKnowledgeIndex


def _build_offline_llm() -> SevaSetuLLM:
    def extractor(text: str, language: str):
        return extract_offline(text, language).model_dump()

    def faq_responder(_question: str, context_chunks: list[dict], _language: str) -> str:
        if not context_chunks:
            return "I do not have reliable information about that. A human specialist will assist you."
        return f"{context_chunks[0]['text']} (source: {context_chunks[0]['source']})"

    return SevaSetuLLM(api_key="", extractor=extractor, faq_responder=faq_responder)


def main() -> None:
    status = service_status()
    print(f"LangSmith tracing enabled: {status.langsmith_tracing} (project: {LANGSMITH_PROJECT})")
    print(f"Gemini live configured: {status.gemini_configured} (using offline mock extractor)")

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _fk(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    mongo = InMemoryMongoRepository()
    knowledge = RepairKnowledgeIndex(ROOT / "knowledge_base", ROOT / "data" / "test_chroma", min_score=0.18)
    knowledge.ensure_index(rebuild=True)

    with factory() as db:
        scheduling.seed_demo_data(db, target_date=date.today() + timedelta(days=1))
        deps = build_dependencies(db, llm=_build_offline_llm(), mongo=mongo, knowledge=knowledge)

        cases = [
            ("trace-demo-wrong-key", 1, "en", "7", "keypress", "calling"),
            ("trace-demo-urgent", 2, "en", "There is a burning smell from my fridge!", "text", "collecting_details"),
        ]
        for call_id, visit_id, lang, user_input, input_type, stage in cases:
            result = invoke_workflow(
                {
                    "session_id": f"DEMO-{visit_id}",
                    "call_id": call_id,
                    "visit_id": visit_id,
                    "customer_id": None,
                    "language": lang,
                    "input_type": input_type,
                    "user_input": user_input,
                    "stage": stage,
                    "transcript": [],
                    "confirmed_this_call": False,
                    "raw_text_accumulated": "",
                    "extracted": None,
                    "dependencies": deps,
                }
            )
            print(
                f"[{call_id}] outcome={result.get('outcome')} "
                f"status={result.get('final_status')} "
                f"requires_human={result.get('requires_human')} "
                f"reason={result.get('decision_reason')}"
            )

    engine.dispose()


if __name__ == "__main__":
    main()
