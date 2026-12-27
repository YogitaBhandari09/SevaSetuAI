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
from backend.app.services.audio_validation import validate_audio
from shared.gemini_runtime import call_with_retry, create_gemini_client

LOGGER = logging.getLogger("sevasetu.gemini_audio")

AUDIO_MIME_NORMALIZATION = {"audio/mp4": "audio/m4a"}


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
            raise RuntimeError("Gemini API key is missing; speech transcription is unavailable.")
        suffix = validate_audio(audio, mime_type)
        normalized = AUDIO_MIME_NORMALIZATION.get(
            mime_type.split(";", 1)[0].strip().lower(),
            mime_type.split(";", 1)[0].strip().lower(),
        )
        prompt = (
            "Transcribe only the customer's speech. Return plain text in the original "
            "language (Hindi or English). Do not answer, translate or add any text. "
            + context
        ).strip()

        started = time.perf_counter()
        inline_limit = min(MAX_AUDIO_BYTES, 4 * 1024 * 1024)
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

        if not transcript:
            raise RuntimeError("Gemini returned an empty transcript.")
        LOGGER.info(
            "timing stage=gemini_audio_transcription duration_ms=%d chars=%d",
            round((time.perf_counter() - started) * 1000),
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
