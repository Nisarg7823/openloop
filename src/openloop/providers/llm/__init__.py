from __future__ import annotations

from openloop.config import Settings
from openloop.providers.llm.base import LLMClient, LLMError
from openloop.providers.llm.stub import StubLLM

__all__ = ["LLMClient", "LLMError", "build_llm_client"]


def build_llm_client(settings: Settings) -> LLMClient:
    if settings.llm.provider == "stub":
        return StubLLM()
    if settings.llm.provider in ("openai", "anthropic"):
        # Deferred: constructing this needs langchain_openai or langchain_anthropic,
        # whichever extra matches the configured provider, neither of which the
        # stub-only default install requires.
        from openloop.providers.llm.langchain_client import LangChainLLM

        return LangChainLLM(settings.llm)
    raise LLMError(f"unknown llm provider: {settings.llm.provider!r}")
