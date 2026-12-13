from __future__ import annotations

from openloop.config import Settings
from openloop.providers.embeddings.base import Embedder, EmbeddingError
from openloop.providers.embeddings.stub import StubEmbedder

__all__ = ["Embedder", "EmbeddingError", "build_embedder"]


def build_embedder(settings: Settings) -> Embedder:
    if settings.job_search.embedding_provider == "stub":
        return StubEmbedder()
    if settings.job_search.embedding_provider == "sentence-transformers":
        # Deferred import: see sentence_transformers.py's own docstring.
        from openloop.providers.embeddings.sentence_transformers import (
            SentenceTransformerEmbedder,
        )

        return SentenceTransformerEmbedder()
    raise EmbeddingError(f"unknown embedding provider: {settings.job_search.embedding_provider!r}")
