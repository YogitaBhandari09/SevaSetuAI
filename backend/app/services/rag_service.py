"""Source-aware RAG over the SevaSetu repair knowledge base.

Loads Markdown and JSON files from `knowledge_base/`, chunks them, optionally
indexes them in ChromaDB with Gemini embeddings (`RAG_USE_SEMANTIC=true`), and
retrieves only excerpts that meet a minimum relevance score. Unsupported
questions return no chunks so the agent refuses rather than inventing facts.
"""

import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Any, Callable

try:
    import chromadb
except Exception:
    chromadb = None

try:
    from google import genai
except Exception:
    genai = None

from backend.app.core.config import RAG_MIN_SCORE

LOGGER = logging.getLogger("sevasetu.rag")
STOPWORDS = {
    "the", "is", "are", "a", "an", "to", "for", "of", "and", "or", "in", "on",
    "my", "i", "me", "will", "what", "how", "much", "cost", "please", "about",
    "है", "हैं", "की", "का", "के", "में", "मेरी", "मेरा", "और", "कितना", "खर्च",
}


def _tokenize(text: str) -> set[str]:
    return {
        token for token in re.findall(r"[a-z0-9]+|[\u0900-\u097F]+", text.lower())
        if len(token) > 1 and token not in STOPWORDS
    }


class GeminiEmbeddingProvider:
    def __init__(self, api_key: str, model: str = "gemini-embedding-001"):
        self.api_key = api_key
        self.model = model
        self.client = genai.Client(api_key=api_key) if api_key and genai is not None else None

    def embed(self, texts: list[str]) -> list[list[float]]:
        if self.client is None:
            raise RuntimeError("Gemini embeddings are not configured.")
        vectors = []
        for text in texts:
            result = self.client.models.embed_content(model=self.model, contents=text)
            embedding = result.embeddings[0].values if result.embeddings else None
            if embedding is None:
                raise RuntimeError("Gemini returned no embedding.")
            vectors.append(list(embedding))
        return vectors


class RepairKnowledgeIndex:
    def __init__(
        self,
        knowledge_dir: Path,
        persist_dir: Path,
        embedding_fn: Callable[[list[str]], list[list[float]]] | None = None,
        *,
        min_score: float = RAG_MIN_SCORE,
    ):
        self.knowledge_dir = knowledge_dir
        self.persist_dir = persist_dir
        self.embedding_fn = embedding_fn
        self.min_score = min_score
        self.documents: list[dict] = []
        self.collection = None
        self.semantic_retrieval_enabled = False
        self._query_cache: dict[tuple[str, int], list[dict]] = {}
        if chromadb is not None and embedding_fn is not None:
            try:
                client = chromadb.PersistentClient(path=str(persist_dir))
                self.collection = client.get_or_create_collection(
                    name="sevasetu_repair_knowledge",
                    metadata={"hnsw:space": "cosine"},
                )
                self.semantic_retrieval_enabled = True
            except Exception as error:
                LOGGER.warning(
                    "Chroma initialization failed: error_category=%s", type(error).__name__
                )

    def rebuild(self) -> int:
        chunks = self._load_documents()
        self.documents = chunks
        if self.collection is not None and self.embedding_fn is not None:
            try:
                if not chunks:
                    return 0
                embeddings = self.embedding_fn([chunk["text"] for chunk in chunks])
                if len(embeddings) != len(chunks):
                    raise RuntimeError("Embedding provider returned an unexpected number of vectors.")
                existing = self.collection.get(ids=[chunk["id"] for chunk in chunks])
                if existing and existing.get("ids"):
                    self.collection.delete(ids=existing["ids"])
                self.collection.add(
                    ids=[chunk["id"] for chunk in chunks],
                    embeddings=embeddings,
                    documents=[chunk["text"] for chunk in chunks],
                    metadatas=[
                        {"source": chunk["source"], "index": str(index)}
                        for index, chunk in enumerate(chunks)
                    ],
                )
                LOGGER.info("Semantic repair knowledge index rebuilt chunk_count=%d", len(chunks))
            except Exception as error:
                LOGGER.error(
                    "Semantic index rebuild failed: error_category=%s", type(error).__name__
                )
                self.semantic_retrieval_enabled = False
        return len(chunks)

    def _load_documents(self) -> list[dict]:
        chunks = []
        if not self.knowledge_dir.exists():
            return chunks
        for path in sorted(self.knowledge_dir.iterdir()):
            if not path.is_file() or path.suffix.lower() not in {".md", ".json"}:
                continue
            text = path.read_text(encoding="utf-8")
            sections = self._chunk_markdown(text) if path.suffix == ".md" else self._chunk_json(
                path.name, json.loads(text)
            )
            for index, section in enumerate(sections):
                if not section.strip():
                    continue
                chunks.append({
                    "id": hashlib.sha256(f"{path.name}:{index}".encode()).hexdigest(),
                    "text": section[:12000],
                    "source": path.name,
                })
        return chunks

    def ensure_index(self, rebuild: bool = False) -> int:
        if rebuild:
            return self.rebuild()
        self.documents = self._load_documents()
        if self.collection is not None:
            try:
                if self.collection.count() > 0:
                    return len(self.documents)
            except Exception as error:
                LOGGER.warning("Chroma index check failed: error_category=%s", type(error).__name__)
        return self.rebuild() if self.semantic_retrieval_enabled else len(self.documents)

    @staticmethod
    def _chunk_markdown(text: str) -> list[str]:
        chunks = []
        current = []
        for line in text.splitlines():
            if line.startswith("#") and current:
                chunks.append("\n".join(current).strip())
                current = [line]
            else:
                current.append(line)
        if current:
            chunks.append("\n".join(current).strip())
        return [chunk for chunk in chunks if len(chunk) >= 20]

    @staticmethod
    def _chunk_json(filename: str, value: dict) -> list[str]:
        return [
            f"{filename}: {key} - {json.dumps(item, ensure_ascii=False)}"
            for key, item in value.items()
        ]

    def retrieve(self, query: str, limit: int = 3) -> list[dict[str, Any]]:
        cache_key = (query.strip().lower(), limit)
        cached = self._query_cache.get(cache_key)
        if cached is not None:
            return [dict(item) for item in cached]

        q_terms = _tokenize(query)
        scored: list[tuple[float, dict[str, Any]]] = []
        for doc in self.documents:
            d_terms = _tokenize(doc["text"])
            overlap = q_terms & d_terms
            score = len(overlap) / max(1, len(q_terms))
            if score >= self.min_score:
                scored.append((score, {"text": doc["text"], "source": doc["source"], "score": round(score, 3)}))
        scored.sort(key=lambda item: item[0], reverse=True)
        results = [item[1] for item in scored[:limit]]

        # Chroma semantic matches are only accepted when they also pass a lexical
        # sanity check on key terms (avoids hallucinated context for off-topic questions).
        if (
            not results
            and self.collection is not None
            and self.embedding_fn is not None
            and self.semantic_retrieval_enabled
        ):
            try:
                embeddings = self.embedding_fn([query])
                raw = self.collection.query(
                    query_embeddings=embeddings,
                    n_results=min(limit, max(1, len(self.documents))),
                )
                for doc, meta in zip(
                    raw.get("documents", [[]])[0],
                    raw.get("metadatas", [[]])[0],
                ):
                    if q_terms & _tokenize(doc):
                        results.append({"text": doc, "source": meta.get("source", "unknown")})
            except Exception as error:
                LOGGER.warning("Chroma retrieval failed: %s", type(error).__name__)

        if len(self._query_cache) >= 128:
            self._query_cache.pop(next(iter(self._query_cache)))
        self._query_cache[cache_key] = [dict(item) for item in results]
        return [dict(item) for item in results]
