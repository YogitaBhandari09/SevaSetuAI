"""Deterministic safety, intent and structured-extraction validation.

Safety-critical rules (urgency, opt-out, ambiguity, slot exactness) are Python
logic, not LLM-generated decisions.
"""

import re
from typing import Any

from backend.app.core.config import SLOTS
from backend.app.schemas.schemas import RepairExtraction

URGENT_RE = re.compile(
    r"burning\s*smell|smell(?:ing)?\s*burn|smoke|spark|gas\s*leak|fire\s*hazard|"
    r"electric(?:al)?\s*shock|जलने\s*की\s*गंध|धुआँ|धुआं|धूम्र|आग|चिंगारी|"
    r"गैस\s*लीक|बिजली\s*का\s*झटका",
    re.I,
)
OPT_OUT_RE = re.compile(
    r"do\s*not\s*call\s*me\s*again|don'?t\s*call\s*me|stop\s*calling|opt\s*out|"
    r"मुझे\s*दोबारा\s*कॉल\s*न\s*करें|मुझे\s*फिर\s*कॉल\s*न\s*करें|"
    r"कॉल\s*न\s*करें|फिर\s*से\s*कॉल\s*न\s*कर",
    re.I,
)
NO_ANSWER_RE = re.compile(
    r"^\s*(?:no\s*answer|not\s*answered|unanswered|no\s*response|call\s*not\s*answered|"
    r"कॉल\s*नहीं\s*उठी|उत्तर\s*नहीं\s*मिला|फ़ोन\s*नहीं\s*उठा)\s*[.!।]*\s*$",
    re.I,
)
CORRECTION_CANCEL_RE = re.compile(
    r"actually[,\s]+i\s*(?:will\s*not|won'?t|will\s*be\s*unable)\s*be\s*home|"
    r"actually[,\s]+i\s*can'?t|i\s*(?:will\s*not|won'?t)\s*be\s*home|"
    r"i\s*changed\s*my\s*mind|change\s*my\s*mind|can'?t\s*make\s*it|"
    r"cancel\s*(?:my|the)?\s*(?:visit|appointment)|"
    r"मैं\s*घर\s*पर\s*नहीं\s*रहूँगा|मैं\s*घर\s*पर\s*नहीं\s*रहूँगी|"
    r"मुझे\s*अब\s*समय\s*नहीं|विज़िट\s*रद्द|रद्द\s*कर",
    re.I,
)
CORRECTION_RESCHEDULE_RE = re.compile(
    r"actually[,\s]+(?:i\s*want\s*to\s*)?(?:reschedule|change\s*the\s*time)|"
    r"समय\s*बदलना\s*है|समय\s*बदल\s*दें",
    re.I,
)
CONFIRM_RE = re.compile(
    r"^\s*(?:1|yes|yeah|yep|confirm|confirmed| ok|okay|sure|haan|हाँ|हां|जी|पुष्टि)\s*[.!।]*\s*$",
    re.I,
)
CANCEL_RE = re.compile(
    r"^\s*(?:2|cancel|cancelled|रद्द|रद्द\s*करें)\s*[.!।]*\s*$",
    re.I,
)
RESCHEDULE_RE = re.compile(
    r"^\s*(?:3|reschedule|change|बदलें|समय\s*बदलें)\s*[.!।]*\s*$",
    re.I,
)
# Unanchored detector for free-text reschedule requests that also contain details
# (e.g. "Reschedule to 14:00-16:00, washing machine leaking...").
RESCHEDULE_TEXT_RE = re.compile(
    r"\breschedule\b|\bchange\s+(?:the\s+)?(?:time|slot|appointment)\b|समय\s*बदल",
    re.I,
)
VAGUE_TIME_RE = re.compile(
    r"after\s*lunch|sometime|maybe|perhaps|later\s*(?:today|tomorrow)|"
    r"in\s*the\s*(?:morning|afternoon|evening)|some\s*time|"
    r"दोपहर\s*के\s*बाद|कभी\s*भी|कभी|शायद|सुबह\s*कभी|शाम\s*को|किसी\s*समय|बाद\s*में\s*देखें",
    re.I,
)
FAQ_RE = re.compile(
    r"\b(?:how\s*much|cost|price|charge|charges|faq|policy|policies|warranty|"
    r"what\s*services|supported|do\s*you\s*(?:repair|service)|कितना|कीमत|खर्च|शुल्क|"
    r"नीति|सेवाएँ|सेवाएं|क्या\s*आप)\b",
    re.I,
)
HUMAN_REQUEST_RE = re.compile(
    r"\b(?:human|person|supervisor|manager|coordinator|मानव|सुपरवाइजर|पर्यवेक्षक|समन्वयक)\b",
    re.I,
)


def is_urgent_text(text: str) -> bool:
    return bool(URGENT_RE.search(text or ""))


def is_opt_out(text: str) -> bool:
    return bool(OPT_OUT_RE.search(text or ""))


def is_no_answer(text: str, input_type: str = "text") -> bool:
    return input_type == "no_answer" or bool(NO_ANSWER_RE.match(text or ""))


def is_correction_cancel(text: str) -> bool:
    return bool(CORRECTION_CANCEL_RE.search(text or ""))


def is_correction_reschedule(text: str) -> bool:
    return bool(CORRECTION_RESCHEDULE_RE.search(text or ""))


def is_faq_question(text: str) -> bool:
    return bool(FAQ_RE.search(text or "")) and not is_opt_out(text)


def is_vague_time(text: str) -> bool:
    return bool(VAGUE_TIME_RE.search(text or ""))


def validate_extraction(
    extraction: RepairExtraction, raw_text: str
) -> dict[str, Any]:
    """Deterministically validate structured output and return routing metadata."""
    urgent = bool(extraction.is_urgent) or is_urgent_text(raw_text)
    human_requested = bool(extraction.requires_human) or bool(HUMAN_REQUEST_RE.search(raw_text))
    missing: list[str] = []

    if not extraction.appliance or extraction.appliance == "unknown":
        missing.append("appliance")
    if not extraction.problem or extraction.problem == "unknown":
        missing.append("problem")
    if not extraction.address and not extraction.landmark:
        missing.append("location")
    slot = extraction.preferred_time_slot
    if slot is None:
        if is_vague_time(raw_text):
            status = "ambiguous_time"
            return {
                "validation_status": "urgent" if urgent else status,
                "missing_fields": missing + ["preferred_time_slot"],
                "is_urgent": urgent,
                "requires_human": True,
                "escalation_reason": "urgent_safety" if urgent else "ambiguous_preferred_time",
            }
        missing.append("preferred_time_slot")
    elif slot not in SLOTS:
        return {
            "validation_status": "urgent" if urgent else "ambiguous_time",
            "missing_fields": missing + ["preferred_time_slot"],
            "is_urgent": urgent,
            "requires_human": True,
            "escalation_reason": "urgent_safety" if urgent else "unsupported_time_window",
        }

    if urgent:
        return {
            "validation_status": "urgent",
            "missing_fields": missing,
            "is_urgent": True,
            "requires_human": True,
            "escalation_reason": "urgent_safety",
        }
    if human_requested:
        return {
            "validation_status": "human_required",
            "missing_fields": missing,
            "is_urgent": False,
            "requires_human": True,
            "escalation_reason": "customer_requested_human",
        }
    if missing:
        return {
            "validation_status": "missing_fields",
            "missing_fields": missing,
            "is_urgent": False,
            "requires_human": False,
            "escalation_reason": "",
        }
    return {
        "validation_status": "valid",
        "missing_fields": [],
        "is_urgent": False,
        "requires_human": False,
        "escalation_reason": "",
    }
