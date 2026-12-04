"""Command-line entry point.

Rendering lives here and only here - no graph node ever prints. That is what keeps the
same graph usable from a cron job or an API later: it only ever returns state.
"""

from __future__ import annotations

import shutil
import time
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import typer
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table

from openloop import __version__
from openloop.config import Settings, get_settings
from openloop.discover import DiscoverDeps, run_discover
from openloop.domain.enums import Category, Stage
from openloop.domain.models import Application, TriageResult
from openloop.graph.builder import build_graph
from openloop.graph.checkpointer import sqlite_checkpointer
from openloop.graph.state import Deps, GraphState
from openloop.policy.cadence import detect_loops, plan_action
from openloop.providers.jobs import build_jobs_provider
from openloop.providers.llm import build_llm_client
from openloop.providers.mail import build_mail_provider
from openloop.providers.sheets import build_sheets_provider
from openloop.store.repository import TrackerRepository

app = typer.Typer(
    help="An agent that closes your open loops.",
    no_args_is_help=True,
)
# A fixed minimum width keeps tables readable: the auto-detected width under a
# non-interactive runner (tests, CI, piped output) defaults to a narrow 80 columns,
# which wraps short enum values like "escalate_to_human" into an unreadable column.
console = Console(width=120)

_VERDICT_CHOICES = ("approve", "edit", "reject", "defer")


@app.command()
def version() -> None:
    """Print the installed version."""
    typer.echo(__version__)


def _build_deps(settings: Settings | None = None) -> Deps:
    settings = settings or get_settings(reload=True)
    repo = TrackerRepository.from_url(settings.database_url)
    mail = build_mail_provider(settings)
    llm = build_llm_client(settings)
    sheets = build_sheets_provider(settings)
    return Deps(mail=mail, llm=llm, repo=repo, settings=settings, sheets=sheets)


def _init_state(run_id: str, now: datetime, *, outreach_only: bool = False) -> GraphState:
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


def _render_draft(entry: dict[str, Any]) -> None:
    label = entry["company"] or "(unknown company)"
    if entry.get("role"):
        label = f"{label} - {entry['role']}"
    body = f"[bold]Subject:[/bold] {entry['subject']}\n\n{entry['body']}"
    if entry.get("rationale"):
        body += f"\n\n[dim]{entry['rationale']}[/dim]"
    console.print(Panel(body, title=label, subtitle=entry.get("why", "")))


def _prompt_verdict(entry: dict[str, Any], *, auto_approve: bool) -> dict[str, Any]:
    if auto_approve:
        return {"verdict": "approve"}
    choice = Prompt.ask(
        "Approve, edit, reject, or defer?", choices=list(_VERDICT_CHOICES), default="defer"
    )
    if choice == "edit":
        edited = Prompt.ask("Edited body", default=entry["body"])
        return {"verdict": "edit", "edited_body": edited}
    return {"verdict": choice}


def _resolve_interrupt(
    graph: Any, config: RunnableConfig, payload: Sequence[dict[str, Any]], *, auto_approve: bool
) -> dict[str, Any]:
    responses: dict[str, Any] = {}
    for entry in payload:
        _render_draft(entry)
        responses[entry["action_id"]] = _prompt_verdict(entry, auto_approve=auto_approve)
    result: dict[str, Any] = graph.invoke(Command(resume=responses), config)
    return result


def _print_brief(result: dict[str, Any]) -> None:
    brief = result.get("brief")
    if brief is not None:
        console.print(brief.to_text())


@app.command()
def init() -> None:
    """Create the database and a .env from the example, if they don't already exist."""
    settings = get_settings(reload=True)
    TrackerRepository.from_url(settings.database_url)  # creates tables as a side effect
    console.print(f"[green]Database ready[/green] at {settings.database_url}")

    env_path, example_path = Path(".env"), Path(".env.example")
    if env_path.exists():
        console.print(f"[dim]{env_path} already exists - left untouched.[/dim]")
    elif example_path.exists():
        shutil.copy(example_path, env_path)
        console.print(f"[green]Created {env_path}[/green] from {example_path}")
    else:
        console.print(f"[yellow]No {example_path} found - skipped creating {env_path}.[/yellow]")


def _run_graph(*, outreach_only: bool, once: bool, yes: bool, run_prefix: str) -> None:
    deps = _build_deps()

    if yes and not deps.settings.dry_run:
        console.print(
            "[red]--yes only auto-approves when dry_run is true.[/red] "
            "Refusing to send real mail with no review. Set OPENLOOP_DRY_RUN=true, "
            "or drop --yes and approve drafts by hand."
        )
        raise typer.Exit(1)

    existing = deps.repo.unfinished_run_id()
    if existing is not None and not once:
        console.print(
            f"[yellow]Run {existing} is still awaiting review.[/yellow] "
            "Run `openloop review` to continue it, or pass --once to start a new run anyway."
        )
        raise typer.Exit(1)

    run_id = f"{run_prefix}-{int(time.time())}-{uuid.uuid4().hex[:8]}"
    now = datetime.now(UTC)

    with sqlite_checkpointer(deps.settings.checkpoint_path) as checkpointer:
        graph = build_graph(deps, checkpointer)
        config: RunnableConfig = {"configurable": {"thread_id": run_id}}
        result = graph.invoke(_init_state(run_id, now, outreach_only=outreach_only), config)

        if "__interrupt__" in result:
            payload = result["__interrupt__"][0].value
            result = _resolve_interrupt(graph, config, payload, auto_approve=yes)

        _print_brief(result)


@app.command()
def run(
    once: bool = typer.Option(
        False,
        "--once",
        help="Start a fresh run even if a previous one is still awaiting review "
        "(normally you'd run `openloop review` for that one first).",
    ),
    yes: bool = typer.Option(
        False,
        "--yes",
        help="Auto-approve every draft. Only works when dry_run is true - "
        "there is deliberately no flag that both skips approval and sends real mail.",
    ),
) -> None:
    """Run the agent once: ingest, triage, plan, and - if anything needs your review -
    pause for approval before anything goes out.
    """
    _run_graph(outreach_only=False, once=once, yes=yes, run_prefix="run")


@app.command()
def outreach(
    once: bool = typer.Option(
        False,
        "--once",
        help="Start a fresh run even if a previous one is still awaiting review.",
    ),
    yes: bool = typer.Option(
        False,
        "--yes",
        help="Auto-approve every draft. Only works when dry_run is true.",
    ),
) -> None:
    """Draft cold outreach for contacts you've just filled in on the Job Search
    Tracker sheet - skips checking mail entirely (no ingest, no triage LLM calls),
    and only acts on cold-outreach-ready applications, never reply/follow-up loops.
    """
    _run_graph(outreach_only=True, once=once, yes=yes, run_prefix="outreach")


@app.command()
def review() -> None:
    """Resume the run that was left paused for approval."""
    deps = _build_deps()
    run_id = deps.repo.unfinished_run_id()
    if run_id is None:
        console.print("[yellow]No paused run to review.[/yellow]")
        raise typer.Exit(1)

    with sqlite_checkpointer(deps.settings.checkpoint_path) as checkpointer:
        graph = build_graph(deps, checkpointer)
        config: RunnableConfig = {"configurable": {"thread_id": run_id}}
        snapshot = graph.get_state(config)
        if not snapshot.interrupts:
            console.print(f"[yellow]Run {run_id} has no pending interrupt.[/yellow]")
            raise typer.Exit(1)

        payload = snapshot.interrupts[0].value
        result = _resolve_interrupt(graph, config, payload, auto_approve=False)
        _print_brief(result)


def _synthetic_triage(application: Application) -> TriageResult | None:
    """Reconstruct just enough triage context for `status` to preview the right
    action. ``status`` has no live message to re-triage, but an offer's stage is
    persisted - without this, plan_action would never see "this is an offer" and
    would preview draft_reply instead of escalate_to_human.
    """
    if application.stage is Stage.OFFER:
        return TriageResult(
            category=Category.OFFER, confidence=1.0, requires_reply=True, summary="offer"
        )
    return None


@app.command()
def status() -> None:
    """Where every application stands: this is the command you'll run most."""
    deps = _build_deps()
    now = datetime.now(UTC)
    apps = deps.repo.list_all(include_terminal=True)
    loops_by_key = {
        loop.application_key: loop
        for loop in detect_loops(
            [a for a in apps if not a.stage.is_terminal], deps.settings.cadence, now
        )
    }

    def _sort_key(application: Application) -> int:
        loop = loops_by_key.get(application.key)
        return loop.priority if loop else -1

    table = Table(title="openloop status")
    for column in ("Company", "Role", "Stage", "Last contact", "Open loop", "Next action"):
        table.add_column(column)

    for application in sorted(apps, key=_sort_key, reverse=True):
        loop = loops_by_key.get(application.key)
        action = (
            plan_action(loop, application, _synthetic_triage(application), deps.settings.guardrails)
            if loop
            else None
        )
        last_contact = application.last_activity_at()
        days_since = (now - last_contact).total_seconds() / 86_400
        table.add_row(
            application.company or application.key,
            application.role or "-",
            application.stage.value,
            f"{days_since:.0f}d ago",
            loop.kind.value if loop else "-",
            action.kind.value if action else "-",
        )

    console.print(table)
    if not apps:
        console.print("[dim]No applications tracked yet. Run `openloop run` first.[/dim]")


@app.command()
def brief() -> None:
    """Print the last finished run's brief."""
    deps = _build_deps()
    text = deps.repo.latest_brief()
    if text is None:
        console.print("[yellow]No finished run yet. Run `openloop run` first.[/yellow]")
        raise typer.Exit(1)
    console.print(text)


@app.command()
def discover() -> None:
    """Search job sources, judge fit, and record matches in the Job Search Tracker
    sheet. Never touches the database - `openloop run` picks up matches from there.
    """
    settings = get_settings(reload=True)
    profile_path = settings.job_search.profile_path
    if not profile_path.is_file():
        console.print(
            f"[red]No candidate profile at {profile_path}.[/red] "
            "Set OPENLOOP_JOB_SEARCH__PROFILE_PATH to a real file first."
        )
        raise typer.Exit(1)

    deps = DiscoverDeps(
        jobs=build_jobs_provider(settings),
        sheets=build_sheets_provider(settings),
        llm=build_llm_client(settings),
        settings=settings,
    )
    summary = run_discover(deps, profile_path.read_text(), datetime.now(UTC))
    console.print(
        f"Found {summary.postings_found} postings, added {summary.rows_added} new rows "
        f"({summary.skipped_duplicate} duplicate, {summary.skipped_cap} over cap)."
    )


@app.command(name="log")
def log(limit: int = typer.Option(20, "--limit", help="How many recent entries to show.")) -> None:
    """Recent audit log entries."""
    deps = _build_deps()
    records = deps.repo.recent_actions(limit=limit)
    if not records:
        console.print("[dim]No actions logged yet.[/dim]")
        return

    table = Table(title=f"openloop log (last {len(records)})")
    for column in ("When", "Application", "Kind", "Verdict", "Disposition", "Detail"):
        table.add_column(column)
    for record in records:
        table.add_row(
            record.created_at.isoformat(timespec="minutes"),
            record.application_key,
            record.kind.value,
            record.verdict.value if record.verdict else "-",
            record.disposition.value if record.disposition else "-",
            record.detail,
        )
    console.print(table)
