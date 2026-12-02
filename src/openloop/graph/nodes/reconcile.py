"""Fold this run's messages into the tracker: upsert applications, advance stages,
record what changed for the brief, and mark everything seen.

Messages are processed in chronological order across inbound and outbound together.
That ordering is what makes "clear awaiting_my_reply when an outbound message is
newer" and "last_inbound_at is the latest inbound" correct with a plain overwrite - by
construction, nothing processed later in the loop is older than what came before it.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from openloop.domain.enums import CATEGORY_TO_STAGE
from openloop.domain.models import (
    Application,
    EmailMessage,
    StageChange,
    TriagedMessage,
    TriageResult,
)
from openloop.graph.state import Deps, GraphNode, GraphState


def make_reconcile_node(deps: Deps) -> GraphNode:
    def reconcile(state: GraphState) -> dict[str, Any]:
        outbound = [m for m in state["raw_messages"] if m.is_outbound]
        all_thread_ids = {tm.message.thread_id for tm in state["triaged"]} | {
            m.thread_id for m in outbound
        }

        # Seed thread -> application_key from history, so an outbound message on a
        # thread whose inbound side was triaged in an earlier run still finds its
        # application instead of being silently dropped.
        thread_to_key: dict[str, str] = {}
        for existing in deps.repo.list_all():
            for thread_id in existing.thread_ids:
                if thread_id in all_thread_ids:
                    thread_to_key[thread_id] = existing.key

        apps: dict[str, Application] = {}
        new_applications: list[str] = []
        stage_changes: list[StageChange] = []
        touched: set[str] = set()

        def get_or_create(key: str, first_seen_at: datetime) -> Application:
            if key not in apps:
                existing = deps.repo.get(key)
                if existing is None:
                    apps[key] = Application(key=key, first_seen_at=first_seen_at)
                    new_applications.append(key)
                else:
                    apps[key] = existing
            return apps[key]

        events: list[tuple[datetime, EmailMessage, TriageResult | None]] = [
            (tm.message.received_at, tm.message, tm.triage) for tm in state["triaged"]
        ] + [(m.received_at, m, None) for m in outbound]
        events.sort(key=lambda event: event[0])

        for received_at, message, triage in events:
            thread_id = message.thread_id
            if triage is not None:
                deps.repo.mark_seen(message.id, thread_id, triage.category)
                if not triage.category.is_pipeline_event:
                    continue  # irrelevant: dropped, no application is touched

                key = thread_to_key.get(thread_id)
                if key is None:
                    key = TriagedMessage(message=message, triage=triage).application_key
                    thread_to_key[thread_id] = key

                app = get_or_create(key, received_at)
                touched.add(key)
                app.thread_ids.add(thread_id)
                if triage.company:
                    app.company = triage.company
                if triage.role and not app.role:
                    app.role = triage.role
                if triage.deadline:
                    app.deadline = triage.deadline
                app.last_inbound_at = received_at
                app.last_contact_address = message.sender
                app.last_inbound_message_id = message.id
                app.awaiting_my_reply = triage.requires_reply

                new_stage = CATEGORY_TO_STAGE[triage.category]
                if new_stage.rank > app.stage.rank:
                    stage_changes.append(
                        StageChange(application_key=key, from_stage=app.stage, to_stage=new_stage)
                    )
                    app.stage = new_stage
            else:
                # Outbound. With no application on record for this thread yet, there's
                # nothing to attribute it to.
                key = thread_to_key.get(thread_id)
                if key is None:
                    continue
                app = get_or_create(key, received_at)
                touched.add(key)
                app.last_outbound_at = received_at
                # This message is, by the sort above, newer than anything inbound
                # processed so far for this application - the ball is back in their court.
                app.awaiting_my_reply = False
                deps.repo.mark_seen(message.id, thread_id, None)

        for key in touched:
            deps.repo.upsert(apps[key])

        return {
            "applications_touched": sorted(touched),
            "new_applications": new_applications,
            "stage_changes": stage_changes,
        }

    return reconcile
