"""The local web dashboard: one page to review drafts, see pipeline status, and
trigger a run - built on exactly the same Deps/build_graph/repository the CLI uses.

No business logic lives here. Every route is thin orchestration over
openloop.bootstrap, openloop.reporting, and the graph itself.
"""

from __future__ import annotations

import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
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

# Guards the check-then-act window between "is a run paused?" and "resume/start it" in
# both routes below. Without it, two concurrent requests (a double-click, two open
# tabs) can both see the same pending review and both resume it - executing every
# approved draft twice. A single process-wide lock is enough for a single-user local
# server; there is exactly one of these processes.
_run_lock = threading.Lock()

# This is a local, single-user tool with no accounts - but a browser tab on any other
# site can still submit a cross-origin POST to localhost (DNS rebinding, or just a
# stray <form>) and trigger a real send. Restrict to the loopback hosts fastapi serves
# on by default.
_ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost"})


@app.middleware("http")
async def _restrict_to_loopback(request: Request, call_next: Any) -> Any:
    host = request.url.hostname
    if host not in _ALLOWED_HOSTS:
        return PlainTextResponse("Forbidden host", status_code=400)
    if request.method == "POST":
        origin = request.headers.get("origin") or request.headers.get("referer")
        if origin is not None:
            from urllib.parse import urlparse

            if urlparse(origin).hostname not in _ALLOWED_HOSTS:
                return PlainTextResponse("Forbidden origin", status_code=403)
    return await call_next(request)


def _pending_drafts(deps: Deps, run_id: str) -> list[dict[str, Any]]:
    """The drafts actually awaiting review for ``run_id``, or ``[]`` if it has no
    pending interrupt - either it already resolved, or it never reached review (a
    provider error mid-run, say). Checking this instead of just "is run_id unfinished"
    is what keeps the dashboard from getting stuck showing "awaiting review" forever
    with nothing to review and no way forward.
    """
    with sqlite_checkpointer(deps.settings.checkpoint_path) as checkpointer:
        graph = build_graph(deps, checkpointer)
        config: RunnableConfig = {"configurable": {"thread_id": run_id}}
        snapshot = graph.get_state(config)
        if snapshot.interrupts:
            return list(snapshot.interrupts[0].value)
    return []


def _dashboard_context(deps: Deps) -> dict[str, Any]:
    now = datetime.now(UTC)
    run_id = deps.repo.unfinished_run_id()
    drafts = _pending_drafts(deps, run_id) if run_id is not None else []
    rows = build_status_rows(deps, now)
    brief = deps.repo.latest_brief()
    return {"run_paused": bool(drafts), "drafts": drafts, "rows": rows, "brief": brief}


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request) -> HTMLResponse:
    deps = build_deps()
    return templates.TemplateResponse(request, "dashboard.html", _dashboard_context(deps))


@app.post("/run")
def run_now() -> RedirectResponse:
    deps = build_deps()
    with _run_lock:
        existing = deps.repo.unfinished_run_id()
        if existing is not None and _pending_drafts(deps, existing):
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
    # Read the body before taking the lock - request.form() is the only part of this
    # route that must stay async, and the lock below only needs to guard the
    # synchronous check-then-resume section.
    form = await request.form()
    deps = build_deps()

    with _run_lock:
        run_id = deps.repo.unfinished_run_id()
        drafts = _pending_drafts(deps, run_id) if run_id is not None else []
        if not drafts:
            # Nothing paused, or a second concurrent submit arrived after the first
            # already resumed it - nothing left to do.
            return RedirectResponse("/", status_code=303)
        assert run_id is not None  # drafts is only non-empty when run_id is set

        with sqlite_checkpointer(deps.settings.checkpoint_path) as checkpointer:
            graph = build_graph(deps, checkpointer)
            config: RunnableConfig = {"configurable": {"thread_id": run_id}}

            responses: dict[str, Any] = {}
            for entry in drafts:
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
