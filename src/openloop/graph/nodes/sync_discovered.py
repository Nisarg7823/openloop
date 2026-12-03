"""Turn Job Search Tracker sheet rows into database state. The *only* place a sheet
row becomes a tracked ``Application`` - ``discover`` itself never touches the
database, which keeps it credential-free for testing and keeps one place responsible
for syncing sheet state into the tracker.
"""

from __future__ import annotations

from typing import Any

from openloop.domain.enums import Stage
from openloop.domain.models import Application, slugify
from openloop.graph.state import Deps, GraphNode, GraphState


def make_sync_discovered_node(deps: Deps) -> GraphNode:
    def sync_discovered(state: GraphState) -> dict[str, Any]:
        if deps.sheets is None:
            return {}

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

            if row.contact_email and row.contact_email != app.last_contact_address:
                app.last_contact_address = row.contact_email
                deps.repo.upsert(app)

            if app.last_outbound_at is not None and row.status != "sent":
                deps.sheets.update_status(link=row.link, status="sent")

        return {}

    return sync_discovered
