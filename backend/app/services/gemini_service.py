"""Gemini audio transcription for optional speech input in SevaSetu AI.

LLM structured extraction and FAQ responses use LangChain's
`ChatGoogleGenerativeAI` in `backend/app/ai/llm.py`; this service reuses the
existing audio validation and bounded-retry infrastructure.
"""

import logging
import os
import tempfile
import time
from pathlib import Path

from google.genai import types

from backend.app.core.config import GEMINI_API_KEY, GEMINI_AUDIO_MODEL, MAX_AUDIO_BYTES
from backend.app.services.audio_validation import normalize_audio_mime, validate_audio
from backend.app.services.runtime_status import (
    record_gemini_failure,
    record_gemini_success,
)
from shared.gemini_runtime import call_with_retry, create_gemini_client, gemini_error_category

LOGGER = logging.getLogger("sevasetu.gemini_audio")

# Kept for backwards compatibility with any import of the previous constant.
AUDIO_MIME_NORMALIZATION = {"audio/mp4": "audio/m4a"}


class TranscriptionError(RuntimeError):
    """User-facing transcription failure with an HTTP/API category and code."""

    def __init__(
        self,
        message: str,
        *,
        category: str = "provider_error",
        code: str = "transcription_failed",
        http_status: int = 502,
        stage: str = "transcription",
    ):
        super().__init__(message)
        self.category = category
        self.code = code
        self.http_status = http_status
        self.stage = stage


def _transcription_failure(category: str) -> tuple[int, str, str, str]:
    """Map a sanitized Gemini error category to (status, code, stage, message)."""
    if category == "timeout":
        return (
            504,
            "transcription_timeout",
            "transcription",
            "Speech transcription timed out while contacting Gemini. "
            "Try a shorter recording or continue by text.",
        )
    if category == "quota":
        return (
            429,
            "transcription_quota_exhausted",
            "transcription",
            "Speech transcription quota is exhausted. "
            "Please try again later or continue by text.",
        )
    if category == "authentication":
        return (
            503,
            "transcription_not_configured",
            "transcription",
            "Speech transcription is unavailable because the Gemini API key was rejected. "
            "Continue with text input.",
        )
    if category == "temporary_outage":
        return (
            503,
            "transcription_service_unavailable",
            "transcription",
            "The speech transcription service is temporarily unavailable. "
            "Please retry or continue by text.",
        )
    return (
        502,
        "transcription_failed",
        "transcription",
        "Gemini could not transcribe this recording. "
        "Please retry or continue by text.",
    )


class GeminiService:
    def __init__(self):
        self.client = create_gemini_client(GEMINI_API_KEY) if GEMINI_API_KEY else None

    def configured(self) -> bool:
        return self.client is not None

    @staticmethod
    def _extract_response_text(response) -> str:
        direct_text = getattr(response, "text", None)
        if direct_text:
            return str(direct_text).strip()
        parts = []
        for candidate in getattr(response, "candidates", None) or []:
            for part in getattr(getattr(candidate, "content", None), "parts", None) or []:
                part_text = getattr(part, "text", None)
                if part_text:
                    parts.append(str(part_text))
        return "\n".join(parts).strip()

    @staticmethod
    def _config() -> types.GenerateContentConfig:
        kwargs: dict = {"max_output_tokens": 200}
        if GEMINI_AUDIO_MODEL.lower().startswith("gemini-helium"):
            kwargs["thinking_config"] = types.ThinkingConfig(thinking_level="MINIMAL")
        else:
            kwargs["temperature"] = 0.0
        return types.GenerateContentConfig(**kwargs)

    def transcribe(self, audio: bytes, mime_type: str, context: str = "") -> str:
        """Transcribe recorded speech, preserving the customer's language."""
        client = self.client
        if client is None:
            record_gemini_failure("audio_transcription", "not_configured")
            raise TranscriptionError(
                "Gemini API key is missing; speech transcription is unavailable.",
                category="not_configured",
                code="gemini_not_configured",
                http_status=503,
                stage="transcription",
            )

        # Validation errors remain ValueError subclasses so callers can map
        # unsupported format / too short / too large to distinct HTTP statuses.
        suffix = validate_audio(audio, mime_type, max_bytes=MAX_AUDIO_BYTES)
        normalized = normalize_audio_mime(mime_type)
        prompt = (
            "Transcribe only the customer's speech. Return plain text in the original "
            "language (Hindi or English). Do not answer, translate or add any text. "
            + context
        ).strip()

        started = time.perf_counter()
        inline_limit = min(MAX_AUDIO_BYTES, 4 * 1024 * 1024)
        try:
            if len(audio) <= inline_limit:
                response = call_with_retry(
                    lambda: client.models.generate_content(
                        model=GEMINI_AUDIO_MODEL,
                        contents=[
                            prompt,
                            types.Part.from_bytes(data=audio, mime_type=normalized),
                        ],
                        config=self._config(),
                    ),
                    "audio_transcription",
                    retry_timeouts=False,
                )
                transcript = self._extract_response_text(response)
            else:
                transcript = self._transcribe_via_upload(audio, normalized, suffix, prompt)
        except TranscriptionError:
            raise
        except Exception as error:
            category = gemini_error_category(error)
            status, code, stage, message = _transcription_failure(category)
            record_gemini_failure("audio_transcription", category)
            LOGGER.warning(
                "Gemini audio transcription failed category=%s error_type=%s elapsed_ms=%d",
                category,
                type(error).__name__,
                round((time.perf_counter() - started) * 1000),
            )
            raise TranscriptionError(
                message,
                category=category,
                code=code,
                http_status=status,
                stage=stage,
            ) from error

        if not transcript:
            record_gemini_failure("audio_transcription", "empty_response")
            raise TranscriptionError(
                "No speech was recognized in the recording. "
                "Please try again closer to the microphone or continue by text.",
                category="empty_response",
                code="empty_transcript",
                http_status=422,
                stage="transcription",
            )

        record_gemini_success("audio_transcription")
        LOGGER.info(
            "timing stage=gemini_audio_transcription duration_ms=%d bytes=%d chars=%d",
            round((time.perf_counter() - started) * 1000),
            len(audio),
            len(transcript),
        )
        return transcript

    def _transcribe_via_upload(
        self, audio: bytes, mime_type: str, suffix: str, prompt: str
    ) -> str:
        client = self.client
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as temp_file:
            temp_file.write(audio)
            temp_path = Path(temp_file.name)
        uploaded = None
        try:
            uploaded = client.files.upload(
                file=str(temp_path), config={"mime_type": mime_type}
            )
            response = call_with_retry(
                lambda: client.models.generate_content(
                    model=GEMINI_AUDIO_MODEL,
                    contents=[
                        prompt,
                        types.Part.from_uri(file_uri=uploaded.uri, mime_type=mime_type),
                    ],
                    config=self._config(),
                ),
                "audio_transcription",
                retry_timeouts=False,
            )
            return self._extract_response_text(response)
        finally:
            if uploaded is not None:
                try:
                    client.files.delete(name=uploaded.name)
                except Exception:
                    LOGGER.debug("Could not delete temporary Gemini audio file.")
            try:
                os.unlink(temp_path)
            except OSError:
                pass
