"""RAG over the candidate profile: chunk the markdown, embed each chunk, and at
query time retrieve the most relevant ones instead of handing the whole profile to
every LLM call. Pure functions over an ``Embedder`` (the port/adapter in
``providers/embeddings``) - no IO, no database. Rebuilt fresh from the profile file
on every ``discover`` run, so there is no stale-embedding cache to invalidate.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from openloop.providers.embeddings.base import Embedder

_HEADER_SPLIT = re.compile(r"\n(?=#{1,6} )")


def chunk_profile(markdown: str, max_chars: int = 500) -> list[str]:
    """Split on markdown headers first - the profile is already organized into
    sections - then, within an over-long section, pack paragraphs greedily up to
    ``max_chars`` so one chunk stays one coherent idea for embedding.
    """
    sections = [s.strip() for s in _HEADER_SPLIT.split(markdown.strip()) if s.strip()]
    chunks: list[str] = []
    for section in sections:
        if len(section) <= max_chars:
            chunks.append(section)
            continue
        paragraphs = [p.strip() for p in section.split("\n\n") if p.strip()]
        buffer = ""
        for paragraph in paragraphs:
            if buffer and len(buffer) + len(paragraph) + 2 > max_chars:
                chunks.append(buffer)
                buffer = paragraph
            else:
                buffer = f"{buffer}\n\n{paragraph}" if buffer else paragraph
        if buffer:
            chunks.append(buffer)
    return chunks


@dataclass(frozen=True)
class ProfileIndex:
    chunks: list[str]
    vectors: list[list[float]]


def build_profile_index(embedder: Embedder, markdown: str, max_chars: int = 500) -> ProfileIndex:
    chunks = chunk_profile(markdown, max_chars)
    vectors = embedder.embed(chunks) if chunks else []
    return ProfileIndex(chunks=chunks, vectors=vectors)


def retrieve_context(index: ProfileIndex, embedder: Embedder, query: str, k: int = 4) -> str:
    if not index.chunks:
        return ""
    (query_vector,) = embedder.embed([query])
    scored = sorted(
        zip(index.chunks, index.vectors, strict=False),
        key=lambda pair: _cosine(query_vector, pair[1]),
        reverse=True,
    )
    return "\n\n".join(chunk for chunk, _ in scored[:k])


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    norm_a = math.sqrt(sum(x * x for x in a)) or 1.0
    norm_b = math.sqrt(sum(x * x for x in b)) or 1.0
    return dot / (norm_a * norm_b)
