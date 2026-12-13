"""Embedder port: turns text into vectors for the profile RAG pipeline. Same
port/adapter shape as every other provider in this project - a free, deterministic
implementation every test runs against, and a real one with deferred imports.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


class EmbeddingError(Exception):
    """Raised when an embedder fails to produce a vector."""


@runtime_checkable
class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...
