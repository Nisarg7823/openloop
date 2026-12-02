"""The local web dashboard: one page to review drafts, see pipeline status, and
trigger a run - built on exactly the same Deps/build_graph/repository the CLI uses.

No business logic lives here. Every route is thin orchestration over
openloop.bootstrap, openloop.reporting, and the graph itself.
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command

from openloop.bootstrap import build_deps, init_state
from openloop.graph.builder import build_graph
from openloop.graph.checkpointer import sqlite_checkpointer
from openloop.graph.state import Deps
from openloop.reporting import build_status_rows

app = FastAPI(title="openloop")
_TEMPLATES_DIR = Path(__file__).parent / "templates"
templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))

_VERDICT_CHOICES = ("approve", "edit", "reject", "defer")


def _dashboard_context(deps: Deps) -> dict[str, Any]:
    now = datetime.now(UTC)
    run_id = deps.repo.unfinished_run_id()

    drafts: list[dict[str, Any]] = []
    if run_id is not None:
        with sqlite_checkpointer(deps.settings.checkpoint_path) as checkpointer:
            graph = build_graph(deps, checkpointer)
            config: RunnableConfig = {"configurable": {"thread_id": run_id}}
            snapshot = graph.get_state(config)
            if snapshot.interrupts:
                drafts = list(snapshot.interrupts[0].value)

    rows = build_status_rows(deps, now)
    brief = deps.repo.latest_brief()
    return {"run_paused": run_id is not None, "drafts": drafts, "rows": rows, "brief": brief}


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request) -> HTMLResponse:
    deps = build_deps()
    return templates.TemplateResponse(request, "dashboard.html", _dashboard_context(deps))


@app.post("/run")
def run_now() -> RedirectResponse:
    deps = build_deps()
    if deps.repo.unfinished_run_id() is not None:
        # A run is already paused for review - never start a competing one.
        return RedirectResponse("/", status_code=303)

    run_id = f"run-{int(time.time())}-{uuid.uuid4().hex[:8]}"
    now = datetime.now(UTC)
    with sqlite_checkpointer(deps.settings.checkpoint_path) as checkpointer:
        graph = build_graph(deps, checkpointer)
        config: RunnableConfig = {"configurable": {"thread_id": run_id}}
        graph.invoke(init_state(run_id, now), config)

    return RedirectResponse("/", status_code=303)


@app.post("/review")
async def submit_review(request: Request) -> RedirectResponse:
    deps = build_deps()
    run_id = deps.repo.unfinished_run_id()
    if run_id is None:
        # Nothing paused - a stale or direct POST. Nothing to do.
        return RedirectResponse("/", status_code=303)

    with sqlite_checkpointer(deps.settings.checkpoint_path) as checkpointer:
        graph = build_graph(deps, checkpointer)
        config: RunnableConfig = {"configurable": {"thread_id": run_id}}
        snapshot = graph.get_state(config)
        if not snapshot.interrupts:
            # Already resolved (e.g. a resubmitted form) - nothing to do.
            return RedirectResponse("/", status_code=303)

        payload = snapshot.interrupts[0].value
        form = await request.form()

        responses: dict[str, Any] = {}
        for entry in payload:
            action_id = entry["action_id"]
            verdict = form.get(f"verdict__{action_id}")
            if verdict not in _VERDICT_CHOICES:
                # Missing or malformed field - missing approval is never approval.
                verdict = "defer"
            decision: dict[str, Any] = {"verdict": verdict}
            if verdict == "edit":
                decision["edited_body"] = form.get(f"edited_body__{action_id}", entry["body"])
            responses[action_id] = decision

        graph.invoke(Command(resume=responses), config)

    return RedirectResponse("/", status_code=303)
