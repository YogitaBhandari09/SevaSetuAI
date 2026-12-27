"""SevaSetu AI LangGraph workflow: three specialized agents + shared typed state.

START -> load_customer_and_visit -> calling_agent -> conditional routing
      -> detail_collection_agent -> validate_extracted_details -> conditional
      -> rag_node -> conditional
      -> human_handoff_node -> decision_agent -> persist_and_end -> END
"""

import logging
from collections.abc import Callable
from typing import Any

from langgraph.graph import END, START, StateGraph
from langsmith import traceable
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.agent.prompts import CALLING_MESSAGE, CALLING_MESSAGE_HI, localized
from backend.app.agent.state import SevaSetuState
from backend.app.agents.calling_agent import calling_agent_node, route_after_calling
from backend.app.agents.decision_agent import decision_agent_node
from backend.app.agents.detail_agent import (
    detail_collection_agent_node,
    human_handoff_node,
    rag_node,
    route_after_rag,
    route_after_validation,
)
from backend.app.agents.validation import validate_extraction
from backend.app.core.config import GEMINI_API_KEY, GEMINI_EMBEDDING_MODEL, RAG_USE_SEMANTIC
from backend.app.models.models import CallResponse, Customer, Visit
from backend.app.repositories.mongo_repository import MongoRepository, get_mongo_repository
from backend.app.schemas.schemas import RepairExtraction
from backend.app.services.rag_service import GeminiEmbeddingProvider, RepairKnowledgeIndex
from backend.app.services import scheduling_service as scheduling
from pathlib import Path

LOGGER = logging.getLogger("sevasetu.graph")

BASE_DIR = Path(__file__).resolve().parents[3]
KNOWLEDGE_DIR = BASE_DIR / "knowledge_base"
VECTOR_DIR = BASE_DIR / "data" / "chroma"

_embedding_provider = (
    GeminiEmbeddingProvider(GEMINI_API_KEY, GEMINI_EMBEDDING_MODEL)
    if GEMINI_API_KEY and RAG_USE_SEMANTIC
    else None
)
default_knowledge_index = RepairKnowledgeIndex(
    KNOWLEDGE_DIR,
    VECTOR_DIR,
    _embedding_provider.embed if _embedding_provider and _embedding_provider.client else None,
)
default_knowledge_index.ensure_index(rebuild=False)


def build_dependencies(
    db: Session,
    *,
    llm: Any = None,
    mongo: MongoRepository | None = None,
    knowledge: RepairKnowledgeIndex | None = None,
) -> dict[str, Any]:
    """Injectable dependencies make every workflow path deterministic in tests."""
    from backend.app.ai.llm import SevaSetuLLM

    return {
        "db": db,
        "llm": llm or SevaSetuLLM(),
        "mongo": mongo if mongo is not None else get_mongo_repository(),
        "knowledge": knowledge or default_knowledge_index,
    }


def load_customer_and_visit(state: SevaSetuState) -> SevaSetuState:
    db: Session = state["dependencies"]["db"]
    visit = db.get(Visit, int(state["visit_id"]))
    if visit is None:
        raise ValueError(f"Visit {state['visit_id']} not found.")
    customer = db.get(Customer, visit.customer_id)
    if customer is None:
        raise ValueError(f"Customer {visit.customer_id} not found.")
    state["customer_id"] = customer.id
    state["visit_status"] = visit.status
    state["customer_opt_out"] = bool(customer.opt_out)
    state["language"] = state.get("language") or customer.preferred_language or "en"
    state["transcript"] = list(state.get("transcript") or [])
    if not state["transcript"] and state.get("stage", "calling") == "calling":
        state["transcript"].append({
            "role": "agent",
            "content": localized(CALLING_MESSAGE, CALLING_MESSAGE_HI, state["language"]),
        })
    return state


def validate_extracted_details(state: SevaSetuState) -> SevaSetuState:
    """Explicit deterministic validation node after structured LLM output."""
    extracted = state.get("extracted")
    if not extracted:
        state["validation_status"] = "missing_fields"
        state["missing_fields"] = ["appliance", "problem", "location", "preferred_time_slot"]
        state["requires_human"] = False
        return state
    model = RepairExtraction.model_validate(extracted)
    validation = validate_extraction(model, state.get("raw_text_accumulated", ""))
    state.update(validation)
    state["extracted"] = model.model_dump()
    return state


def persist_and_end(state: SevaSetuState) -> SevaSetuState:
    """Persist every interaction to PostgreSQL and documentary logs to MongoDB."""
    deps = state.get("dependencies") or {}
    db: Session = deps["db"]
    mongo: MongoRepository | None = deps.get("mongo")
    visit = db.get(Visit, int(state["visit_id"]))
    if visit is None:
        return state

    outcome = state.get("call_outcome", "unknown")
    reason = state.get("decision_reason") or (
        "No schedule change; customer response logged."
    )
    visit.decision_reason = reason[:300]
    if state.get("final_status") and state["final_status"] in {
        "scheduled", "confirmed", "cancelled", "rescheduled", "no_answer",
        "invalid_response", "human_review",
    }:
        if outcome != "noop":
            visit.status = state["final_status"]
    visit.is_urgent = bool(state.get("is_urgent") or visit.is_urgent)
    visit.requires_human = bool(
        state.get("requires_human")
        or (state.get("validation_status") == "ambiguous_time")
        or visit.requires_human
    )
    if outcome in {"confirm", "reschedule", "correction_reschedule", "details_collected"} and state.get("extracted"):
        extracted = state["extracted"]
        visit.appliance_type = extracted.get("appliance") if extracted.get("appliance") != "unknown" else visit.appliance_type
        visit.problem = extracted.get("problem") if extracted.get("problem") != "unknown" else visit.problem
        visit.address = extracted.get("address") or visit.address
        visit.landmark = extracted.get("landmark") or visit.landmark
        visit.preferred_time_slot = extracted.get("preferred_time_slot") or visit.preferred_time_slot
    db.commit()

    scheduling.record_call_response(
        db,
        call_id=state.get("call_id", ""),
        visit=visit,
        stage=state.get("stage", "calling"),
        input_type=state.get("input_type", "text"),
        user_input=state.get("user_input", ""),
        outcome=outcome,
        key_pressed=state.get("key_pressed"),
        agent_message=state.get("agent_message", ""),
    )

    mongo_persisted = False
    if mongo is not None and mongo.configured():
        try:
            mongo.save_transcript(
                call_id=state.get("call_id", ""),
                visit_id=visit.id,
                customer_id=visit.customer_id,
                language=state.get("language", "en"),
                messages=state.get("transcript") or [],
            )
            if state.get("extracted"):
                mongo.save_extraction(
                    call_id=state.get("call_id", ""),
                    visit_id=visit.id,
                    customer_id=visit.customer_id,
                    extraction=state["extracted"],
                    raw_text=state.get("raw_text_accumulated", ""),
                    valid=state.get("validation_status") == "valid",
                    missing_fields=state.get("missing_fields", []),
                )
            if state.get("decision") or reason:
                mongo.save_agent_decision(
                    call_id=state.get("call_id", ""),
                    visit_id=visit.id,
                    customer_id=visit.customer_id,
                    agent="decision_and_scheduling_agent" if state.get("decision") else "calling_agent",
                    decision=outcome,
                    reason=reason,
                    details=state.get("decision") or {},
                )
            mongo_persisted = True
        except Exception as error:
            LOGGER.warning("MongoDB persistence failed: %s", type(error).__name__)
    state["mongo_persisted"] = mongo_persisted
    return state


def route_after_detail_collection(state: SevaSetuState) -> str:
    """Route FAQ questions raised during detail collection to RAG."""
    if state.get("is_faq"):
        return "rag_node"
    return "validate_extracted_details"


def build_graph() -> Any:
    graph = StateGraph(SevaSetuState)
    graph.add_node("load_customer_and_visit", load_customer_and_visit)
    graph.add_node("calling_agent", calling_agent_node)
    graph.add_node("detail_collection_agent", detail_collection_agent_node)
    graph.add_node("validate_extracted_details", validate_extracted_details)
    graph.add_node("rag_node", rag_node)
    graph.add_node("human_handoff_node", human_handoff_node)
    graph.add_node("decision_agent", decision_agent_node)
    graph.add_node("persist_and_end", persist_and_end)

    graph.add_edge(START, "load_customer_and_visit")
    graph.add_edge("load_customer_and_visit", "calling_agent")
    graph.add_conditional_edges(
        "calling_agent",
        route_after_calling,
        {
            "rag_node": "rag_node",
            "persist_and_end": "persist_and_end",
            "decision_agent": "decision_agent",
            "detail_collection_agent": "detail_collection_agent",
        },
    )
    graph.add_conditional_edges(
        "detail_collection_agent",
        route_after_detail_collection,
        {
            "rag_node": "rag_node",
            "validate_extracted_details": "validate_extracted_details",
        },
    )
    graph.add_conditional_edges(
        "validate_extracted_details",
        route_after_validation,
        {
            "human_handoff_node": "human_handoff_node",
            "decision_agent": "decision_agent",
            "persist_and_end": "persist_and_end",
        },
    )
    graph.add_conditional_edges(
        "rag_node",
        route_after_rag,
        {
            "human_handoff_node": "human_handoff_node",
            "persist_and_end": "persist_and_end",
        },
    )
    graph.add_edge("human_handoff_node", "decision_agent")
    graph.add_edge("decision_agent", "persist_and_end")
    graph.add_edge("persist_and_end", END)
    return graph.compile()


workflow = build_graph()


@traceable(name="sevasetu_call_workflow", run_type="chain")
def invoke_workflow(state: SevaSetuState) -> SevaSetuState:
    """Entry point with LangSmith tracing metadata and error containment."""
    try:
        return workflow.invoke(state)
    except Exception as error:
        LOGGER.exception(
            "Workflow execution failed visit_id=%s error_type=%s",
            state.get("visit_id"), type(error).__name__,
        )
        return {
            **state,
            "error": f"Workflow error: {type(error).__name__}",
            "agent_message": (
                "We could not process that request right now. A human coordinator will review it."
                if state.get("language", "en") == "en"
                else "अभी इस अनुरोध को संसाधित नहीं कर सके। एक मानव समन्वयक इसकी समीक्षा करेंगे।"
            ),
            "final_status": "human_review",
            "requires_human": True,
        }
