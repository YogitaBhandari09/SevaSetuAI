"""Conservative deterministic fallback extractor when GEMINI_API_KEY is absent.

Used only to keep the local demo usable without credentials. It never guesses
missing fields; anything uncertain is left as None / "unknown". Production
extraction always goes through LangChain + Google Gemini structured output.
"""

import re
from datetime import datetime

from backend.app.schemas.schemas import RepairExtraction, normalize_slot

APPLIANCE_PATTERNS = [
    ("washing_machine", r"washing\s*machine|वॉशिंग\s*मशीन|वाशिंग\s*मशीन|वॉशर"),
    ("refrigerator", r"refrigerator|fridge|रेफ्रिजरेटर|फ्रिज"),
    ("air_conditioner", r"air\s*conditioner|\bac\b|एयर\s*कंडीशनर|ए\s*सी"),
    ("microwave", r"microwave|माइक्रोवेव"),
    ("dishwasher", r"dishwasher|डिशवॉशर"),
    ("television", r"television|\btv\b|टीवी"),
]

PROBLEM_PATTERNS = [
    ("burning_smell", r"burning\s*smell|smoke|smell(?:ing)?\s*of\s*burn|जलने\s*की\s*गंध|धुआँ|धुआं|धूम्र"),
    ("water_leakage", r"water\s*leak|leak(?:ing|age)|पानी\s*(?:लीक|लक|गिर|टपक|leak)?|लीक"),
    ("not_cooling", r"not\s*cool|cooling\s*(?:issue|problem)|ठंडा\s*नहीं|कूलिंग\s*नहीं"),
    ("not_heating", r"not\s*heat|heating\s*(?:issue|problem)|गर्म\s*नहीं|हीट\s*नहीं"),
    ("drum_not_spinning", r"not\s*spin|drum\s*not|ड्रम\s*नहीं|घूम\s*नहीं"),
    ("not_starting", r"not\s*start|won'?t\s*start|चालू\s*नहीं|शुरू\s*नहीं|बंद\s*पड़ा"),
    ("noisy_operation", r"noisy|noise|shaking|शोर|आवाज़|आवाज"),
    ("water_dripping", r"dripping|टपक"),
    ("display_error", r"display\s*error|error\s*code|एरर|डिस्प्ले\s*खराब"),
    ("door_not_closing", r"door\s*not|दरवाजा\s*बंद|दरवाज़ा\s*बंद"),
]

URGENT_PATTERN = re.compile(
    r"burning\s*smell|smoke|spark|gas\s*leak|fire|shock|जलने\s*की\s*गंध|धुआँ|धुआं|आग|बिजली\s*का\s*झटका",
    re.I,
)
VAGUE_TIME_PATTERN = re.compile(
    r"after\s*lunch|maybe|sometime|later|morning|evening|afternoon|कभी|शायद|दोपहर\s*के\s*बाद|शाम\s*को|सुबह\s*को|बाद\s*में",
    re.I,
)
LANDMARK_PATTERN = re.compile(
    r"(?:near|opposite|behind|beside|next\s*to|पास|के\s*पास|सामने|पीछे)\s+"
    r"([A-Za-z0-9\u0900-\u097F\s.'-]{2,60}?)(?=[.,;।]|\s+(?:है|हैं|और|and\b|मैं|i\b)|$)",
    re.I,
)
ADDRESS_PATTERN = re.compile(
    r"\b(\d{1,4}\s+[A-Za-z][A-Za-z\s.'-]{3,60}(?:lane|street|road|apartments|colony|nagar|villa|layout|enclave|sector\s*\d+))\b",
    re.I,
)


def _detect_language(text: str) -> str:
    return "hi" if re.search(r"[\u0900-\u097F]", text) else "en"


def _detect_slot(text: str) -> str | None:
    exact = re.search(r"\b([01]?\d|2[0-3]):[0-5]\d\s*[-–to]+\s*([01]?\d|2[0-3]):[0-5]\d\b", text, re.I)
    if exact:
        candidate = f"{int(exact.group(1)):02d}:00-{int(exact.group(2)):02d}:00"
        return normalize_slot(candidate)
    # Hindi: "दोपहर 2 से 4 बजे", "2 से 4 बजे", "सुबह 9 से 11"
    hindi_range = re.search(r"(\d{1,2})\s*से\s*(\d{1,2})\s*बजे", text)
    if hindi_range:
        start, end = int(hindi_range.group(1)), int(hindi_range.group(2))
        if "दोपहर" in text and start < 5:
            start += 12
        if "शाम" in text and start < 7:
            start += 12
        if "दोपहर" in text or "शाम" in text:
            if end < start % 12 or end <= 6:
                end += 12
        candidate = f"{start:02d}:00-{end:02d}:00"
        if candidate in {"09:00-11:00", "11:00-13:00", "14:00-16:00", "16:00-18:00"}:
            return candidate
        return None
    english_range = re.search(r"\b(?:from\s*)?(\d{1,2})\s*(?:to|-|–)\s*(\d{1,2})\b", text, re.I)
    if english_range:
        start, end = int(english_range.group(1)), int(english_range.group(2))
        if "pm" in text.lower() and start < 7:
            start += 12
            end += 12 if end < 7 else 0
        candidate = f"{start:02d}:00-{end:02d}:00"
        if candidate in {"09:00-11:00", "11:00-13:00", "14:00-16:00", "16:00-18:00"}:
            return candidate
    return None


def extract_offline(text: str, language: str | None = None) -> RepairExtraction:
    text = (text or "").strip()
    detected_lang = language or _detect_language(text)
    appliance = "unknown"
    for code, pattern in APPLIANCE_PATTERNS:
        if re.search(pattern, text, re.I):
            appliance = code
            break
    problem = "unknown"
    for code, pattern in PROBLEM_PATTERNS:
        if re.search(pattern, text, re.I):
            problem = code
            break
    urgent = bool(URGENT_PATTERN.search(text))
    landmark_match = LANDMARK_PATTERN.search(text)
    landmark = landmark_match.group(1).strip().rstrip(".,।") if landmark_match else None
    address_match = ADDRESS_PATTERN.search(text)
    address = address_match.group(1).strip().rstrip(".,।") if address_match else None
    slot = _detect_slot(text)
    vague = bool(VAGUE_TIME_PATTERN.search(text))
    human_requested = bool(re.search(r"\bhuman|person|manager|मानव|सुपरवाइजर|पर्यवेक्षक\b", text, re.I))
    return RepairExtraction(
        appliance=appliance,
        problem=problem,
        address=address,
        landmark=landmark,
        preferred_time_slot=slot,
        language=detected_lang,
        is_urgent=urgent,
        requires_human=urgent or human_requested or (vague and slot is None),
    )
