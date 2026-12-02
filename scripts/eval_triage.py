#!/usr/bin/env python
"""Compare the stub's keyword rules against a real model on the fixture inbox.

The stub is a baseline, not a mock: this script is how you find out whether paying
for a real model actually buys better triage on your own mail, or whether the keyword
rules were good enough all along. Prints a per-message agreement table plus company
and role extraction, and an overall agreement rate.

Usage:
    OPENLOOP_LLM__PROVIDER=anthropic ANTHROPIC_API_KEY=... python scripts/eval_triage.py

Needs a real provider configured (anthropic or openai) - running it against the stub
itself would just compare the stub with itself.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from openloop.config import get_settings  # noqa: E402
from openloop.domain.models import EmailMessage, TriageResult  # noqa: E402
from openloop.providers.llm import build_llm_client  # noqa: E402
from openloop.providers.llm.base import LLMClient  # noqa: E402
from openloop.providers.llm.stub import StubLLM  # noqa: E402
from openloop.providers.mail.fixture import FixtureMailProvider  # noqa: E402

_EPOCH = datetime(2000, 1, 1, tzinfo=UTC)


def _inbound_fixture_messages() -> list[EmailMessage]:
    settings = get_settings(reload=True)
    mail = FixtureMailProvider(settings.mail.fixture_path)
    messages = mail.fetch(_EPOCH, 1000)
    return [m for m in messages if not m.is_outbound]


def _run(client: LLMClient, messages: list[EmailMessage]) -> dict[str, TriageResult]:
    return {m.id: client.triage(m) for m in messages}


def main() -> int:
    settings = get_settings(reload=True)
    if settings.llm.provider == "stub":
        print(
            "OPENLOOP_LLM__PROVIDER is 'stub' - set it to 'anthropic' or 'openai' "
            "(with the matching API key) to compare against a real model."
        )
        return 1

    messages = _inbound_fixture_messages()
    stub_results = _run(StubLLM(), messages)
    real = build_llm_client(settings)
    real_results = _run(real, messages)

    label = f"real ({settings.llm.resolved_model})"
    print(f"{'message':<16} {'stub category':<20} {label:<32} {'match':<6} company (stub -> real)")
    print("-" * 110)

    agree = 0
    for message in messages:
        stub_triage = stub_results[message.id]
        real_triage = real_results[message.id]
        matched = stub_triage.category == real_triage.category
        agree += matched
        marker = "yes" if matched else "no"
        print(
            f"{message.id:<16} {stub_triage.category.value:<20} "
            f"{real_triage.category.value:<32} {marker:<6} "
            f"{stub_triage.company} -> {real_triage.company}"
        )

    total = len(messages)
    rate = agree / total if total else 0.0
    print("-" * 110)
    print(f"Category agreement: {agree}/{total} ({rate:.0%})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
