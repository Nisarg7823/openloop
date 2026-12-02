from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from openloop import config
from openloop.config import Settings, get_settings


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # A developer's own shell exports must not leak into these assertions, and a cached
    # Settings built under a patched env must not leak into later tests.
    for key in list(os.environ):
        if key.startswith("OPENLOOP_"):
            monkeypatch.delenv(key)
    yield
    config._settings = None


def _settings() -> Settings:
    return Settings(_env_file=None)


def test_defaults_are_the_safe_ones() -> None:
    s = _settings()
    assert s.dry_run is True
    assert s.guardrails.require_approval is True
    assert s.llm.provider == "stub"
    assert s.mail.provider == "fixture"


def test_nested_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENLOOP_CADENCE__NUDGE_AFTER_DAYS", "3")
    monkeypatch.setenv("OPENLOOP_GUARDRAILS__MAX_OUTBOUND_PER_RUN", "1")
    s = _settings()
    assert s.cadence.nudge_after_days == 3
    assert s.guardrails.max_outbound_per_run == 1


def test_tuple_settings_accept_json(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENLOOP_GUARDRAILS__BLOCKED_DOMAINS", '["example.com"]')
    assert _settings().guardrails.blocked_domains == ("example.com",)


@pytest.mark.parametrize(
    ("provider", "expected"),
    [("stub", "stub"), ("anthropic", "claude-haiku-5-5"), ("openai", "gpt-4o-mini")],
)
def test_model_defaults_follow_provider(
    monkeypatch: pytest.MonkeyPatch, provider: str, expected: str
) -> None:
    monkeypatch.setenv("OPENLOOP_LLM__PROVIDER", provider)
    assert _settings().llm.resolved_model == expected


def test_explicit_model_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENLOOP_LLM__PROVIDER", "anthropic")
    monkeypatch.setenv("OPENLOOP_LLM__MODEL", "claude-sonnet-5-5")
    assert _settings().llm.resolved_model == "claude-sonnet-5-5"


def test_temperature_unset_by_default() -> None:
    assert _settings().llm.temperature is None
    assert _settings().llm.effort == "low"


def test_get_settings_caches_until_reload(monkeypatch: pytest.MonkeyPatch) -> None:
    first = get_settings(reload=True)
    assert get_settings() is first
    monkeypatch.setenv("OPENLOOP_DRY_RUN", "false")
    assert get_settings() is first
    assert get_settings(reload=True).dry_run is False


def test_get_settings_loads_env_file_vars_into_the_process_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A var in .env that isn't OPENLOOP_-prefixed - an API key an SDK reads directly
    from os.environ, like ANTHROPIC_API_KEY - must still reach the real process
    environment. pydantic-settings' own env_file loading only populates its own
    model's fields; it never touches os.environ, so a third-party SDK would otherwise
    never see a key that only exists in .env.
    """
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("SOME_THIRD_PARTY_API_KEY=secret-value-123\n")
    monkeypatch.delenv("SOME_THIRD_PARTY_API_KEY", raising=False)

    get_settings(reload=True)

    assert os.environ.get("SOME_THIRD_PARTY_API_KEY") == "secret-value-123"
