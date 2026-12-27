"""Validated Pydantic structures for SevaSetu AI agents and API."""

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from backend.app.core.config import SLOTS

APPLIANCES = {
    "washing_machine", "refrigerator", "air_conditioner", "microwave",
    "dishwasher", "television", "other", "unknown",
}
PROBLEM_ALIASES = {
    "water_leakage": {"water_leakage", "leaking", "leak", "पानी लीक", "पानी लीक कर रही", "water leaking"},
    "not_cooling": {"not_cooling", "no_cooling", "cooling_issue", "ठंडा नहीं", "कूलिंग नहीं"},
    "not_heating": {"not_heating", "heating_issue", "गर्म नहीं", "हीट नहीं"},
    "drum_not_spinning": {"drum_not_spinning", "not_spinning", "spin_issue", "ड्रम नहीं घूम रहा"},
    "not_starting": {"not_starting", "won't_start", "not_working", "चालू नहीं", "शुरू नहीं"},
    "noisy_operation": {"noisy_operation", "noise", "shaking", "अवाज़", "शोर"},
    "water_dripping": {"water_dripping", "dripping", "पानी टपक"},
    "display_error": {"display_error", "error_code", "display_issue", "एरर"},
    "door_not_closing": {"door_not_closing", "door_issue", "दरवाजा बंद"},
    "burning_smell": {"burning_smell", "smoke", "smelling_burning", "जलने की गंध", "धुआँ", "धुआं"},
}
SLOT_PATTERN = re.compile(r"^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$")


def normalize_appliance(value: str | None) -> str:
    raw = (value or "").strip().lower().replace(" ", "_").replace("-", "_")
    aliases = {
        "washing machine": "washing_machine", "washer": "washing_machine",
        "fridge": "refrigerator", "refridgerator": "refrigerator",
        "ac": "air_conditioner", "air conditioner": "air_conditioner",
        "microwave oven": "microwave", "tv": "television",
    }
    raw = aliases.get(raw, raw)
    return raw if raw in APPLIANCES else "unknown"


def normalize_problem(value: str | None) -> str:
    raw = (value or "").strip().lower().replace(" ", "_").replace("-", "_")
    for canonical, synonyms in PROBLEM_ALIASES.items():
        if raw == canonical or raw in synonyms:
            return canonical
    return raw or "unknown"


def normalize_slot(value: str | None) -> str | None:
    if not value:
        return None
    candidate = value.strip()
    if candidate in SLOTS:
        return candidate
    return candidate if SLOT_PATTERN.match(candidate) else None


class RepairExtraction(BaseModel):
    """Structured output schema for the Detail Collection Agent.

    Field names and semantics match `data/training_examples.jsonl`.
    Missing information is represented as None / "unknown" and must never be
    invented by the model.
    """

    appliance: str = Field(default="unknown")
    problem: str = Field(default="unknown")
    address: str | None = None
    landmark: str | None = None
    preferred_time_slot: str | None = None
    language: Literal["en", "hi"] = "en"
    is_urgent: bool = False
    requires_human: bool = False

    @field_validator("appliance", mode="before")
    @classmethod
    def _validate_appliance(cls, value: Any) -> str:
        return normalize_appliance(value if isinstance(value, str) else "")

    @field_validator("problem", mode="before")
    @classmethod
    def _validate_problem(cls, value: Any) -> str:
        return normalize_problem(value if isinstance(value, str) else "")

    @field_validator("preferred_time_slot", mode="before")
    @classmethod
    def _validate_slot(cls, value: Any) -> str | None:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        if not isinstance(value, str):
            raise ValueError("preferred_time_slot must be a string.")
        normalized = normalize_slot(value)
        if normalized is None:
            # Vague preferences are intentionally preserved as None so the
            # deterministic validator detects ambiguity instead of inventing a slot.
            return None
        return normalized

    @field_validator("address", "landmark", mode="before")
    @classmethod
    def _clean_optional_text(cls, value: Any) -> str | None:
        if value is None or not str(value).strip():
            return None
        text = str(value).strip()
        if text.lower() in {"none", "null", "unknown", "नहीं", "पता नहीं"}:
            return None
        return text[:300]


class SimulationStartRequest(BaseModel):
    visit_id: int | None = None
    customer_id: int | None = None
    language: Literal["en", "hi"] | None = None


class SimulationTurnRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    input_type: Literal["key", "text", "no_answer"] = "text"
    value: str = Field(default="", max_length=4000)
    language: Literal["en", "hi"] | None = None


class RagAskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    language: Literal["en", "hi"] = "en"


class EscalationResolveRequest(BaseModel):
    resolution_note: str = Field(default="", max_length=500)
