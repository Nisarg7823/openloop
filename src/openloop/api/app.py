"""The dashboard's backend. Thin HTTP wrapper over the same core the CLI uses -
every endpoint reuses ``bootstrap.build_deps``, the graph, and the policy layer
unchanged. No endpoint renders anything; that's the frontend's job, same way
rendering is ``cli.py``'s job and only its job for the terminal.
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import Depends, FastAPI, HTTPException
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command

from openloop.api.schemas import (
    JobSearchEntryUpdate,
    ResumeRequest,
    RunRequest,
    RunResult,
)
from openloop.bootstrap import build_deps
from openloop.discover import DiscoverDeps, DiscoverSummary, run_discover
from openloop.domain.models import JobSearchRow
from openloop.graph.builder import build_graph
from openloop.graph.checkpointer import sqlite_checkpointer
from openloop.graph.state import Deps, init_state
from openloop.overview import ApplicationOverview, applications_overview
from openloop.providers.embeddings import build_embedder
from openloop.providers.embeddings.base import EmbeddingError
from openloop.providers.jobs import build_jobs_provider
from openloop.providers.jobs.base import JobSearchError
from openloop.providers.llm import build_llm_client
from openloop.providers.llm.base import LLMError
from openloop.providers.sheets import build_sheets_provider
from openloop.providers.sheets.base import SheetsError

app = FastAPI(title="OpenLoop API")


def get_deps() -> Deps:
    return build_deps()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/applications", response_model=list[ApplicationOverview])
def list_applications(deps: Deps = Depends(get_deps)) -> list[ApplicationOverview]:
    return applications_overview(deps, datetime.now(UTC))


@app.get("/brief/latest")
def latest_brief(deps: Deps = Depends(get_deps)) -> dict[str, str]:
    text = deps.repo.latest_brief()
    if text is None:
        raise HTTPException(404, "no finished run yet")
    return {"text": text}


@app.get("/log")
def recent_log(limit: int = 20, deps: Deps = Depends(get_deps)) -> list[dict[str, Any]]:
    return [
        {
            "action_id": r.action_id,
            "run_id": r.run_id,
            "application_key": r.application_key,
            "kind": r.kind.value,
            "verdict": r.verdict.value if r.verdict else None,
            "disposition": r.disposition.value if r.disposition else None,
            "created_at": r.created_at.isoformat(),
            "detail": r.detail,
        }
        for r in deps.repo.recent_actions(limit=limit)
    ]


@app.get("/job-search-entries", response_model=list[JobSearchRow])
def list_job_search_entries(deps: Deps = Depends(get_deps)) -> list[JobSearchRow]:
    if deps.sheets is None:
        return []
    return deps.sheets.list_rows()


@app.patch("/job-search-entries/{link:path}")
def update_job_search_entry(
    link: str, payload: JobSearchEntryUpdate, deps: Deps = Depends(get_deps)
) -> dict[str, str]:
    # Editing through the API only makes sense when the dashboard's own database
    # table is the sheet - a fixture or a real Google Sheet has its own place to
    # edit this (the JSON file, the sheet cell).
    if deps.settings.job_search.sheets_provider != "database":
        raise HTTPException(
            400,
            "editing a job search entry through the API needs "
            "OPENLOOP_JOB_SEARCH__SHEETS_PROVIDER=database",
        )
    if payload.contact_email is not None:
        deps.repo.update_job_search_contact(link, payload.contact_email)
    if payload.status is not None:
        deps.repo.update_job_search_status(link, payload.status)
    return {"link": link}


@app.post("/discover", response_model=DiscoverSummary)
def discover(deps: Deps = Depends(get_deps)) -> DiscoverSummary:
    settings = deps.settings
    profile_path = settings.job_search.profile_path
    if not profile_path.is_file():
        raise HTTPException(400, f"no candidate profile at {profile_path}")

    try:
        discover_deps = DiscoverDeps(
            jobs=build_jobs_provider(settings),
            sheets=build_sheets_provider(settings),
            llm=build_llm_client(settings),
            settings=settings,
            embedder=build_embedder(settings),
        )
        return run_discover(discover_deps, profile_path.read_text(), datetime.now(UTC))
    except (JobSearchError, SheetsError, LLMError, EmbeddingError) as exc:
        # A provider failure (missing key, rate limit, auth) is the provider's
        # fault, not the request's - 502, with the real reason, not a bare 500.
        raise HTTPException(502, str(exc)) from exc


@app.post("/runs", response_model=RunResult)
def start_run(payload: RunRequest, deps: Deps = Depends(get_deps)) -> RunResult:
    if payload.yes and not deps.settings.dry_run:
        raise HTTPException(400, "yes only auto-approves when dry_run is true")

    existing = deps.repo.unfinished_run_id()
    if existing is not None and not payload.once:
        raise HTTPException(409, f"run {existing} is still awaiting review")

    run_id = f"{payload.mode}-{int(time.time())}-{uuid.uuid4().hex[:8]}"
    now = datetime.now(UTC)
    outreach_only = payload.mode == "outreach"

    with sqlite_checkpointer(deps.settings.checkpoint_path) as checkpointer:
        graph = build_graph(deps, checkpointer)
        config: RunnableConfig = {"configurable": {"thread_id": run_id}}
        result = graph.invoke(init_state(run_id, now, outreach_only=outreach_only), config)

        if payload.yes and "__interrupt__" in result:
            drafts_payload = result["__interrupt__"][0].value
            responses = {entry["action_id"]: {"verdict": "approve"} for entry in drafts_payload}
            result = graph.invoke(Command(resume=responses), config)

        return _to_run_result(run_id, result)


@app.post("/runs/{run_id}/resume", response_model=RunResult)
def resume_run(run_id: str, payload: ResumeRequest, deps: Deps = Depends(get_deps)) -> RunResult:
    with sqlite_checkpointer(deps.settings.checkpoint_path) as checkpointer:
        graph = build_graph(deps, checkpointer)
        config: RunnableConfig = {"configurable": {"thread_id": run_id}}
        state = graph.get_state(config)
        if not state.interrupts:
            raise HTTPException(404, f"run {run_id} has no pending interrupt")

        responses = {
            action_id: decision.model_dump(exclude_none=True)
            for action_id, decision in payload.decisions.items()
        }
        result = graph.invoke(Command(resume=responses), config)
        return _to_run_result(run_id, result)


def _to_run_result(run_id: str, result: dict[str, Any]) -> RunResult:
    if "__interrupt__" in result:
        return RunResult(run_id=run_id, status="paused", drafts=result["__interrupt__"][0].value)
    return RunResult(run_id=run_id, status="completed", brief=result.get("brief"))
