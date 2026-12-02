"""Fetch mail since the last finished run, dropping ids already in the ledger."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from openloop.graph.state import Deps, GraphNode, GraphState

# A watermark-free first run has to start somewhere. 30 days is generous enough to pick
# up an application made shortly before the agent was set up, without re-triaging a
# whole mailbox's history.
_DEFAULT_LOOKBACK_DAYS = 30


def make_ingest_node(deps: Deps) -> GraphNode:
    def ingest(state: GraphState) -> dict[str, Any]:
        now = state["now"]
        # Recorded immediately, not just on finish: a run that pauses at review and is
        # never resumed still needs a row for `openloop review` (and `status`) to find.
        deps.repo.start_run(state["run_id"], now)
        last_run = deps.repo.last_run_at()
        since = last_run if last_run is not None else now - timedelta(days=_DEFAULT_LOOKBACK_DAYS)

        fetched = deps.mail.fetch(since, deps.settings.mail.max_messages)
        unseen = deps.repo.unseen_ids([m.id for m in fetched])
        # Outbound messages are kept even once "seen" - they're how last_outbound_at
        # gets set in reconcile, every run that still finds them in the fetch window.
        messages = [m for m in fetched if m.is_outbound or m.id in unseen]

        return {"since": since, "raw_messages": messages}

    return ingest
