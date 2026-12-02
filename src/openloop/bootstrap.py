"""Shared construction helpers for anything that drives the graph: the CLI and the
web dashboard both call these instead of duplicating how a Deps or a fresh GraphState
gets built.
"""

from __future__ import annotations

from datetime import datetime

from openloop.config import Settings, get_settings
from openloop.graph.state import Deps, GraphState
from openloop.providers.llm import build_llm_client
from openloop.providers.mail import build_mail_provider
from openloop.store.repository import TrackerRepository


def build_deps(settings: Settings | None = None) -> Deps:
    settings = settings or get_settings(reload=True)
    repo = TrackerRepository.from_url(settings.database_url)
    mail = build_mail_provider(settings)
    llm = build_llm_client(settings)
    return Deps(mail=mail, llm=llm, repo=repo, settings=settings)


def init_state(run_id: str, now: datetime) -> GraphState:
    return {
        "run_id": run_id,
        "now": now,
        "since": now,
        "raw_messages": [],
        "triaged": [],
        "applications_touched": [],
        "new_applications": [],
        "stage_changes": [],
        "open_loops": [],
        "planned_actions": [],
        "drafts": [],
        "decisions": {},
        "executed": [],
        "brief": None,
        "errors": [],
    }
