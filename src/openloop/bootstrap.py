"""Builds a ``Deps`` from settings. Shared by the CLI and the API so neither
duplicates provider wiring - one place decides what "the current configuration"
means.
"""

from __future__ import annotations

from openloop.config import Settings, get_settings
from openloop.graph.state import Deps
from openloop.providers.llm import build_llm_client
from openloop.providers.mail import build_mail_provider
from openloop.providers.sheets import build_sheets_provider
from openloop.store.repository import TrackerRepository


def build_deps(settings: Settings | None = None) -> Deps:
    settings = settings or get_settings(reload=True)
    repo = TrackerRepository.from_url(settings.database_url)
    mail = build_mail_provider(settings)
    llm = build_llm_client(settings)
    sheets = build_sheets_provider(settings)
    return Deps(mail=mail, llm=llm, repo=repo, settings=settings, sheets=sheets)
