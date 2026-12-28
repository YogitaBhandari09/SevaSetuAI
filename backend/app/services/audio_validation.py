"""Audio upload validation and MIME normalization for SevaSetu AI.

Browser recordings are accepted in the formats produced by MediaRecorder
(WebM/Opus in Chromium/Firefox, MP4/AAC in Safari) as well as WAV uploads.
Validation checks the declared MIME type, byte limits, and container magic
bytes before any audio is sent to Gemini.
"""

MAX_AUDIO_BYTES = 8 * 1024 * 1024
MIN_AUDIO_BYTES = 100

PARSEABLE_AUDIO_TYPES = (
    "audio/wav",
    "audio/x-wav",
    "audio/wave",
    "audio/webm",
    "audio/ogg",
    "audio/mp4",
    "audio/m4a",
    "audio/x-m4a",
    "audio/mpeg",
    "audio/mp3",
    "audio/aac",
)

AUDIO_SUFFIXES = {
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/wave": ".wav",
    "audio/webm": ".webm",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/mp4": ".m4a",
    "audio/m4a": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/ogg": ".ogg",
    "audio/aac": ".aac",
}

# Normalize aliases to the MIME types documented as supported by Gemini.
_MIME_ALIASES = {
    "audio/x-wav": "audio/wav",
    "audio/wave": "audio/wav",
    "audio/mp4": "audio/m4a",
    "audio/x-m4a": "audio/m4a",
    "audio/mp3": "audio/mpeg",
}


class AudioValidationError(ValueError):
    """Base class for rejected audio uploads (kept as ValueError for callers)."""

    code = "invalid_audio"
    http_status = 400
    stage = "audio_validation"


class UnsupportedAudioFormat(AudioValidationError):
    code = "unsupported_audio_format"
    http_status = 415


class AudioTooShort(AudioValidationError):
    code = "audio_too_short"
    http_status = 400


class AudioTooLarge(AudioValidationError):
    code = "audio_too_large"
    http_status = 413


class InvalidAudioContent(AudioValidationError):
    code = "invalid_audio_content"
    http_status = 400


def parse_audio_mime(mime_type: str | None) -> str:
    """Return the lower-case base MIME type without parameters/codecs."""
    return (mime_type or "").split(";", 1)[0].strip().lower()


def is_supported_audio_mime(mime_type: str | None) -> bool:
    return parse_audio_mime(mime_type) in AUDIO_SUFFIXES


def normalize_audio_mime(mime_type: str | None) -> str:
    """Normalize browser/container aliases to canonical Gemini MIME types."""
    base = parse_audio_mime(mime_type)
    return _MIME_ALIASES.get(base, base)


def _matches_format(canonical_mime: str, content: bytes) -> bool:
    if canonical_mime == "audio/wav":
        return content[:4] == b"RIFF" and content[8:12] == b"WAVE"
    if canonical_mime == "audio/webm":
        return content.startswith(b"\x1aE\xdf\xa3")
    if canonical_mime == "audio/ogg":
        return content.startswith(b"OggS")
    if canonical_mime == "audio/mpeg":
        return content.startswith(b"ID3") or content[:1] == b"\xff"
    if canonical_mime == "audio/m4a":
        return b"ftyp" in content[:32]
    if canonical_mime == "audio/aac":
        # ADTS AAC sync word (12 bits set), optionally preceded by ID3.
        return content.startswith(b"ID3") or (
            len(content) >= 2 and content[0] == 0xFF and (content[1] & 0xF0) == 0xF0
        )
    return False


def validate_audio(
    audio: bytes, mime_type: str, *, max_bytes: int | None = None
) -> str:
    """Validate audio bytes and return the file suffix for the canonical format."""
    declared = parse_audio_mime(mime_type)
    if declared not in AUDIO_SUFFIXES:
        raise UnsupportedAudioFormat("Unsupported audio format.")

    limit = MAX_AUDIO_BYTES if max_bytes is None else int(max_bytes)
    if len(audio) < MIN_AUDIO_BYTES:
        raise AudioTooShort("The recording is empty or too short.")
    if len(audio) > limit:
        limit_mb = f"{limit / (1024 * 1024):g}"
        raise AudioTooLarge(f"The recording exceeds the {limit_mb} MB size limit.")

    canonical = normalize_audio_mime(declared)
    if not _matches_format(canonical, audio):
        raise InvalidAudioContent("Audio content does not match the declared format.")
    return AUDIO_SUFFIXES[declared]
