"""LangChain + Google Gemini integration for SevaSetu AI.

Provides structured output extraction (`RepairExtraction`) and source-aware FAQ
answering. LLM calls are isolated from deterministic scheduling logic.
"""

import logging
from collections.abc import Callable
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI

from backend.app.agent.prompts import EXTRACTION_SYSTEM_PROMPT, FAQ_ANSWER_SYSTEM_PROMPT
from backend.app.ai.offline_extractor import extract_offline
from backend.app.core.config import GEMINI_API_KEY, GEMINI_MODEL
from backend.app.schemas.schemas import RepairExtraction
from backend.app.services.runtime_status import (
    record_gemini_failure,
    record_gemini_success,
)
from shared.gemini_runtime import gemini_error_category

LOGGER = logging.getLogger("sevasetu.llm")

ExtractorFn = Callable[[str, str], RepairExtraction]
FaqFn = Callable[[str, list[dict[str, str]], str], str]


class SevaSetuLLM:
    """Thin LangChain facade with injectable callables for deterministic tests."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        extractor: ExtractorFn | None = None,
        faq_responder: FaqFn | None = None,
    ):
        self.api_key = api_key if api_key is not None else GEMINI_API_KEY
        self.model = model or GEMINI_MODEL
        self.chat: ChatGoogleGenerativeAI | None = None
        self.structured_chain: Any = None
        if self.api_key:
            self.chat = ChatGoogleGenerativeAI(
                model=self.model,
                api_key=self.api_key,
                temperature=0,
                timeout=30,
            )
            self.structured_chain = self.chat.with_structured_output(RepairExtraction)
        self._extractor = extractor
        self._faq_responder = faq_responder

    @property
    def mode(self) -> str:
        if self._extractor is not None:
            return "mock"
        return "gemini" if self.chat is not None else "offline_rule_based"

    def extract_details(self, text: str, language: str) -> RepairExtraction:
        if self._extractor is not None:
            return RepairExtraction.model_validate(self._extractor(text, language))
        if self.structured_chain is None:
            LOGGER.warning("Gemini key absent; using clearly labelled offline rule-based extraction.")
            return extract_offline(text, language)
        prompt = (
            f"Respond in the customer's language ({language}).\n"
            f"Customer text:\n{text}"
        )
        try:
            result = self.structured_chain.invoke([
                SystemMessage(content=EXTRACTION_SYSTEM_PROMPT),
                HumanMessage(content=prompt),
            ])
            validated = RepairExtraction.model_validate(result)
        except Exception as error:
            record_gemini_failure("structured_extraction", gemini_error_category(error))
            LOGGER.warning(
                "Gemini structured extraction failed (category=%s); no facts invented.",
                gemini_error_category(error),
            )
            raise
        record_gemini_success("structured_extraction")
        return validated

    def answer_faq(
        self, question: str, context_chunks: list[dict[str, str]], language: str
    ) -> str:
        if self._faq_responder is not None:
            return self._faq_responder(question, context_chunks, language)
        if not context_chunks or self.chat is None:
            # Deterministic source-aware fallback: quote only retrieved text.
            return _source_aware_fallback(question, context_chunks, language)
        context = "\n\n".join(
            f"[{item.get('source', 'knowledge')}] {item.get('text', '')}"
            for item in context_chunks
        )
        prompt = (
            f"Language: {language}\n"
            f"Question: {question}\n\n"
            f"Verified knowledge excerpts:\n{context}"
        )
        try:
            response = self.chat.invoke([
                SystemMessage(content=FAQ_ANSWER_SYSTEM_PROMPT),
                HumanMessage(content=prompt),
            ])
            text = str(getattr(response, "content", "")).strip()
            if not text:
                raise RuntimeError("Empty FAQ response")
        except Exception as error:
            record_gemini_failure("faq_generation", gemini_error_category(error))
            LOGGER.warning(
                "Gemini FAQ generation failed (category=%s).",
                gemini_error_category(error),
            )
            raise
        record_gemini_success("faq_generation")
        return text


def _source_aware_fallback(
    question: str, context_chunks: list[dict[str, str]], language: str
) -> str:
    """Answer strictly from retrieved chunks, or refuse when unsupported."""
    from backend.app.agent.prompts import UNSUPPORTED_KB_EN, UNSUPPORTED_KB_HI

    if not context_chunks:
        return UNSUPPORTED_KB_HI if language == "hi" else UNSUPPORTED_KB_EN
    q_terms = set(question.lower().split())
    # Price questions are only answerable when a chunk explicitly mentions a price.
    if any(word in question.lower() for word in ("cost", "price", "how much", "कितना", "कीमत", "खर्च")):
        priced = [
            c for c in context_chunks
            if any(token in c.get("text", "").lower() for token in ("inr", "₹", "mock price", "मॉक", "रुपये"))
            and len(q_terms & set(c.get("text", "").lower().split())) >= 2
        ]
        if not priced:
            return UNSUPPORTED_KB_HI if language == "hi" else UNSUPPORTED_KB_EN
        top = priced[0]
    else:
        scored = sorted(
            context_chunks,
            key=lambda c: len(q_terms & set(c.get("text", "").lower().split())),
            reverse=True,
        )
        top = scored[0]
        if len(q_terms & set(top.get("text", "").lower().split())) == 0:
            return UNSUPPORTED_KB_HI if language == "hi" else UNSUPPORTED_KB_EN
    snippet = top.get("text", "").strip()
    if len(snippet) > 500:
        snippet = snippet[:497] + "..."
    return f"{snippet} (source: {top.get('source', 'knowledge')})"
