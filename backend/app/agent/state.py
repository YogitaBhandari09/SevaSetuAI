"""Typed shared state for the SevaSetu AI LangGraph workflow."""

from typing import Any, Literal, TypedDict


class SevaSetuState(TypedDict, total=False):
    # Call / visit identity
    session_id: str
    call_id: str
    visit_id: int
    customer_id: int
    language: Literal["en", "hi"]
    input_type: Literal["key", "text", "no_answer"]
    user_input: str
    stage: str
    visit_status: str
    customer_opt_out: bool
    confirmed_this_call: bool

    # Calling agent output
    call_intent: str
    call_outcome: str
    key_pressed: str | None
    agent_message: str
    transcript: list[dict[str, Any]]

    # Detail collection agent output
    extracted: dict[str, Any]
    raw_text_accumulated: str
    validation_status: str  # valid | missing_fields | ambiguous_time | urgent | human_required
    missing_fields: list[str]
    is_urgent: bool
    requires_human: bool
    escalation_reason: str

    # RAG output
    is_faq: bool
    rag_sources: list[str]
    rag_answer: str
    rag_supported: bool

    # Decision agent output
    decision: dict[str, Any]
    decision_reason: str
    final_status: str

    # Injected dependencies and persistence / errors
    dependencies: dict[str, Any]
    mongo_persisted: bool
    error: str
