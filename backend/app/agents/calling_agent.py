"""Agent 1: Calling Agent — keypad handling, corrections, no-answer and opt-out."""

import logging
from typing import Any

from backend.app.agent.prompts import (
    CALLING_MESSAGE,
    CALLING_MESSAGE_HI,
    INVALID_KEY_MESSAGE,
    INVALID_KEY_MESSAGE_HI,
    NO_ANSWER_MESSAGE,
    NO_ANSWER_MESSAGE_HI,
    OPT_OUT_MESSAGE,
    OPT_OUT_MESSAGE_HI,
    localized,
)
from backend.app.agents.validation import (
    CANCEL_RE,
    CONFIRM_RE,
    CORRECTION_CANCEL_RE,
    CORRECTION_RESCHEDULE_RE,
    RESCHEDULE_RE,
    RESCHEDULE_TEXT_RE,
    is_correction_cancel,
    is_correction_reschedule,
    is_faq_question,
    is_no_answer,
    is_opt_out,
)
from backend.app.agent.state import SevaSetuState

LOGGER = logging.getLogger("sevasetu.agents.calling")

DETAIL_PROMPT_EN = (
    "Thank you for confirming. Please share the appliance type and problem, "
    "your address and a nearby landmark, and your preferred exact two-hour "
    "window for tomorrow (09:00-11:00, 11:00-13:00, 14:00-16:00 or 16:00-18:00)."
)
DETAIL_PROMPT_HI = (
    "पुष्टि के लिए धन्यवाद। कृपया उपकरण का प्रकार और खराबी, पता व नज़दीकी लैंडमार्क, "
    "और कल के लिए सटीक दो घंटे का समय (09:00-11:00, 11:00-13:00, 14:00-16:00 "
    "या 16:00-18:00) बताएँ।"
)
RESCHEDULE_PROMPT_EN = (
    "Let's reschedule. Please share the appliance type and problem, your address "
    "and landmark, and the exact two-hour window you prefer tomorrow."
)
RESCHEDULE_PROMPT_HI = (
    "आइए समय बदलते हैं। कृपया उपकरण और खराबी, पता व लैंडमार्क, और कल के लिए "
    "सटीक दो घंटे का पसंदीदा समय बताएँ।"
)
CORRECTION_CANCEL_EN = (
    "I have cancelled your previous confirmation and released the reserved slot. "
    "We will check the waiting list and confirm any update."
)
CORRECTION_CANCEL_HI = (
    "मैंने आपकी पिछली पुष्टि रद्द कर दी है और आरक्षित स्लॉट मुक्त कर दिया है। "
    "हम प्रतीक्षा सूची की जाँच करेंगे।"
)


def _append_turn(state: SevaSetuState, user_text: str, agent_message: str) -> list[dict[str, Any]]:
    transcript = list(state.get("transcript") or [])
    transcript.append({"role": "customer", "content": user_text})
    transcript.append({"role": "agent", "content": agent_message})
    return transcript


def calling_agent_node(state: SevaSetuState) -> SevaSetuState:
    result = _calling_agent_core(state)
    result["call_intent"] = result.get("call_outcome", "invalid_key")
    return result


def _calling_agent_core(state: SevaSetuState) -> SevaSetuState:
    language = state.get("language", "en")
    input_type = state.get("input_type", "text")
    user_input = (state.get("user_input") or "").strip()
    stage = state.get("stage", "calling")
    confirmed_this_call = bool(state.get("confirmed_this_call", False))
    customer_opt_out = bool(state.get("customer_opt_out", False))

    state["key_pressed"] = user_input if input_type == "key" else None
    state["call_outcome"] = "invalid_key"
    state["call_intent"] = "invalid_key"
    state["final_status"] = "invalid_response"
    state["confirmed_this_call"] = confirmed_this_call

    # 1. Suppression check precedes every other rule.
    if customer_opt_out:
        state["call_outcome"] = "opt_out_suppressed"
        state["final_status"] = "opted_out"
        message = localized(OPT_OUT_MESSAGE, OPT_OUT_MESSAGE_HI, language)
        state["agent_message"] = message
        state["transcript"] = _append_turn(state, "[suppressed - customer opted out]", message)
        return state

    # 2. No answer (explicit simulation control or text).
    if is_no_answer(user_input, input_type):
        state["call_outcome"] = "no_answer"
        state["final_status"] = "no_answer"
        message = localized(NO_ANSWER_MESSAGE, NO_ANSWER_MESSAGE_HI, language)
        state["agent_message"] = message
        state["transcript"] = _append_turn(state, "[no answer]", message)
        LOGGER.info("Calling agent recorded no-answer visit_id=%s", state.get("visit_id"))
        return state

    # 3. Opt-out request.
    if is_opt_out(user_input):
        state["call_outcome"] = "opt_out"
        state["final_status"] = "opted_out"
        message = localized(OPT_OUT_MESSAGE, OPT_OUT_MESSAGE_HI, language)
        state["agent_message"] = message
        state["transcript"] = _append_turn(state, user_input, message)
        LOGGER.info("Calling agent recorded opt-out visit_id=%s", state.get("visit_id"))
        return state

    # 4. Correction after initial confirmation (or explicit cancellation phrase).
    if confirmed_this_call and is_correction_cancel(user_input):
        state["call_outcome"] = "correction_cancel"
        state["final_status"] = "cancelled"
        state["confirmed_this_call"] = False
        state["stage"] = "closed"
        message = localized(CORRECTION_CANCEL_EN, CORRECTION_CANCEL_HI, language)
        state["agent_message"] = message
        state["transcript"] = _append_turn(state, user_input, message)
        LOGGER.info("Calling agent corrected prior confirmation visit_id=%s", state.get("visit_id"))
        return state

    if confirmed_this_call and is_correction_reschedule(user_input):
        state["call_outcome"] = "correction_reschedule"
        state["final_status"] = "rescheduled"
        state["stage"] = "detail"
        message = localized(RESCHEDULE_PROMPT_EN, RESCHEDULE_PROMPT_HI, language)
        state["agent_message"] = message
        state["transcript"] = _append_turn(state, user_input, message)
        return state

    # 5. FAQ question during the call (pricing/policy/etc.).
    if is_faq_question(user_input) and not (stage == "detail" and input_type == "key"):
        state["is_faq"] = True
        state["call_outcome"] = "faq"
        state["final_status"] = state.get("visit_status", "scheduled")
        state["agent_message"] = ""
        state["transcript"] = _append_turn(state, user_input, "")
        return state

    # 6. Keypad inputs.
    if input_type == "key" or (stage == "calling" and user_input in {"1", "2", "3"}):
        key = user_input.strip()
        if key == "1":
            state["call_outcome"] = "confirm"
            state["final_status"] = "confirmed"
            state["confirmed_this_call"] = True
            state["stage"] = "detail"
            message = localized(CALLING_MESSAGE, CALLING_MESSAGE_HI, language) + " " + localized(
                DETAIL_PROMPT_EN, DETAIL_PROMPT_HI, language
            )
        elif key == "2":
            state["call_outcome"] = "cancel"
            state["final_status"] = "cancelled"
            state["confirmed_this_call"] = False
            state["stage"] = "closed"
            message = localized(
                "Your visit has been cancelled and the slot released. "
                "We will offer it to the next customer on the waiting list.",
                "आपकी विज़िट रद्द कर दी गई है और स्लॉट मुक्त कर दिया गया है। "
                "हम इसे प्रतीक्षा सूची के अगले ग्राहक को देंगे।",
                language,
            )
        elif key == "3":
            state["call_outcome"] = "reschedule"
            state["final_status"] = "rescheduled"
            state["confirmed_this_call"] = False
            state["stage"] = "detail"
            message = localized(RESCHEDULE_PROMPT_EN, RESCHEDULE_PROMPT_HI, language)
        else:
            state["call_outcome"] = "invalid_key"
            state["final_status"] = "invalid_response"
            message = localized(INVALID_KEY_MESSAGE, INVALID_KEY_MESSAGE_HI, language)
        state["agent_message"] = message
        state["transcript"] = _append_turn(state, user_input, message)
        return state

    # 7. Natural-language confirmation / cancellation / rescheduling in calling stage.
    if CONFIRM_RE.match(user_input) and stage == "calling":
        state["call_outcome"] = "confirm"
        state["final_status"] = "confirmed"
        state["confirmed_this_call"] = True
        state["stage"] = "detail"
        message = localized(DETAIL_PROMPT_EN, DETAIL_PROMPT_HI, language)
        state["agent_message"] = message
        state["transcript"] = _append_turn(state, user_input, message)
        return state
    if CANCEL_RE.match(user_input) or is_correction_cancel(user_input):
        state["call_outcome"] = "cancel"
        state["final_status"] = "cancelled"
        state["confirmed_this_call"] = False
        state["stage"] = "closed"
        message = localized(CORRECTION_CANCEL_EN, CORRECTION_CANCEL_HI, language)
        state["agent_message"] = message
        state["transcript"] = _append_turn(state, user_input, message)
        return state
    if RESCHEDULE_RE.match(user_input) or RESCHEDULE_TEXT_RE.search(user_input) or is_correction_reschedule(user_input):
        state["call_outcome"] = "reschedule"
        state["final_status"] = "rescheduled"
        state["stage"] = "detail"
        message = localized(RESCHEDULE_PROMPT_EN, RESCHEDULE_PROMPT_HI, language)
        state["agent_message"] = message
        state["transcript"] = _append_turn(state, user_input, message)
        return state

    # 8. Free-text detail input directly in calling stage.
    state["call_outcome"] = "detail_input"
    state["final_status"] = state.get("visit_status", "scheduled")
    state["stage"] = "detail"
    state["agent_message"] = ""
    state["transcript"] = _append_turn(state, user_input, "")
    return state


def route_after_calling(state: SevaSetuState) -> str:
    outcome = state.get("call_outcome", "invalid_key")
    if state.get("is_faq"):
        return "rag_node"
    if outcome in {"no_answer", "invalid_key", "opt_out", "opt_out_suppressed"}:
        return "decision_agent"
    if outcome in {"cancel", "correction_cancel"}:
        return "decision_agent"
    if outcome == "confirm":
        return "decision_agent"
    if outcome in {"reschedule", "correction_reschedule", "detail_input"}:
        return "detail_collection_agent"
    return "persist_and_end"
