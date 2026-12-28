"""Focused audio validation and simulation voice endpoint tests (no live Gemini)."""

import pytest

import backend.app.api.sevasetu as api_module
from backend.app.services.audio_validation import (
    AudioTooLarge,
    AudioTooShort,
    InvalidAudioContent,
    UnsupportedAudioFormat,
    normalize_audio_mime,
    validate_audio,
)
from backend.app.services.gemini_service import TranscriptionError
from backend.app.services.runtime_status import (
    gemini_runtime_snapshot,
    record_gemini_failure,
    record_gemini_success,
    reset_gemini_runtime_status,
)

WEBM = b"\x1aE\xdf\xa3" + b"\x00" * 240
MP4 = b"\x00\x00\x00\x18ftypM4A " + b"\x00" * 240
OGG = b"OggS" + b"\x00" * 240
WAV = b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 240


class _FakeGemini:
    def __init__(self, transcript="Confirm my visit.", configured=True, error=None):
        self.transcript = transcript
        self._configured = configured
        self.error = error
        self.calls = []

    def configured(self):
        return self._configured

    def transcribe(self, audio, mime_type, context=""):
        self.calls.append((audio, mime_type, context))
        if self.error is not None:
            raise self.error
        return self.transcript


def _start_session(client, language="hi", visit_id=1):
    response = client.post(
        "/api/simulation/start", json={"visit_id": visit_id, "language": language}
    )
    assert response.status_code == 200
    return response.json()


def _upload(client, session_id, content=WEBM, mime="audio/webm;codecs=opus", language="en"):
    return client.post(
        "/api/simulation/audio",
        data={"session_id": session_id, "language": language},
        files={"audio": ("recording.webm", content, mime)},
    )


def test_validate_audio_normalizes_browser_aliases():
    assert normalize_audio_mime("audio/mp4;codecs=mp4a.40.2") == "audio/m4a"
    assert normalize_audio_mime("audio/x-m4a") == "audio/m4a"
    assert normalize_audio_mime("audio/x-wav") == "audio/wav"
    assert validate_audio(MP4, "audio/mp4;codecs=mp4a.40.2") == ".m4a"
    assert validate_audio(WAV, "audio/x-wav") == ".wav"
    assert validate_audio(OGG, "audio/ogg;codecs=opus") == ".ogg"
    assert validate_audio(WEBM, "audio/webm") == ".webm"


def test_validate_audio_raises_stage_specific_errors():
    with pytest.raises(UnsupportedAudioFormat) as wrong_type:
        validate_audio(WEBM, "text/plain")
    assert wrong_type.value.http_status == 415
    assert wrong_type.value.code == "unsupported_audio_format"

    with pytest.raises(AudioTooShort) as short:
        validate_audio(b"\x1aE\xdf\xa3", "audio/webm")
    assert short.value.http_status == 400
    assert short.value.code == "audio_too_short"

    with pytest.raises(AudioTooLarge) as large:
        validate_audio(WEBM, "audio/webm", max_bytes=100)
    assert large.value.http_status == 413
    assert large.value.code == "audio_too_large"

    with pytest.raises(InvalidAudioContent) as mismatch:
        validate_audio(b"not audio" + b"\x00" * 240, "audio/webm")
    assert mismatch.value.http_status == 400
    assert mismatch.value.code == "invalid_audio_content"


def test_transcribe_and_audio_turn_use_existing_langgraph_workflow(client, monkeypatch):
    started = _start_session(client, language="hi")
    service = _FakeGemini(
        transcript="मेरी washing machine पानी leak कर रही है। SBI bank के पास, दोपहर 2 से 4 बजे।"
    )
    monkeypatch.setattr(api_module, "GeminiService", lambda: service)

    transcription = client.post(
        "/api/simulation/transcribe",
        data={"session_id": started["session_id"], "language": "hi"},
        files={"audio": ("recording.webm", WEBM, "audio/webm;codecs=opus")},
    )
    assert transcription.status_code == 200
    body = transcription.json()
    assert body["transcribed_text"] == service.transcript
    assert body["language"] == "hi"
    assert body["input_mime_type"] == "audio/webm"
    assert body["size_bytes"] == len(WEBM)
    assert len(service.calls) == 1
    assert service.calls[0][0] == WEBM
    assert service.calls[0][1] == "audio/webm"

    # The recognized text is sent to the existing text turn endpoint/LangGraph.
    confirm = client.post(
        "/api/simulation/turn",
        json={
            "session_id": started["session_id"],
            "input_type": "key",
            "value": "1",
            "language": "hi",
        },
    )
    assert confirm.status_code == 200
    turn = client.post(
        "/api/simulation/turn",
        json={
            "session_id": started["session_id"],
            "input_type": "text",
            "value": body["transcribed_text"],
            "language": "hi",
        },
    )
    assert turn.status_code == 200
    turn_body = turn.json()
    assert turn_body["extracted"]["appliance"] == "washing_machine"
    assert turn_body["extracted"]["problem"] == "water_leakage"
    assert turn_body["extracted"]["language"] == "hi"
    assert turn_body["final_status"] in {"confirmed", "rescheduled"}
    assert any(
        entry["role"] == "customer" and entry["content"] == body["transcribed_text"]
        for entry in turn_body["transcript"]
    )


def test_audio_endpoint_success_preserves_language_and_fields(client, monkeypatch):
    started = _start_session(client, language="en")
    service = _FakeGemini(
        transcript="The washing machine is leaking water near SBI bank. I am free 14:00-16:00."
    )
    monkeypatch.setattr(api_module, "GeminiService", lambda: service)

    response = _upload(
        client, started["session_id"], content=MP4, mime="audio/mp4;codecs=mp4a.40.2"
    )
    assert response.status_code == 200
    body = response.json()
    assert body["transcribed_text"] == service.transcript
    assert body["transcription_language"] == "en"
    assert body["audio_mime_type"] == "audio/mp4"
    assert body["audio_size_bytes"] == len(MP4)
    assert service.calls[0][1] == "audio/mp4"
    assert body["extracted"]["appliance"] == "washing_machine"
    assert body["visit"] is not None


def test_audio_endpoint_maps_upload_validation_errors(client, monkeypatch):
    started = _start_session(client, language="en")
    session_id = started["session_id"]
    calls = []

    def fake_service():
        calls.append(1)
        return _FakeGemini(transcript="unused")

    monkeypatch.setattr(api_module, "GeminiService", fake_service)

    unsupported = _upload(client, session_id, content=b"abc", mime="text/plain")
    assert unsupported.status_code == 415
    assert unsupported.json()["detail"]["code"] == "unsupported_audio_format"
    assert unsupported.json()["detail"]["stage"] == "upload"

    too_short = _upload(client, session_id, content=b"\x1aE\xdf\xa3", mime="audio/webm")
    assert too_short.status_code == 400
    assert too_short.json()["detail"]["code"] == "audio_too_short"

    wrong_content = _upload(
        client, session_id, content=b"not webm" + b"\x00" * 240, mime="audio/webm"
    )
    assert wrong_content.status_code == 400
    assert wrong_content.json()["detail"]["code"] == "invalid_audio_content"

    monkeypatch.setattr(api_module, "MAX_AUDIO_BYTES", 200)
    too_large = _upload(client, session_id, content=WEBM, mime="audio/webm")
    assert too_large.status_code == 413
    assert too_large.json()["detail"]["code"] == "audio_too_large"
    assert too_large.json()["detail"]["stage"] == "upload"
    assert calls == []


def test_audio_endpoint_maps_transcription_failures(client, monkeypatch):
    started = _start_session(client, language="en")
    session_id = started["session_id"]

    monkeypatch.setattr(
        api_module, "GeminiService", lambda: _FakeGemini(configured=False, error=None)
    )
    not_configured = _upload(client, session_id)
    assert not_configured.status_code == 503
    assert not_configured.json()["detail"]["code"] == "gemini_not_configured"

    cases = [
        (
            TranscriptionError(
                "Speech transcription timed out while contacting Gemini.",
                category="timeout",
                code="transcription_timeout",
                http_status=504,
            ),
            504,
            "transcription_timeout",
        ),
        (
            TranscriptionError(
                "No speech was recognized in the recording.",
                category="empty_response",
                code="empty_transcript",
                http_status=422,
            ),
            422,
            "empty_transcript",
        ),
        (
            TranscriptionError(
                "The speech transcription service is temporarily unavailable.",
                category="temporary_outage",
                code="transcription_service_unavailable",
                http_status=503,
            ),
            503,
            "transcription_service_unavailable",
        ),
        (
            TranscriptionError(
                "Gemini could not transcribe this recording.",
                category="provider_error",
                code="transcription_failed",
                http_status=502,
            ),
            502,
            "transcription_failed",
        ),
    ]
    for error, expected_status, expected_code in cases:
        service = _FakeGemini(error=error)
        monkeypatch.setattr(api_module, "GeminiService", lambda service=service: service)
        response = _upload(client, session_id)
        assert response.status_code == expected_status
        assert response.json()["detail"]["code"] == expected_code
        assert response.json()["detail"]["stage"] == "transcription"

    # Unexpected provider exceptions must not leak payload details.
    service = _FakeGemini(error=ValueError("secret provider payload"))
    monkeypatch.setattr(api_module, "GeminiService", lambda service=service: service)
    unexpected = _upload(client, session_id)
    assert unexpected.status_code == 502
    assert unexpected.json()["detail"]["code"] == "transcription_failed"
    assert "secret" not in unexpected.text


def test_audio_endpoints_require_existing_session(client, monkeypatch):
    monkeypatch.setattr(api_module, "GeminiService", lambda: _FakeGemini())
    missing = _upload(client, "does-not-exist")
    assert missing.status_code == 404
    assert "session not found" in missing.json()["detail"].lower()

    missing_transcribe = client.post(
        "/api/simulation/transcribe",
        data={"session_id": "does-not-exist", "language": "en"},
        files={"audio": ("recording.webm", WEBM, "audio/webm")},
    )
    assert missing_transcribe.status_code == 404


def test_health_and_dashboard_expose_truthful_service_fields(client):
    health = client.get("/api/health").json()
    assert health["database"]["tables_ready"] is True
    assert health["gemini"]["last_request"]["state"] in {"no_calls_yet", "ok", "failed"}
    assert health["gemini"]["audio_model"]
    assert health["audio"]["max_upload_bytes"] > 0
    assert health["rag"]["mode"] in {"semantic", "keyword_fallback"}

    services = client.get("/api/dashboard").json()["services"]
    assert "mongodb_reachable" in services
    assert "gemini_last_request" in services
    assert "mongodb_escalations" in services
    assert services["llm_mode"] in {"gemini", "offline_rule_based"}


def test_gemini_runtime_snapshot_tracks_success_and_failure():
    reset_gemini_runtime_status()
    try:
        assert gemini_runtime_snapshot()["state"] == "no_calls_yet"
        record_gemini_success("audio_transcription")
        assert gemini_runtime_snapshot()["state"] == "ok"
        assert gemini_runtime_snapshot()["last_success_kind"] == "audio_transcription"
        record_gemini_failure("structured_extraction", "timeout")
        failed = gemini_runtime_snapshot()
        assert failed["state"] == "failed"
        assert failed["last_failure_category"] == "timeout"
    finally:
        reset_gemini_runtime_status()
