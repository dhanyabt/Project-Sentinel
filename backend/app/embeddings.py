"""Embedding provider: Gemini embeddings with local sentence-transformers / hash fallback & NumPy cosine similarity."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Sequence

import numpy as np

from app.config import settings

logger = logging.getLogger("backend.embeddings")


class EmbeddingService:
    """Produces fixed-dimension normalized NumPy-backed embeddings for Adaptive RAG."""

    def __init__(self, dim: int | None = None) -> None:
        self.dim = dim or settings.embedding_dim
        self._st_model = None
        self._st_attempted = False

    def _normalize(self, vec: Sequence[float]) -> list[float]:
        arr = np.zeros(self.dim, dtype=np.float32)
        src = np.asarray(list(vec[: self.dim]), dtype=np.float32)
        arr[: len(src)] = src
        norm = float(np.linalg.norm(arr)) or 1.0
        return [round(float(x), 6) for x in (arr / norm)]

    def _hash_fallback_embed(self, text: str) -> list[float]:
        """Deterministic bag-of-ngrams NumPy projection fallback when no ML model is reachable."""
        vec = np.zeros(self.dim, dtype=np.float32)
        tokens = text.lower().split()
        if tokens:
            for tok in tokens:
                digest = hashlib.sha256(tok.encode("utf-8")).digest()
                idx = int.from_bytes(digest[:4], "little") % self.dim
                sign = 1.0 if (digest[4] % 2 == 0) else -1.0
                vec[idx] += sign
        return self._normalize(vec.tolist())

    def _get_sentence_transformer(self):
        if self._st_attempted:
            return self._st_model
        self._st_attempted = True
        try:
            from sentence_transformers import SentenceTransformer

            self._st_model = SentenceTransformer("all-MiniLM-L6-v2")
        except Exception as exc:
            logger.info("SentenceTransformer unavailable (%s); using NumPy projection fallback", exc)
            self._st_model = None
        return self._st_model

    def embed_text(self, text: str) -> list[float]:
        if settings.gemini_api_key:
            try:
                from google import genai
                from google.genai import types

                client = genai.Client(api_key=settings.gemini_api_key)
                resp = client.models.embed_content(
                    model=settings.gemini_embed_model,
                    contents=text,
                    config=types.EmbedContentConfig(output_dimensionality=self.dim),
                )
                return self._normalize(resp.embeddings[0].values)
            except Exception as exc:
                logger.warning("Gemini embedding failed (%s); falling back to local embedder", exc)

        model = self._get_sentence_transformer()
        if model is not None:
            try:
                vec = model.encode(text, normalize_embeddings=True)
                return self._normalize(vec.tolist())
            except Exception as exc:
                logger.warning("Local SentenceTransformer encode failed (%s); using NumPy fallback", exc)

        return self._hash_fallback_embed(text)


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """Compute cosine similarity using NumPy arrays."""
    if not a or not b:
        return 0.0
    length = min(len(a), len(b))
    va = np.asarray(a[:length], dtype=np.float32)
    vb = np.asarray(b[:length], dtype=np.float32)
    denom = float(np.linalg.norm(va) * np.linalg.norm(vb))
    if denom == 0.0:
        return 0.0
    return float(max(-1.0, min(1.0, float(np.dot(va, vb)) / denom)))
