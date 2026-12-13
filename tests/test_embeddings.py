from __future__ import annotations

import subprocess
import sys

from openloop.config import Settings
from openloop.providers.embeddings import build_embedder
from openloop.providers.embeddings.base import Embedder
from openloop.providers.embeddings.stub import StubEmbedder


def test_stub_embedder_satisfies_protocol() -> None:
    assert isinstance(StubEmbedder(), Embedder)


def test_stub_embedder_is_deterministic() -> None:
    embedder = StubEmbedder()
    assert embedder.embed(["backend engineer remote"]) == embedder.embed(
        ["backend engineer remote"]
    )


def test_stub_embedder_gives_identical_text_cosine_similarity_of_one() -> None:
    embedder = StubEmbedder()
    (vec,) = embedder.embed(["backend engineer remote role"])
    norm_sq = sum(v * v for v in vec)
    assert abs(norm_sq - 1.0) < 1e-6  # the stub returns unit-normalized vectors


def test_stub_embedder_shared_words_score_higher_than_unrelated_text() -> None:
    embedder = StubEmbedder()
    query, related, unrelated = embedder.embed(
        [
            "backend engineer remote role",
            "backend engineer position fully remote",
            "marketing manager in-office downtown",
        ]
    )

    def cosine(a: list[float], b: list[float]) -> float:
        return sum(x * y for x, y in zip(a, b, strict=False))

    assert cosine(query, related) > cosine(query, unrelated)


def test_build_embedder_defaults_to_stub() -> None:
    settings = Settings(_env_file=None)
    assert isinstance(build_embedder(settings), StubEmbedder)


def test_import_embeddings_package_succeeds_without_rag_extra() -> None:
    # A clean subprocess, not just "the module is already imported here", proves the
    # import graph itself has no eager sentence-transformers/torch dependency.
    result = subprocess.run(
        [sys.executable, "-I", "-c", "import openloop.providers.embeddings; print('ok')"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "ok" in result.stdout
