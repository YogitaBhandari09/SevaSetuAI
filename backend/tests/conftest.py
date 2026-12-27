"""Deterministic test harness: isolated SQLite DB, mocked LLM, in-memory Mongo."""

from collections.abc import Iterator
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.ai.llm import SevaSetuLLM
from backend.app.database.db import Base
from backend.app.main import app
from backend.app.models import models  # noqa: F401 - register models
from backend.app.repositories.mongo_repository import InMemoryMongoRepository, set_mongo_repository
from backend.app.services import scheduling_service as scheduling
from backend.app.services.rag_service import RepairKnowledgeIndex
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
KNOWLEDGE_DIR = BASE_DIR / "knowledge_base"


@pytest.fixture()
def db_session() -> Iterator[Session]:
    # StaticPool shares a single in-memory database across connections, which is
    # required because the FastAPI TestClient runs endpoints in worker threads
    # that each check out their own connection (plain :memory: is per-connection).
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
    with factory() as session:
        scheduling.seed_demo_data(session, target_date=date.today() + timedelta(days=1))
        yield session
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture()
def mongo_repo() -> InMemoryMongoRepository:
    repo = InMemoryMongoRepository()
    set_mongo_repository(repo)
    return repo


@pytest.fixture()
def mock_llm() -> SevaSetuLLM:
    """Explicit mock LLM: no network calls, no paid API usage in tests."""
    def extractor(text: str, language: str):
        from backend.app.ai.offline_extractor import extract_offline
        return extract_offline(text, language).model_dump()

    def faq_responder(question: str, context_chunks: list[dict], language: str) -> str:
        if not context_chunks:
            return "I do not have reliable information about that in our knowledge base. A human specialist will assist you."
        return f"{context_chunks[0]['text']} (source: {context_chunks[0]['source']})"

    return SevaSetuLLM(api_key="", extractor=extractor, faq_responder=faq_responder)


@pytest.fixture()
def knowledge_index() -> RepairKnowledgeIndex:
    index = RepairKnowledgeIndex(
        KNOWLEDGE_DIR, BASE_DIR / "data" / "test_chroma", min_score=0.18
    )
    index.ensure_index(rebuild=True)
    return index


@pytest.fixture()
def deps(db_session, mongo_repo, mock_llm, knowledge_index) -> dict:
    from backend.app.agent.graph import build_dependencies
    return build_dependencies(
        db_session,
        llm=mock_llm,
        mongo=mongo_repo,
        knowledge=knowledge_index,
    )


@pytest.fixture()
def client(db_session, mongo_repo, mock_llm, knowledge_index):
    from backend.app.api.sevasetu import clear_sessions

    def override_db() -> Iterator[Session]:
        yield db_session

    app.dependency_overrides[__import__("backend.app.database.db", fromlist=["get_db"]).get_db] = override_db
    app.dependency_overrides[
        __import__("backend.app.repositories.mongo_repository", fromlist=["get_mongo_dependency"]).get_mongo_dependency
    ] = lambda: mongo_repo
    # Inject mock LLM and knowledge index into workflow dependencies.
    import backend.app.api.sevasetu as api_module
    original_build = api_module.build_dependencies

    def patched_build(db, **kwargs):
        return original_build(db, llm=mock_llm, mongo=mongo_repo, knowledge=knowledge_index)

    api_module.build_dependencies = patched_build
    clear_sessions()
    with TestClient(app) as test_client:
        yield test_client
    api_module.build_dependencies = original_build
    app.dependency_overrides.clear()
    clear_sessions()
