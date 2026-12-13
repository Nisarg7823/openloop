"""Runtime configuration.

Every tunable is env-overridable (``OPENLOOP_*``, nested groups via ``__``) so the same
image runs on fixtures in CI and on a real mailbox in production with no code change.
The defaults are the safe ones: a fresh clone cannot send mail or spend tokens.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

LLMProvider = Literal["stub", "openai", "anthropic"]
Effort = Literal["low", "medium", "high"]

# Cheapest model per provider that handles a fixed-schema classification and a
# sub-150-word draft. Bigger models buy little here: every draft is human-reviewed and
# low-confidence triage already routes to a person.
DEFAULT_MODELS: dict[LLMProvider, str] = {
    "stub": "stub",
    "openai": "gpt-4o-mini",
    "anthropic": "claude-haiku-5-5",
}


class CadenceSettings(BaseModel):
    """How patient the agent is.

    These numbers are the agent's entire personality: how long before it nudges, how
    many times, and when it gives up. That is a product decision, so it is config.
    """

    reply_owed_after_days: float = 2.0
    nudge_after_days: float = 7.0
    second_nudge_after_days: float = 14.0
    ghost_after_days: float = 28.0
    max_follow_ups: int = Field(default=2, ge=0)
    min_days_between_follow_ups: float = 5.0
    deadline_warning_hours: float = 48.0


class GuardrailSettings(BaseModel):
    """Limits on what the agent may do to the outside world, regardless of what it plans."""

    require_approval: bool = True
    # A runaway agent that mails forty companies in one morning is worse than one
    # that mails five.
    max_outbound_per_run: int = Field(default=5, ge=0)
    blocked_domains: tuple[str, ...] = (
        "noreply.linkedin.com",
        "indeed.com",
        "no-reply.greenhouse.io",
    )
    blocked_address_fragments: tuple[str, ...] = (
        "noreply",
        "no-reply",
        "donotreply",
        "do-not-reply",
        "mailer-daemon",
    )
    min_triage_confidence: float = Field(default=0.55, ge=0.0, le=1.0)


class LLMSettings(BaseModel):
    provider: LLMProvider = "stub"
    # None means "the cheap default for this provider", so switching provider alone
    # never pairs an OpenAI model name with the Anthropic client.
    model: str | None = None
    # Left unset by default: current Claude models reject sampling parameters outright.
    temperature: float | None = None
    # Reasoning effort for models that support it. Triage and short drafts do not
    # benefit from deep reasoning, and reasoning tokens bill as output.
    effort: Effort | None = "low"
    max_retries: int = Field(default=2, ge=0)

    @property
    def resolved_model(self) -> str:
        return self.model or DEFAULT_MODELS[self.provider]


class MailSettings(BaseModel):
    provider: Literal["fixture", "gmail"] = "fixture"
    fixture_path: Path = Path("fixtures/inbox.json")
    credentials_path: Path = Path(".secrets/credentials.json")
    token_path: Path = Path(".secrets/token.json")
    query: str = "in:anywhere -in:chats"
    max_messages: int = Field(default=50, ge=1)


class JobSearchSettings(BaseModel):
    """Structured criteria and provider wiring for ``openloop discover``.

    Kept in sync with the free-form candidate profile markdown by hand - see
    docs/job-discovery.md.
    """

    jobs_provider: Literal["fixture", "firecrawl"] = "fixture"
    sheets_provider: Literal["fixture", "google", "database"] = "fixture"
    fixture_postings_path: Path = Path("fixtures/job_postings.json")
    profile_path: Path = Path("candidate-profile.md")
    spreadsheet_id: str = ""
    sheet_tab_name: str = "Job Search Tracker"
    target_roles: tuple[str, ...] = ()
    target_locations: tuple[str, ...] = ()
    target_companies: tuple[str, ...] = ()
    avoid_companies: tuple[str, ...] = ()
    grad_year_min: int | None = None
    grad_year_max: int | None = None
    # Firecrawl calls cost money per search and scrape; unbounded isn't the right
    # default any more than GuardrailSettings.max_outbound_per_run was.
    max_new_rows_per_run: int = Field(default=20, ge=0)
    # RAG over the candidate profile for judge_fit: stub is free/offline/deterministic
    # (what every test runs against). sentence-transformers needs the 'rag' extra -
    # it runs locally, no API key, unlike every other real provider here.
    embedding_provider: Literal["stub", "sentence-transformers"] = "stub"
    profile_chunk_chars: int = Field(default=500, ge=100)
    retrieval_top_k: int = Field(default=4, ge=1)


class AuthSettings(BaseModel):
    """Login for the dashboard. An empty password means no login is required -
    the safe default for a tool that only ever runs on your own machine. Set a
    password the moment the dashboard is reachable from anywhere else.
    """

    username: str = ""
    password: str = ""
    # Signs session cookies. Generated once on first login and written back to
    # .env (see api/app.py) so sessions survive a restart - never set this by hand.
    secret_key: str = ""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="OPENLOOP_",
        env_nested_delimiter="__",
        env_file=".env",
        extra="ignore",
    )

    candidate_name: str = "Your Name"
    candidate_email: str = ""
    # Two or three lines the drafting node draws on. The model is told never to invent
    # facts about the candidate, so anything worth mentioning has to be here.
    candidate_pitch: str = ""

    database_url: str = "sqlite:///./openloop.db"
    checkpoint_path: Path = Path("openloop-checkpoints.sqlite")
    dry_run: bool = True

    cadence: CadenceSettings = Field(default_factory=CadenceSettings)
    guardrails: GuardrailSettings = Field(default_factory=GuardrailSettings)
    llm: LLMSettings = Field(default_factory=LLMSettings)
    mail: MailSettings = Field(default_factory=MailSettings)
    job_search: JobSearchSettings = Field(default_factory=JobSearchSettings)
    auth: AuthSettings = Field(default_factory=AuthSettings)


_settings: Settings | None = None


def get_settings(reload: bool = False) -> Settings:
    """Process-wide settings, read once. ``reload=True`` re-reads env and ``.env``."""
    global _settings
    if _settings is None or reload:
        _settings = Settings()
    return _settings
