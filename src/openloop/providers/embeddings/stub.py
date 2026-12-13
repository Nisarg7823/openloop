"""Deterministic, offline embedder - a hashed bag-of-words vector, unit-normalized
so plain dot products behave as cosine similarity. Not semantically smart (it has no
notion of synonyms), but deterministic across processes (unlike Python's own
``hash()`` for strings, which is salted per-run) and good enough to prove the
retrieval pipeline picks the most word-overlapping chunk - which is what every test
needs, without installing a real embedding model.
"""

from __future__ import annotations

import hashlib
import math
import re

_DIMENSIONS = 64
_WORD_PATTERN = re.compile(r"[a-z0-9]+")


class StubEmbedder:
    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    @staticmethod
    def _vector(text: str) -> list[float]:
        vector = [0.0] * _DIMENSIONS
        for word in _WORD_PATTERN.findall(text.lower()):
            index = int(hashlib.sha256(word.encode()).hexdigest(), 16) % _DIMENSIONS
            vector[index] += 1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]
