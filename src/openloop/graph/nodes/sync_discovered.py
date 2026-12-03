"""Turn Job Search Tracker sheet rows into database state. The *only* place a sheet
row becomes a tracked ``Application`` - ``discover`` itself never touches the
database, which keeps it credential-free for testing and keeps one place responsible
for syncing sheet state into the tracker.
"""

from __future__ import annotations

from typing import Any

from openloop.domain.enums import ActionKind, Disposition, Stage
from openloop.domain.models import Application, slugify
from openloop.graph.state import Deps, GraphNode, GraphState
from openloop.providers.sheets.base import SheetsError


def make_sync_discovered_node(deps: Deps) -> GraphNode:
    def sync_discovered(state: GraphState) -> dict[str, Any]:
        if deps.sheets is None:
            return {}

        try:
            return _sync(deps, state)
        except SheetsError as exc:
            # A human edits this sheet by hand; a bad tab name or a transient API
            # error here must never block the mail check that follows.
            return {"errors": [f"sync_discovered: {exc}"]}

    return sync_discovered


def _sync(deps: Deps, state: GraphState) -> dict[str, Any]:
    assert deps.sheets is not None  # caller checks this before calling _sync
    for row in deps.sheets.list_rows():
        key = f"co:{slugify(row.company)}"
        app = deps.repo.get(key)
        if app is None:
            app = Application(
                key=key,
                company=row.company,
                role=row.role,
                stage=Stage.DISCOVERED,
                source="job-search",
                first_seen_at=state["now"],
            )
            deps.repo.upsert(app)

        # Only pick up a contact from the sheet for an application this flow owns,
        # and only before it has one of its own - once reconcile records a reply's
        # address, or a later run already copied the sheet's, this never touches it
        # again, so the sheet can't fight reconcile over who the contact is.
        if app.source == "job-search" and not app.last_contact_address and row.contact_email:
            app.last_contact_address = row.contact_email
            deps.repo.upsert(app)

        # Only report "sent" once a real send happened - a dry-run draft also sets
        # last_outbound_at, so the audit log (not that flag) is what tells them
        # apart - and only while the row is still "new", so a human's own status
        # edit (e.g. "interviewing") is never clobbered.
        if (
            row.status == "new"
            and deps.repo.latest_disposition(app.key, ActionKind.DRAFT_OUTREACH) is Disposition.SENT
        ):
            deps.sheets.update_status(link=row.link, status="sent")

    return {}
