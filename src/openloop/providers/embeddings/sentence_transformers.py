"""Real local embedder. ``sentence-transformers`` (and the ``torch`` it pulls in)
is imported inside the method that needs it: importing this module - or even
``openloop.providers.embeddings`` - must not require the ``rag`` extra, or
``openloop --help`` breaks for anyone who hasn't installed it.

Runs entirely on your own machine, unlike every other real provider in this
project - no API key, no account, no network call once the model is downloaded.
"""

from __future__ import annotations

from typing import Any

from openloop.providers.embeddings.base import EmbeddingError

_INSTALL_HINT = (
    "Real profile RAG needs the 'rag' extra: pip install -e '.[rag]' "
    "(or set OPENLOOP_JOB_SEARCH__EMBEDDING_PROVIDER=stub)."
)

_DEFAULT_MODEL = "all-MiniLM-L6-v2"


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str = _DEFAULT_MODEL) -> None:
        self._model_name = model_name
        self._model_cache: Any = None

    def embed(self, texts: list[str]) -> list[list[float]]:
        model = self._model()
        try:
            vectors = model.encode(list(texts))
        except Exception as exc:
            raise EmbeddingError(f"embedding failed: {exc}") from exc
        return [[float(x) for x in vector] for vector in vectors]

    def _model(self) -> Any:
        if self._model_cache is not None:
            return self._model_cache
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise EmbeddingError(_INSTALL_HINT) from exc

        self._model_cache = SentenceTransformer(self._model_name)
        return self._model_cache
