"""Focused configuration and mocked-model tests for Gemini 3.5 Flash."""

import importlib
import warnings
from pathlib import Path
from types import SimpleNamespace

from langchain_core.messages import AIMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai.chat_models import _uses_fixed_sampling_and_disallows_prefill

from backend.app.ai.llm import SevaSetuLLM
from backend.app.core import config
from backend.app.schemas.schemas import RepairExtraction
from backend.app.services import gemini_service

BASE_DIR = Path(__file__).resolve().parents[2]
MODEL = "gemini-3.5-flash"
EMBEDDING_MODEL = "gemini-embedding-001"


def _reload_config(monkeypatch, **values):
    for name in (
        "GEMINI_MODEL", "GEMINI_TEXT_MODEL", "GEMINI_AUDIO_MODEL",
        "GEMINI_EMBEDDING_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    try:
        return importlib.reload(config)
    finally:
        # Restore module values to match the real environment after the test.
        importlib.reload(config)


def test_config_defaults_use_gemini_35_flash(monkeypatch):
    cfg = _reload_config(monkeypatch)
    assert cfg.GEMINI_MODEL == MODEL
    assert cfg.GEMINI_AUDIO_MODEL == MODEL
    assert cfg.GEMINI_EMBEDDING_MODEL == EMBEDDING_MODEL


def test_legacy_text_model_alias_is_still_honored(monkeypatch):
    cfg = _reload_config(monkeypatch, GEMINI_TEXT_MODEL=MODEL)
    assert cfg.GEMINI_MODEL == MODEL
    assert cfg.GEMINI_AUDIO_MODEL == MODEL
    assert cfg.GEMINI_EMBEDDING_MODEL == EMBEDDING_MODEL


def test_env_example_declares_gemini_35_flash():
    example = (BASE_DIR / ".env.example").read_text(encoding="utf-8")
    assert f"GEMINI_MODEL={MODEL}" in example
    assert f"GEMINI_AUDIO_MODEL={MODEL}" in example
    assert f"GEMINI_EMBEDDING_MODEL={EMBEDDING_MODEL}" in example
    assert "gemini-2.5-flash" not in example


def test_langchain_chat_and_structured_output_with_gemini_35_flash():
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        llm = SevaSetuLLM(api_key="test-placeholder-key", model=MODEL)
    assert llm.mode == "gemini"
    assert isinstance(llm.chat, ChatGoogleGenerativeAI)
    assert llm.chat.model == MODEL
    assert llm.chat.temperature == 0
    assert llm.structured_chain is not None
    assert not any("fixed sampling" in str(w.message).lower() for w in caught)
    assert _uses_fixed_sampling_and_disallows_prefill(MODEL) is False

    expected = RepairExtraction(
        appliance="washing_machine",
        problem="water_leakage",
        landmark="SBI bank",
        preferred_time_slot="14:00-16:00",
        language="hi",
    )
    llm.structured_chain = SimpleNamespace(invoke=lambda _messages: expected)
    assert llm.extract_details("washing machine water leak", "hi") == expected

    llm.chat = SimpleNamespace(invoke=lambda _messages: AIMessage(content="Mock price INR 500."))
    assert "Mock price INR 500." in llm.answer_faq("price", [{"source": "mock_price_list.md", "text": "INR 500"}], "en")


def test_audio_transcription_request_format_with_gemini_35_flash(monkeypatch):
    monkeypatch.setattr(gemini_service, "GEMINI_API_KEY", "", raising=False)
    monkeypatch.setattr(gemini_service, "GEMINI_AUDIO_MODEL", MODEL, raising=False)
    recorded = []

    class _FakeModels:
        def generate_content(self, *, model, contents, config):
            recorded.append((model, contents, config))
            return SimpleNamespace(text="मेरी washing machine पानी leak कर रही है")

    service = gemini_service.GeminiService()
    service.client = SimpleNamespace(models=_FakeModels())
    assert service.configured()

    audio = b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 100
    transcript = service.transcribe(audio, "audio/wav")

    assert "washing machine" in transcript
    assert len(recorded) == 1
    model, contents, config = recorded[0]
    assert model == MODEL
    assert len(contents) == 2
    assert contents[1].inline_data.mime_type == "audio/wav"
    assert contents[1].inline_data.data == audio
    assert config.temperature == 0.0
    assert config.max_output_tokens == 200
