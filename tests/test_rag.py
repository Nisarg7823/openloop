from __future__ import annotations

from openloop.providers.embeddings.stub import StubEmbedder
from openloop.rag import ProfileIndex, build_profile_index, chunk_profile, retrieve_context

PROFILE = """# Candidate Profile

## Experience
Forward Deployed Engineer with three years building backend systems and REST APIs.

## Skills
Python, MySQL, AI agents, agentic workflows, LangGraph.

## Preferences
Remote roles, full-time or contract, based in India.
"""


def test_chunk_profile_splits_on_markdown_headers() -> None:
    chunks = chunk_profile(PROFILE)
    assert len(chunks) == 4  # title + 3 sections
    assert any("Experience" in c for c in chunks)
    assert any("Skills" in c for c in chunks)
    assert any("Preferences" in c for c in chunks)


def test_chunk_profile_splits_a_long_section_into_multiple_chunks() -> None:
    long_section = "# One Big Section\n\n" + "\n\n".join(
        f"Paragraph {i} with some real content to pad it out further." for i in range(30)
    )
    chunks = chunk_profile(long_section, max_chars=200)
    assert len(chunks) > 1
    assert all(len(c) <= 220 for c in chunks)  # a little slack for the header line


def test_chunk_profile_on_empty_text_returns_no_chunks() -> None:
    assert chunk_profile("   \n\n  ") == []


def test_build_profile_index_embeds_every_chunk() -> None:
    embedder = StubEmbedder()
    index = build_profile_index(embedder, PROFILE)
    assert isinstance(index, ProfileIndex)
    assert len(index.chunks) == len(index.vectors)
    assert len(index.chunks) > 0


def test_retrieve_context_prefers_the_most_relevant_chunk() -> None:
    embedder = StubEmbedder()
    index = build_profile_index(embedder, PROFILE)

    context = retrieve_context(index, embedder, "LangGraph agentic workflows", k=1)

    assert "LangGraph" in context
    assert "Preferences" not in context


def test_retrieve_context_on_empty_index_returns_empty_string() -> None:
    embedder = StubEmbedder()
    index = build_profile_index(embedder, "")
    assert retrieve_context(index, embedder, "anything", k=4) == ""
