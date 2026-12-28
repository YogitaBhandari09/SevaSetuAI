"""FastAPI routes for SevaSetu AI simulation, dashboard, RAG and escalations."""

import logging
import threading
import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from backend.app.agent.graph import build_dependencies, invoke_workflow
from backend.app.agent.prompts import (
    CALLING_MESSAGE,
    CALLING_MESSAGE_HI,
    UNSUPPORTED_KB_EN,
    UNSUPPORTED_KB_HI,
    localized,
)
from backend.app.core.config import (
    GEMINI_AUDIO_MODEL,
    GEMINI_MODEL,
    MAX_AUDIO_BYTES,
    RAG_TOP_K,
    service_status,
)
from backend.app.database.db import get_db
from backend.app.models.models import Customer, Visit
from backend.app.repositories.mongo_repository import (
    MongoRepository,
    get_mongo_dependency,
)
from backend.app.schemas.schemas import (
    EscalationResolveRequest,
    RagAskRequest,
    SimulationStartRequest,
    SimulationTurnRequest,
)
from backend.app.services import scheduling_service as scheduling
from backend.app.services.audio_validation import (
    AudioValidationError,
    is_supported_audio_mime,
    parse_audio_mime,
    validate_audio,
)
from backend.app.services.gemini_service import GeminiService, TranscriptionError
from backend.app.services.runtime_status import gemini_runtime_snapshot

LOGGER = logging.getLogger("sevasetu.api")

router = APIRouter(prefix="/api", tags=["sevasetu"])

_SESSIONS: dict[str, dict[str, Any]] = {}
_SESSION_LOCK = threading.RLock()
_REQUIRED_TABLES = {
    "customers",
    "technicians",
    "visits",
    "technician_slots",
    "waiting_list",
    "call_responses",
    "final_schedule",
}
_UPLOAD_CHUNK_BYTES = 1024 * 1024


def _error_detail(message: str, *, stage: str, code: str) -> dict[str, str]:
    return {"message": message, "stage": stage, "code": code}


def _tables_ready(db: Session) -> bool:
    try:
        existing = set(inspect(db.get_bind()).get_table_names())
    except Exception:
        return False
    return _REQUIRED_TABLES.issubset(existing)


def _gemini_status() -> dict[str, Any]:
    status = service_status()
    return {
        "configured": status.gemini_configured,
        "model": GEMINI_MODEL,
        "audio_model": GEMINI_AUDIO_MODEL,
        "last_request": gemini_runtime_snapshot(),
    }


def _session_language(session_id: str) -> str:
    with _SESSION_LOCK:
        session = _SESSIONS.get(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Simulation session not found.")
        return str(session.get("language") or "en")


async def _read_audio_upload_bounded(audio: UploadFile, max_bytes: int) -> bytes:
    """Read an upload in bounded chunks and reject oversized payloads early."""
    chunks: list[bytes] = []
    total = 0
    try:
        while True:
            chunk = await audio.read(_UPLOAD_CHUNK_BYTES)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                limit_mb = f"{max_bytes / (1024 * 1024):g}"
                raise HTTPException(
                    status_code=413,
                    detail=_error_detail(
                        f"The recording exceeds the {limit_mb} MB size limit.",
                        stage="upload",
                        code="audio_too_large",
                    ),
                )
            chunks.append(chunk)
    finally:
        try:
            await audio.close()
        except Exception:
            pass
    return b"".join(chunks)


async def _transcribe_audio_upload(audio: UploadFile) -> tuple[str, str, int]:
    """Validate and transcribe one upload, mapping each failure to its stage."""
    declared = parse_audio_mime(audio.content_type)
    if not declared or not is_supported_audio_mime(declared):
        try:
            await audio.close()
        except Exception:
            pass
        raise HTTPException(
            status_code=415,
            detail=_error_detail(
                "Unsupported audio format. Record again in a supported browser format "
                "or continue by text.",
                stage="upload",
                code="unsupported_audio_format",
            ),
        )

    audio_bytes = await _read_audio_upload_bounded(audio, MAX_AUDIO_BYTES)
    try:
        validate_audio(audio_bytes, declared, max_bytes=MAX_AUDIO_BYTES)
    except AudioValidationError as error:
        raise HTTPException(
            status_code=error.http_status,
            detail=_error_detail(str(error), stage=error.stage, code=error.code),
        ) from error

    service = GeminiService()
    if not service.configured():
        raise HTTPException(
            status_code=503,
            detail=_error_detail(
                "Speech transcription requires GEMINI_API_KEY. "
                "Continue with text simulation instead.",
                stage="transcription",
                code="gemini_not_configured",
            ),
        )

    try:
        transcript = service.transcribe(
            audio_bytes,
            declared,
            context="SevaSetu AI appliance repair call.",
        )
    except AudioValidationError as error:
        raise HTTPException(
            status_code=error.http_status,
            detail=_error_detail(str(error), stage=error.stage, code=error.code),
        ) from error
    except TranscriptionError as error:
        raise HTTPException(
            status_code=error.http_status,
            detail=_error_detail(str(error), stage=error.stage, code=error.code),
        ) from error
    except Exception as error:  # never leak provider payloads or raw audio
        LOGGER.warning(
            "Unexpected speech transcription failure error_type=%s",
            type(error).__name__,
        )
        raise HTTPException(
            status_code=502,
            detail=_error_detail(
                "Speech transcription failed. Please retry or continue by text.",
                stage="transcription",
                code="transcription_failed",
            ),
        ) from error
    return transcript, declared, len(audio_bytes)


def clear_sessions() -> None:
    with _SESSION_LOCK:
        _SESSIONS.clear()


def _select_visit(db: Session, payload: SimulationStartRequest) -> Visit:
    visit = None
    if payload.visit_id is not None:
        visit = db.get(Visit, payload.visit_id)
    elif payload.customer_id is not None:
        visit = db.scalar(
            select(Visit)
            .where(Visit.customer_id == payload.customer_id)
            .order_by(Visit.id)
        )
    else:
        visit = db.scalar(
            select(Visit)
            .join(Customer)
            .where(
                Customer.opt_out.is_(False),
                Visit.status.in_(("scheduled", "rescheduled", "no_answer", "invalid_response")),
            )
            .order_by(Visit.reference)
        )
        if visit is None:
            visit = db.scalar(select(Visit).order_by(Visit.reference))
    if visit is None:
        raise HTTPException(status_code=404, detail="No matching visit found for simulation.")
    return visit


@router.get("/health")
def health(db: Session = Depends(get_db), mongo: MongoRepository = Depends(get_mongo_dependency)):
    status = service_status()
    return {
        "status": "ok",
        "service": "SevaSetu AI",
        "database": {
            "postgresql_configured": status.postgres_configured,
            "sql_fallback_active": status.sql_fallback_active,
            "tables_ready": _tables_ready(db),
        },
        "mongodb": {
            "configured": status.mongodb_configured,
            "reachable": mongo.ping() if status.mongodb_configured else False,
        },
        "gemini": _gemini_status(),
        "langsmith": {"tracing": status.langsmith_tracing, "project": "SevaSetuAI"},
        "rag": {
            "semantic": status.rag_semantic,
            "mode": "semantic" if status.rag_semantic else "keyword_fallback",
        },
        "audio": {
            "max_upload_bytes": MAX_AUDIO_BYTES,
            "supported_formats": "wav, webm, ogg, mp4/m4a, mp3/mpeg, aac",
        },
    }


@router.get("/dashboard")
def dashboard(
    db: Session = Depends(get_db),
    mongo: MongoRepository = Depends(get_mongo_dependency),
):
    data = scheduling.dashboard_data(db)
    status = service_status()
    mongo_reachable = (
        mongo.ping() if status.mongodb_configured else False
    )
    gemini = _gemini_status()
    data["services"] = {
        "postgresql_configured": status.postgres_configured,
        "sql_fallback_active": status.sql_fallback_active,
        "mongodb_configured": status.mongodb_configured,
        "mongodb_reachable": mongo_reachable,
        "mongodb_escalations": (
            mongo.get_escalations() if mongo_reachable else []
        ),
        "gemini_configured": status.gemini_configured,
        "gemini_model": gemini["model"],
        "gemini_audio_model": gemini["audio_model"],
        "gemini_last_request": gemini["last_request"],
        "llm_mode": "gemini" if status.gemini_configured else "offline_rule_based",
        "langsmith_tracing": status.langsmith_tracing,
        "rag_semantic": status.rag_semantic,
    }
    return data


@router.get("/schedule/tomorrow")
def tomorrow_schedule(db: Session = Depends(get_db)):
    return scheduling.schedule_grouped_by_technician(db)


@router.get("/visits")
def list_visits(db: Session = Depends(get_db)):
    return {"visits": scheduling.dashboard_data(db)["visits"]}


@router.get("/waiting-list")
def waiting_list(db: Session = Depends(get_db)):
    return {"waiting_list": scheduling.dashboard_data(db)["waiting_list"]}


@router.post("/simulation/start")
def start_simulation(
    payload: SimulationStartRequest,
    db: Session = Depends(get_db),
    mongo: MongoRepository = Depends(get_mongo_dependency),
):
    visit = _select_visit(db, payload)
    customer = db.get(Customer, visit.customer_id)
    call_id = f"CALL-{uuid.uuid4().hex[:10]}"
    language = payload.language or customer.preferred_language or "en"
    greeting = localized(CALLING_MESSAGE, CALLING_MESSAGE_HI, language)
    with _SESSION_LOCK:
        _SESSIONS[call_id] = {
            "session_id": call_id,
            "call_id": call_id,
            "visit_id": visit.id,
            "customer_id": customer.id,
            "language": language,
            "stage": "calling",
            "transcript": [{"role": "agent", "content": greeting}],
            "confirmed_this_call": False,
            "raw_text_accumulated": "",
            "extracted": None,
            "last_outcome": "started",
        }
    deps = build_dependencies(db, mongo=mongo)
    return {
        "session_id": call_id,
        "call_id": call_id,
        "visit_id": visit.id,
        "visit_reference": visit.reference,
        "customer_id": customer.id,
        "customer_name": customer.name,
        "language": language,
        "visit_status": visit.status,
        "greeting": greeting,
        "llm_mode": deps["llm"].mode,
        "mongo_configured": mongo.configured(),
    }


@router.post("/simulation/turn")
def simulation_turn(
    payload: SimulationTurnRequest,
    db: Session = Depends(get_db),
    mongo: MongoRepository = Depends(get_mongo_dependency),
):
    with _SESSION_LOCK:
        session = _SESSIONS.get(payload.session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Simulation session not found.")
        session = dict(session)
        session["transcript"] = list(session["transcript"])
        session["extracted"] = dict(session["extracted"]) if session["extracted"] else None

    language = payload.language or session["language"]
    state = {
        "session_id": session["session_id"],
        "call_id": session["call_id"],
        "visit_id": session["visit_id"],
        "customer_id": session["customer_id"],
        "language": language,
        "input_type": payload.input_type,
        "user_input": payload.value.strip(),
        "stage": session["stage"],
        "transcript": session["transcript"],
        "confirmed_this_call": session["confirmed_this_call"],
        "raw_text_accumulated": session["raw_text_accumulated"],
        "extracted": session["extracted"],
        "visit_status": (db.get(Visit, session["visit_id"]) or Visit(status="")).status,
        "dependencies": build_dependencies(db, mongo=mongo),
    }
    result = invoke_workflow(state)

    with _SESSION_LOCK:
        current = _SESSIONS.get(payload.session_id)
        if current is not None:
            current["language"] = language
            current["stage"] = result.get("stage", current["stage"])
            current["transcript"] = result.get("transcript", current["transcript"])
            current["confirmed_this_call"] = bool(result.get("confirmed_this_call", False))
            current["raw_text_accumulated"] = result.get(
                "raw_text_accumulated", current["raw_text_accumulated"]
            )
            current["extracted"] = result.get("extracted")
            current["last_outcome"] = result.get("call_outcome", "unknown")

    visit = db.get(Visit, session["visit_id"])
    call_intent = result.get("call_intent") or result.get("call_outcome", "unknown")
    agent = (
        "detail_collection_agent" if call_intent in {"reschedule", "detail_input", "faq"}
        else "decision_and_scheduling_agent" if result.get("decision") or call_intent in {"confirm", "cancel", "correction_cancel"}
        else "calling_agent"
    )
    if result.get("is_faq"):
        agent = "rag_retrieval"
    return {
        "session_id": payload.session_id,
        "call_id": session["call_id"],
        "visit_id": session["visit_id"],
        "agent": agent,
        "outcome": result.get("call_outcome", "unknown"),
        "call_intent": call_intent,
        "message": result.get("agent_message", ""),
        "language": language,
        "extracted": result.get("extracted"),
        "validation_status": result.get("validation_status"),
        "missing_fields": result.get("missing_fields", []),
        "is_urgent": bool(result.get("is_urgent")),
        "requires_human": bool(result.get("requires_human")),
        "escalation_reason": result.get("escalation_reason", ""),
        "rag_supported": result.get("rag_supported"),
        "rag_sources": result.get("rag_sources", []),
        "decision": result.get("decision"),
        "decision_reason": result.get("decision_reason", ""),
        "final_status": result.get("final_status"),
        "mongo_persisted": bool(result.get("mongo_persisted")),
        "error": result.get("error"),
        "transcript": result.get("transcript", []),
        "visit": scheduling._visit_dict(db, visit) if visit else None,
    }


@router.post("/simulation/transcribe")
async def simulation_transcribe(
    session_id: str = Form(...),
    language: str = Form("en"),
    audio: UploadFile = File(...),
):
    """Transcribe one voice recording and return the recognized text only.

    The frontend calls this before `/api/simulation/turn` so the customer can
    see the recognized Hindi/English transcript while the agent processes the
    same text through the existing LangGraph workflow.
    """
    session_language = _session_language(session_id)
    language_used = language if language in {"en", "hi"} else session_language
    transcript, declared_mime, size_bytes = await _transcribe_audio_upload(audio)
    return {
        "session_id": session_id,
        "language": language_used,
        "transcribed_text": transcript,
        "input_mime_type": declared_mime,
        "size_bytes": size_bytes,
    }


@router.post("/simulation/audio")
async def simulation_audio_turn(
    session_id: str = Form(...),
    language: str = Form("en"),
    audio: UploadFile = File(...),
    db: Session = Depends(get_db),
    mongo: MongoRepository = Depends(get_mongo_dependency),
):
    """Optional speech input: transcribe with Gemini, then run the same text turn."""
    session_language = _session_language(session_id)
    language_used = language if language in {"en", "hi"} else session_language
    transcript, declared_mime, size_bytes = await _transcribe_audio_upload(audio)

    payload = SimulationTurnRequest(
        session_id=session_id,
        input_type="text",
        value=transcript,
        language=language_used,
    )
    response = simulation_turn(payload, db, mongo)
    response["transcribed_text"] = transcript
    response["transcription_language"] = language_used
    response["audio_mime_type"] = declared_mime
    response["audio_size_bytes"] = size_bytes
    return response


@router.post("/rag/ask")
def rag_ask(
    payload: RagAskRequest,
    db: Session = Depends(get_db),
):
    deps = build_dependencies(db)
    chunks = deps["knowledge"].retrieve(payload.question, limit=RAG_TOP_K)
    if not chunks:
        return {
            "supported": False,
            "answer": localized(UNSUPPORTED_KB_EN, UNSUPPORTED_KB_HI, payload.language),
            "sources": [],
            "requires_human": True,
        }
    answer = deps["llm"].answer_faq(payload.question, chunks, payload.language)
    return {
        "supported": True,
        "answer": answer,
        "sources": sorted({item.get("source", "knowledge") for item in chunks}),
        "requires_human": False,
    }


@router.get("/escalations")
def list_escalations(mongo: MongoRepository = Depends(get_mongo_dependency)):
    return {"escalations": mongo.get_escalations()}


@router.post("/escalations/{visit_id}/resolve")
def resolve_escalation(
    visit_id: int,
    payload: EscalationResolveRequest,
    db: Session = Depends(get_db),
    mongo: MongoRepository = Depends(get_mongo_dependency),
):
    visit = db.get(Visit, visit_id)
    if visit is None:
        raise HTTPException(status_code=404, detail="Visit not found.")
    updated = mongo.resolve_escalation(visit_id, payload.resolution_note)
    visit.requires_human = False
    visit.decision_reason = (payload.resolution_note or "Human coordinator reviewed and closed the escalation.")[:300]
    db.commit()
    return {"visit_id": visit_id, "mongo_escalations_resolved": updated, "status": "resolved"}


@router.post("/admin/reset")
def reset_demo(
    db: Session = Depends(get_db),
):
    """Reset mock data to the initial 10 visits / 3 technicians / 4 waiting-list state."""
    clear_sessions()
    return scheduling.seed_demo_data(db, force=True)
