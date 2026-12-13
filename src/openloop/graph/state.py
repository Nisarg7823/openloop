"""The run's state, and the clients/config every node needs.

``Deps`` is passed once at build time, not threaded through state: a mail provider, an
LLM client, and a repository are tools, not data, and LangGraph state must stay
serializable for the checkpointer. Keeping them out of ``GraphState`` is what makes that
true.
"""

from __future__ import annotations

import operator
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Protocol, TypedDict

from openloop.config import Settings
from openloop.domain.models import (
    DailyBrief,
    Draft,
    EmailMessage,
    ExecutionResult,
    OpenLoop,
    PlannedAction,
    ReviewDecision,
    StageChange,
    TriagedMessage,
)
from openloop.providers.llm.base import LLMClient
from openloop.providers.mail.base import MailProvider
from openloop.providers.sheets.base import SheetsProvider
from openloop.store.repository import TrackerRepository


class GraphState(TypedDict):
    run_id: str
    now: datetime
    since: datetime
    # True for `openloop outreach`: skip ingest/triage/reconcile entirely (no mail
    # check, no triage LLM calls) and only act on cold-outreach-ready loops - for
    # drafting outreach to contacts just added to the sheet, without re-checking mail.
    outreach_only: bool
    raw_messages: list[EmailMessage]
    triaged: list[TriagedMessage]
    applications_touched: list[str]
    new_applications: list[str]
    stage_changes: list[StageChange]
    open_loops: list[OpenLoop]
    planned_actions: list[PlannedAction]
    drafts: list[Draft]
    decisions: dict[str, ReviewDecision]
    executed: list[ExecutionResult]
    brief: DailyBrief | None
    # Nodes accumulate rather than overwrite: one malformed message or one failed send
    # must not erase an earlier node's errors.
    errors: Annotated[list[str], operator.add]


@dataclass(frozen=True)
class Deps:
    mail: MailProvider
    llm: LLMClient
    repo: TrackerRepository
    settings: Settings
    # None by default: every existing call site that builds Deps without a sheets
    # provider keeps working unchanged, and sync_discovered is a no-op without one.
    sheets: SheetsProvider | None = None


def init_state(run_id: str, now: datetime, *, outreach_only: bool = False) -> GraphState:
    """The empty state a fresh run starts from. Shared by the CLI and the API so
    neither hand-builds the TypedDict (and risks drifting out of sync with it).
    """
    return {
        "run_id": run_id,
        "now": now,
        "since": now,
        "outreach_only": outreach_only,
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


class GraphNode(Protocol):
    """A node's callable shape, as a Protocol rather than a ``Callable[...]`` alias.

    LangGraph's ``add_node`` overloads are typed against its own ``_Node`` Protocol;
    mypy's overload resolution matches a Protocol like this one, but not a bare
    ``Callable[[GraphState], dict[str, Any]]`` alias, against those overloads.
    """

    def __call__(self, state: GraphState) -> dict[str, Any]: ...
