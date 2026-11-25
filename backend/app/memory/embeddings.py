"""Embedding providers for Obsidian RAG (offline deterministic 1024d, Ollama, and FTS-only)."""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from abc import ABC, abstractmethod
from collections.abc import Sequence

import httpx

from app.core.models import ObsidianEmbeddingMode

EMBEDDING_DIM = 1024
_WORD_RE = re.compile(r"[0-9A-Za-z\u0410-\u042f\u0430-\u044f\u0401\u0451_]{2,}")


def estimate_tokens(text: str) -> int:
    """Fast deterministic token count estimator suitable for RU/EN mixed Markdown."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def _l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 1e-12:
        return vec
    inv = 1.0 / norm
    return [v * inv for v in vec]


def _fit_dimension(vec: Sequence[float], target_dim: int = EMBEDDING_DIM) -> list[float]:
    if len(vec) == target_dim:
        return _l2_normalize([float(x) for x in vec])
    if len(vec) > target_dim:
        return _l2_normalize([float(x) for x in vec[:target_dim]])
    padded = [float(x) for x in vec] + [0.0] * (target_dim - len(vec))
    return _l2_normalize(padded)


class EmbeddingProvider(ABC):
    """Abstract embedding interface producing fixed 1024-d vectors for sqlite-vec."""

    mode: ObsidianEmbeddingMode
    dim: int = EMBEDDING_DIM

    @abstractmethod
    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed a batch of texts into 1024-d normalized float vectors."""

    async def embed_query(self, query: str) -> list[float]:
        vectors = await self.embed_texts([query])
        return vectors[0] if vectors else [0.0] * self.dim


class LocalDeterministicEmbedder(EmbeddingProvider):
    """Zero-dependency offline 1024-d subword/n-gram hashing embedder for RU/EN text."""

    mode = ObsidianEmbeddingMode.LOCAL_DETERMINISTIC
    dim = EMBEDDING_DIM

    @staticmethod
    def _add_feature(vec: list[float], feature: str, weight: float) -> None:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        bucket_raw = int.from_bytes(digest[:4], "little")
        sign_raw = int.from_bytes(digest[4:], "little")
        idx = bucket_raw % EMBEDDING_DIM
        sign = 1.0 if (sign_raw & 1) == 0 else -1.0
        vec[idx] += sign * weight

    def embed_one_sync(self, text: str) -> list[float]:
        normalized = unicodedata.normalize("NFKC", text).lower().replace("\u0451", "\u0435")
        words = _WORD_RE.findall(normalized)
        vec = [0.0] * EMBEDDING_DIM
        if not words:
            return vec

        for i, word in enumerate(words):
            self._add_feature(vec, f"w:{word}", 2.0)
            if len(word) >= 5:
                self._add_feature(vec, f"p4:{word[:4]}", 1.2)
                self._add_feature(vec, f"p5:{word[:5]}", 1.0)
            padded = f"<{word}>"
            for n in (3, 4, 5):
                if len(padded) >= n:
                    for start in range(len(padded) - n + 1):
                        self._add_feature(vec, f"c{n}:{padded[start : start + n]}", 0.75)
            if i + 1 < len(words):
                self._add_feature(vec, f"b:{word}_{words[i + 1]}", 1.4)

        return _l2_normalize(vec)

    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        return [self.embed_one_sync(text) for text in texts]


class OllamaEmbedder(EmbeddingProvider):
    """Local Ollama embedding provider (DIRECT loopback, default bge-m3 1024d)."""

    mode = ObsidianEmbeddingMode.OLLAMA
    dim = EMBEDDING_DIM

    def __init__(
        self,
        *,
        endpoint: str = "http://127.0.0.1:11434",
        model: str = "bge-m3",
        timeout_sec: float = 30.0,
    ) -> None:
        self._endpoint = endpoint.rstrip("/")
        self._model = model
        self._timeout_sec = timeout_sec

    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        async with httpx.AsyncClient(timeout=self._timeout_sec, trust_env=False) as client:
            resp = await client.post(
                f"{self._endpoint}/api/embed",
                json={"model": self._model, "input": list(texts)},
            )
            if resp.status_code == 404:
                # Legacy Ollama endpoint fallback
                vectors: list[list[float]] = []
                for item in texts:
                    legacy = await client.post(
                        f"{self._endpoint}/api/embeddings",
                        json={"model": self._model, "prompt": item},
                    )
                    legacy.raise_for_status()
                    emb = legacy.json().get("embedding") or []
                    vectors.append(_fit_dimension(emb, self.dim))
                return vectors

            resp.raise_for_status()
            payload = resp.json()
            raw_embeddings = payload.get("embeddings") or []
            if len(raw_embeddings) != len(texts):
                raise RuntimeError(
                    f"Ollama embed returned {len(raw_embeddings)} vectors for {len(texts)} inputs"
                )
            return [_fit_dimension(emb, self.dim) for emb in raw_embeddings]


class FtsOnlyEmbedder(EmbeddingProvider):
    """Disabled vector embedder for pure FTS5 BM25 fallback mode."""

    mode = ObsidianEmbeddingMode.FTS_ONLY
    dim = EMBEDDING_DIM

    async def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        del texts
        return []


def create_embedding_provider(
    mode: ObsidianEmbeddingMode,
    *,
    ollama_endpoint: str = "http://127.0.0.1:11434",
    ollama_model: str = "bge-m3",
) -> EmbeddingProvider:
    if mode == ObsidianEmbeddingMode.OLLAMA:
        return OllamaEmbedder(endpoint=ollama_endpoint, model=ollama_model)
    if mode == ObsidianEmbeddingMode.FTS_ONLY:
        return FtsOnlyEmbedder()
    return LocalDeterministicEmbedder()
