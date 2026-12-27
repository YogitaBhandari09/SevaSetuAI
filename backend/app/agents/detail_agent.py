"""Agent 2: Detail Collection Agent + deterministic validation and RAG node."""

import logging
from typing import Any

from backend.app.agent.prompts import (
    AMBIGUOUS_TIME_MESSAGE,
    AMBIGUOUS_TIME_MESSAGE_HI,
    FOLLOW_UP_QUESTIONS,
    HUMAN_HANDOFF_MESSAGE,
    HUMAN_HANDOFF_MESSAGE_HI,
    URGENT_HANDOFF_MESSAGE,
    URGENT_HANDOFF_MESSAGE_HI,
    UNSUPPORTED_KB_EN,
    UNSUPPORTED_KB_HI,
    localized,
)
from backend.app.agent.state import SevaSetuState
from backend.app.agents.validation import is_faq_question, validate_extraction
from backend.app.core.config import RAG_TOP_K
from backend.app.schemas.schemas import RepairExtraction

LOGGER = logging.getLogger("sevasetu.agents.detail")

FOLLOW_UP_HI = {
    "appliance": "कृपया बताएँ कि कौन-सा उपकरण खराब है (वॉशिंग मशीन, फ्रिज, एसी या माइक्रोवेव)?",
    "problem": "उपकरण में क्या खराबी है?",
    "location": "कृपया अपना पता या नज़दीकी लैंडमार्क बताएँ।",
    "preferred_time_slot": "कल के लिए सटीक समय चुनें: 09:00-11:00, 11:00-13:00, 14:00-16:00 या 16:00-18:00?",
}


def _append_turn(state: SevaSetuState, user_text: str, agent_message: str) -> list[dict[str, Any]]:
    transcript = list(state.get("transcript") or [])
    if user_text:
        transcript.append({"role": "customer", "content": user_text})
    if agent_message:
        transcript.append({"role": "agent", "content": agent_message})
    return transcript


def _merge_extraction(
    previous: dict[str, Any] | None, current: RepairExtraction
) -> RepairExtraction:
    if not previous:
        return current
    merged = current.model_dump()
    for key, value in previous.items():
        if key not in merged or merged[key] in (None, "", "unknown", False):
            if value not in (None, "", "unknown", False):
                merged[key] = value
    return RepairExtraction.model_validate(merged)


def detail_collection_agent_node(state: SevaSetuState) -> SevaSetuState:
    language = state.get("language", "en")
    user_input = (state.get("user_input") or "").strip()
    deps = state.get("dependencies") or {}
    llm = deps["llm"]

    if is_faq_question(user_input):
        state["is_faq"] = True
        state["call_outcome"] = "faq"
        state["agent_message"] = ""
        state["transcript"] = _append_turn(state, user_input, "")
        return state

    accumulated = " ".join(
        part for part in [str(state.get("raw_text_accumulated") or ""), user_input] if part
    ).strip()
    state["raw_text_accumulated"] = accumulated

    extraction = llm.extract_details(accumulated, language)
    extraction = _merge_extraction(state.get("extracted"), extraction)
    validation = validate_extraction(extraction, accumulated)
    state["extracted"] = extraction.model_dump()
    state.update(validation)
    state["call_outcome"] = "details_collected"

    status = validation["validation_status"]
    if status == "urgent":
        message = localized(URGENT_HANDOFF_MESSAGE, URGENT_HANDOFF_MESSAGE_HI, language)
    elif status == "ambiguous_time":
        message = localized(AMBIGUOUS_TIME_MESSAGE, AMBIGUOUS_TIME_MESSAGE_HI, language)
        if validation["escalation_reason"] == "ambiguous_preferred_time":
            message += " " + localized(HUMAN_HANDOFF_MESSAGE, HUMAN_HANDOFF_MESSAGE_HI, language)
    elif status == "human_required":
        message = localized(HUMAN_HANDOFF_MESSAGE, HUMAN_HANDOFF_MESSAGE_HI, language)
    elif status == "missing_fields":
        first = validation["missing_fields"][0]
        question = FOLLOW_UP_HI.get(first, FOLLOW_UP_QUESTIONS[first]) if language == "hi" else FOLLOW_UP_QUESTIONS[first]
        message = question
    else:
        message = (
            "Details recorded. I will now check technician availability and confirm your slot."
            if language == "en"
            else "जानकारी दर्ज कर ली गई है। अब मैं तकनीशियन की उपलब्धता जाँचकर स्लॉट की पुष्टि करूँगा।"
        )

    state["agent_message"] = message
    state["transcript"] = _append_turn(state, user_input, message)
    LOGGER.info(
        "Detail collection visit_id=%s status=%s missing=%s urgent=%s",
        state.get("visit_id"), status, validation["missing_fields"], validation["is_urgent"],
    )
    return state


def route_after_validation(state: SevaSetuState) -> str:
    status = state.get("validation_status", "missing_fields")
    if status in {"valid", "missing_fields"} and not state.get("requires_human"):
        return "decision_agent" if status == "valid" else "persist_and_end"
    return "human_handoff_node"


def rag_node(state: SevaSetuState) -> SevaSetuState:
    language = state.get("language", "en")
    question = (state.get("user_input") or "").strip()
    deps = state.get("dependencies") or {}
    knowledge = deps["knowledge"]
    llm = deps["llm"]

    chunks = knowledge.retrieve(question, limit=RAG_TOP_K)
    state["rag_sources"] = sorted({item.get("source", "knowledge") for item in chunks})
    if chunks:
        state["rag_supported"] = True
        state["rag_answer"] = llm.answer_faq(question, chunks, language)
    else:
        state["rag_supported"] = False
        state["rag_answer"] = localized(UNSUPPORTED_KB_EN, UNSUPPORTED_KB_HI, language)
        state["requires_human"] = True
        state["escalation_reason"] = "unsupported_faq"
        state["call_outcome"] = "faq_unsupported"

    state["agent_message"] = state["rag_answer"]
    state["transcript"] = _append_turn(state, question, state["rag_answer"])
    state["final_status"] = state.get("visit_status", "scheduled")
    LOGGER.info(
        "RAG node visit_id=%s supported=%s sources=%s",
        state.get("visit_id"), state["rag_supported"], state["rag_sources"],
    )
    return state


def route_after_rag(state: SevaSetuState) -> str:
    if not state.get("rag_supported"):
        return "human_handoff_node"
    return "persist_and_end"


def human_handoff_node(state: SevaSetuState) -> SevaSetuState:
    language = state.get("language", "en")
    reason = state.get("escalation_reason") or "requires_human_review"
    state["final_status"] = "human_review"
    state["requires_human"] = True
    state["call_outcome"] = "human_handoff"
    state["decision_reason"] = (
        "Escalated to human coordinator: "
        + reason.replace("_", " ")
        + "; no automatic schedule assignment made."
    )
    if not state.get("agent_message"):
        state["agent_message"] = localized(
            HUMAN_HANDOFF_MESSAGE, HUMAN_HANDOFF_MESSAGE_HI, language
        )
        state["transcript"] = _append_turn(state, state.get("user_input", ""), state["agent_message"])

    mongo = (state.get("dependencies") or {}).get("mongo")
    if mongo is not None:
        mongo.save_escalation(
            call_id=state.get("call_id", ""),
            visit_id=int(state["visit_id"]),
            customer_id=int(state["customer_id"]),
            reason_category=reason,
            reason=state["decision_reason"],
            details={
                "extracted": state.get("extracted"),
                "missing_fields": state.get("missing_fields", []),
                "rag_sources": state.get("rag_sources", []),
            },
        )
    return state
