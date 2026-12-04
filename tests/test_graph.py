from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from openloop.config import GuardrailSettings, Settings
from openloop.domain.enums import ActionKind, Disposition, Fit, Stage
from openloop.domain.models import Application, JobSearchRow
from openloop.graph.builder import build_graph
from openloop.graph.nodes.sync_discovered import make_sync_discovered_node
from openloop.graph.serde import make_serializer
from openloop.graph.state import Deps, GraphState
from openloop.providers.llm.stub import StubLLM
from openloop.providers.mail.fixture import FixtureMailProvider
from openloop.providers.sheets.base import SheetsError
from openloop.providers.sheets.fixture import InMemorySheetsProvider
from openloop.store.repository import TrackerRepository

FIXTURE_PATH = Path(__file__).parent.parent / "fixtures" / "inbox.json"
NOW = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)


def _init_state(run_id: str, now: datetime = NOW, outreach_only: bool = False) -> GraphState:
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


def _build(
    now: datetime = NOW,
    dry_run: bool = True,
    guardrails: GuardrailSettings | None = None,
) -> tuple[Deps, TrackerRepository, FixtureMailProvider]:
    settings = Settings(dry_run=dry_run, guardrails=guardrails or GuardrailSettings())
    repo = TrackerRepository.from_url("sqlite:///:memory:")
    mail = FixtureMailProvider(FIXTURE_PATH, now=now)
    deps = Deps(mail=mail, llm=StubLLM(), repo=repo, settings=settings)
    return deps, repo, mail


def _graph(deps: Deps) -> CompiledStateGraph[GraphState, None, GraphState, GraphState]:
    return build_graph(deps, checkpointer=InMemorySaver(serde=make_serializer()))


def _run_to_interrupt(
    graph: CompiledStateGraph[GraphState, None, GraphState, GraphState],
    run_id: str,
    now: datetime = NOW,
    outreach_only: bool = False,
) -> tuple[dict[str, Any], RunnableConfig]:
    config: RunnableConfig = {"configurable": {"thread_id": run_id}}
    result = graph.invoke(_init_state(run_id, now, outreach_only=outreach_only), config)
    return result, config


def _seed_driftwood(repo: TrackerRepository, now: datetime) -> None:
    """Driftwood's fixture mail is 34-46 days old - older than ingest's 30-day
    lookback, so a cold run never fetches it. Going cold is a function of elapsed
    time on an already-known application, so this seeds exactly that: an
    application the tracker already knew about, with two follow-ups already sent.
    """
    repo.upsert(
        Application(
            key="co:driftwood-analytics",
            company="Driftwood Analytics",
            role="Data Platform Engineer",
            stage=Stage.APPLIED,
            thread_ids={"t-driftwood"},
            first_seen_at=now - timedelta(days=46),
            last_inbound_at=now - timedelta(days=46),
            last_outbound_at=now - timedelta(days=34),
            follow_ups_sent=2,
            last_follow_up_at=now - timedelta(days=34),
            awaiting_my_reply=False,
            last_contact_address="talent@driftwoodanalytics.com",
            last_inbound_message_id="m-driftwood-1",
        )
    )


# ------------------------------------------------------------------- the scenario table


def test_scenario_table_holds() -> None:
    # This test deliberately runs every scenario from the fixture table at once, which
    # produces 6 competing actions - one more than the default max_outbound_per_run (5).
    # That cap is Phase 6's concern (and is tested there); raising it here keeps this
    # test about categorization, not about which actions the cap defers.
    deps, repo, mail = _build(guardrails=GuardrailSettings(max_outbound_per_run=10))
    _seed_driftwood(repo, NOW)
    graph = _graph(deps)

    result, config = _run_to_interrupt(graph, "run-1")
    assert "__interrupt__" in result

    actions_by_app = {a.application_key: a for a in result["planned_actions"]}

    # Heliostat (offer) escalates - never auto-reply to an offer.
    assert actions_by_app["co:heliostat"].kind is ActionKind.ESCALATE_TO_HUMAN
    # Northbeam (take-home deadline) escalates.
    assert actions_by_app["co:northbeam-labs"].kind is ActionKind.ESCALATE_TO_HUMAN
    # Driftwood, seeded as already having had two follow-ups ignored, is ghosted.
    assert actions_by_app["co:driftwood-analytics"].kind is ActionKind.MARK_GHOSTED
    # Vectorly gets a first nudge.
    assert actions_by_app["co:vectorly"].kind is ActionKind.DRAFT_FOLLOW_UP

    # The LinkedIn digest never became an application at all.
    assert repo.get("co:linkedin") is None
    assert all("linkedin" not in key for key in actions_by_app)
    assert not any("linkedin" in (app.company or "").lower() for app in repo.list_all())

    # Paloma's rejection closes the stage with no outbound.
    paloma = repo.get("co:paloma-grid")
    assert paloma is not None
    assert paloma.stage is Stage.REJECTED
    assert "co:paloma-grid" not in actions_by_app

    # Resolve the run so it doesn't leak into other tests via a shared watermark.
    approvals = {
        a.id: {"verdict": "defer"} for a in result["planned_actions"] if a.kind.needs_draft
    }
    graph.invoke(Command(resume=approvals), config)


def test_graph_pauses_with_interrupt_present() -> None:
    deps, _repo, _mail = _build()
    graph = _graph(deps)
    result, _config = _run_to_interrupt(graph, "run-1")
    assert "__interrupt__" in result
    payload = result["__interrupt__"][0].value
    assert isinstance(payload, list)
    assert payload  # at least one draftable action in the fixture
    for entry in payload:
        assert set(entry) >= {"action_id", "company", "subject", "body", "rationale", "why"}


# -------------------------------------------------------------------------- resume: approve


def test_resume_all_approve_under_dry_run_saves_drafts_and_sends_nothing() -> None:
    deps, _repo, mail = _build(dry_run=True)
    graph = _graph(deps)
    result, config = _run_to_interrupt(graph, "run-1")

    draft_actions = [a for a in result["planned_actions"] if a.kind.needs_draft]
    assert draft_actions  # the fixture has at least one draftable action

    approvals = {a.id: {"verdict": "approve"} for a in draft_actions}
    final = graph.invoke(Command(resume=approvals), config)

    assert mail.sent == []
    assert len(mail.drafts) == len(draft_actions)
    dispositions = {e.action_id: e.disposition.value for e in final["executed"]}
    for action in draft_actions:
        assert dispositions[action.id] == "saved_as_draft"


# --------------------------------------------------------------------------- resume: reject


def test_resume_all_reject_produces_no_outbound_at_all() -> None:
    deps, _repo, mail = _build(dry_run=True)
    graph = _graph(deps)
    result, config = _run_to_interrupt(graph, "run-1")

    draft_actions = [a for a in result["planned_actions"] if a.kind.needs_draft]
    rejections = {a.id: {"verdict": "reject"} for a in draft_actions}
    final = graph.invoke(Command(resume=rejections), config)

    assert mail.sent == []
    assert mail.drafts == []
    dispositions = {e.action_id: e.disposition.value for e in final["executed"]}
    for action in draft_actions:
        assert dispositions[action.id] == "skipped"


def test_missing_verdict_defaults_to_defer_not_approval() -> None:
    """Missing approval is never approval: an action left out of the resume payload
    (e.g. a CLI render that skipped it) must default to defer, not slip through as approved.

    Note: this omits one action's entry from an otherwise non-empty dict rather than
    resuming with `{}` outright - LangGraph treats an all-hex-key resume dict as a
    per-interrupt resume map keyed by its own internal ids, and an *empty* dict
    vacuously satisfies that all-keys-match-the-format check, which asks it to pause
    again instead of resuming with the value `{}`. Our action ids never collide with
    that format (wrong length), so this is purely about avoiding the empty-dict case.
    """
    deps, _repo, mail = _build(dry_run=True)
    graph = _graph(deps)
    result, config = _run_to_interrupt(graph, "run-1")
    draft_actions = [a for a in result["planned_actions"] if a.kind.needs_draft]
    assert len(draft_actions) >= 2  # need at least one explicit entry and one omitted

    explicit, omitted = draft_actions[:-1], draft_actions[-1]
    decisions = {a.id: {"verdict": "defer"} for a in explicit}
    final = graph.invoke(Command(resume=decisions), config)

    assert mail.sent == []
    assert mail.drafts == []
    dispositions = {e.action_id: e.disposition.value for e in final["executed"]}
    for action in draft_actions:
        assert dispositions[action.id] == "skipped"
    assert dispositions[omitted.id] == "skipped"


def test_resume_edit_uses_the_edited_body() -> None:
    deps, _repo, mail = _build(dry_run=True)
    graph = _graph(deps)
    result, config = _run_to_interrupt(graph, "run-1")
    draft_actions = [a for a in result["planned_actions"] if a.kind.needs_draft]
    first = draft_actions[0]

    edits = {
        a.id: (
            {"verdict": "edit", "edited_body": "A hand-edited version of the draft."}
            if a.id == first.id
            else {"verdict": "defer"}
        )
        for a in draft_actions
    }
    graph.invoke(Command(resume=edits), config)

    assert mail.drafts[0]["body"] == "A hand-edited version of the draft."


# --------------------------------------------------------------------------- idempotency


def test_running_the_graph_twice_processes_zero_messages_the_second_time() -> None:
    deps, repo, _mail = _build()
    graph = _graph(deps)

    result, config = _run_to_interrupt(graph, "run-1")
    # Defer everything so the first run completes without sending anything.
    decisions = {
        a.id: {"verdict": "defer"} for a in result["planned_actions"] if a.kind.needs_draft
    }
    graph.invoke(Command(resume=decisions), config)
    assert repo.last_run_at() == NOW

    # Deferring (not executing) leaves every open loop from run-1 still genuinely open,
    # so run-2 correctly proposes the same actions again and pauses for review too -
    # loops/plan evaluate the whole live pipeline every run, not just new mail. The
    # idempotency guarantee is specifically about ingestion: zero *messages* processed.
    config2: RunnableConfig = {"configurable": {"thread_id": "run-2"}}
    second = graph.invoke(_init_state("run-2"), config2)
    assert second["raw_messages"] == []

    decisions2 = {
        a.id: {"verdict": "defer"} for a in second["planned_actions"] if a.kind.needs_draft
    }
    final2 = graph.invoke(Command(resume=decisions2), config2)
    assert final2["brief"].messages_seen == 0


def test_no_draftable_actions_skips_straight_to_report() -> None:
    # Northbeam-only scenario: a single escalate_to_human action and nothing to draft
    # should never pause the graph at all.
    deps, repo, mail = _build(now=NOW)
    # Blow away everything except the northbeam message so plan never proposes a draft.
    mail._messages = [m for m in mail._messages if m.thread_id == "t-northbeam" or m.is_outbound]
    graph = _graph(deps)
    result, _config = _run_to_interrupt(graph, "run-1")
    assert "__interrupt__" not in result
    assert result["brief"] is not None


# --------------------------------------------------------------------- guardrails in-graph


def test_blocked_recipient_never_reaches_review() -> None:
    deps, repo, _mail = _build()
    repo.upsert(
        Application(
            key="co:blocked",
            company="Blocked Co",
            stage=Stage.APPLIED,
            first_seen_at=NOW - timedelta(days=10),
            last_inbound_at=NOW - timedelta(days=10),
            awaiting_my_reply=True,
            last_contact_address="no-reply@blockedco.com",
            last_inbound_message_id="m-blocked",
        )
    )
    graph = _graph(deps)
    result, config = _run_to_interrupt(graph, "run-1")

    blocked = next(e for e in result["executed"] if e.application_key == "co:blocked")
    assert blocked.disposition.value == "blocked_by_guardrail"

    payload = result["__interrupt__"][0].value if "__interrupt__" in result else []
    assert all(entry["company"] != "Blocked Co" for entry in payload)  # never offered for review

    draft_actions = [a for a in result["planned_actions"] if a.kind.needs_draft]
    graph.invoke(Command(resume={a.id: {"verdict": "defer"} for a in draft_actions}), config)


# --------------------------------------------------------------------- sync_discovered


def test_sync_discovered_creates_application_from_sheet_row() -> None:
    deps, repo, _mail = _build()
    sheets = InMemorySheetsProvider()
    deps = Deps(mail=deps.mail, llm=deps.llm, repo=deps.repo, settings=deps.settings, sheets=sheets)
    sheets.append_row(
        JobSearchRow(
            company="Acme Robotics",
            fit=Fit.STRONG,
            why_it_fits="matches",
            source="greenhouse",
            link="https://x/1",
            date_added=NOW,
        )
    )

    node = make_sync_discovered_node(deps)
    node(_init_state("run-1", NOW))

    app = repo.get("co:acme-robotics")
    assert app is not None
    assert app.stage is Stage.DISCOVERED
    assert app.source == "job-search"


def test_sync_discovered_fills_in_contact_email() -> None:
    deps, repo, _mail = _build()
    repo.upsert(
        Application(
            key="co:acme-robotics",
            company="Acme Robotics",
            stage=Stage.DISCOVERED,
            source="job-search",
            first_seen_at=NOW,
        )
    )
    sheets = InMemorySheetsProvider()
    deps = Deps(mail=deps.mail, llm=deps.llm, repo=deps.repo, settings=deps.settings, sheets=sheets)
    sheets.append_row(
        JobSearchRow(
            company="Acme Robotics",
            fit=Fit.STRONG,
            why_it_fits="matches",
            source="greenhouse",
            link="https://x/1",
            date_added=NOW,
            contact_email="hr@acme.com",
        )
    )

    node = make_sync_discovered_node(deps)
    node(_init_state("run-1", NOW))

    app = repo.get("co:acme-robotics")
    assert app is not None
    assert app.last_contact_address == "hr@acme.com"


def test_sync_discovered_is_a_noop_when_deps_sheets_is_none() -> None:
    deps, _repo, _mail = _build()
    node = make_sync_discovered_node(deps)
    assert node(_init_state("run-1", NOW)) == {}


def test_sync_discovered_reports_a_sheets_error_instead_of_raising() -> None:
    deps, _repo, _mail = _build()

    class _BrokenSheets:
        def list_rows(self) -> list[JobSearchRow]:
            raise SheetsError("tab not found")

        def append_row(self, row: JobSearchRow) -> None:
            raise NotImplementedError

        def update_status(self, link: str, status: str) -> None:
            raise NotImplementedError

    deps = Deps(
        mail=deps.mail, llm=deps.llm, repo=deps.repo, settings=deps.settings, sheets=_BrokenSheets()
    )
    node = make_sync_discovered_node(deps)

    result = node(_init_state("run-1", NOW))

    assert result == {"errors": ["sync_discovered: tab not found"]}


def test_sync_discovered_never_overwrites_an_inbox_tracked_contact() -> None:
    deps, repo, _mail = _build()
    repo.upsert(
        Application(
            key="co:acme-robotics",
            company="Acme Robotics",
            stage=Stage.TECHNICAL,
            source="email",
            last_contact_address="recruiter@acme.com",
            first_seen_at=NOW,
        )
    )
    sheets = InMemorySheetsProvider()
    deps = Deps(mail=deps.mail, llm=deps.llm, repo=deps.repo, settings=deps.settings, sheets=sheets)
    sheets.append_row(
        JobSearchRow(
            company="Acme Robotics",
            fit=Fit.STRONG,
            why_it_fits="matches",
            source="greenhouse",
            link="https://x/1",
            date_added=NOW,
            contact_email="founder@acme.com",
        )
    )

    node = make_sync_discovered_node(deps)
    node(_init_state("run-1", NOW))

    app = repo.get("co:acme-robotics")
    assert app is not None
    assert app.last_contact_address == "recruiter@acme.com"


def test_sync_discovered_never_overwrites_a_contact_already_set_from_the_sheet() -> None:
    deps, repo, _mail = _build()
    repo.upsert(
        Application(
            key="co:acme-robotics",
            company="Acme Robotics",
            stage=Stage.DISCOVERED,
            source="job-search",
            last_contact_address="hr@acme.com",
            first_seen_at=NOW,
        )
    )
    sheets = InMemorySheetsProvider()
    deps = Deps(mail=deps.mail, llm=deps.llm, repo=deps.repo, settings=deps.settings, sheets=sheets)
    sheets.append_row(
        JobSearchRow(
            company="Acme Robotics",
            fit=Fit.STRONG,
            why_it_fits="matches",
            source="greenhouse",
            link="https://x/1",
            date_added=NOW,
            contact_email="updated@acme.com",
        )
    )

    node = make_sync_discovered_node(deps)
    node(_init_state("run-1", NOW))

    app = repo.get("co:acme-robotics")
    assert app is not None
    assert app.last_contact_address == "hr@acme.com"


def test_sync_discovered_does_not_clobber_a_human_edited_status() -> None:
    deps, repo, _mail = _build()
    repo.upsert(
        Application(
            key="co:acme-robotics",
            company="Acme Robotics",
            stage=Stage.DISCOVERED,
            source="job-search",
            last_outbound_at=NOW,
            first_seen_at=NOW,
        )
    )
    repo.log_action(
        action_id="a1",
        run_id="run-0",
        application_key="co:acme-robotics",
        kind=ActionKind.DRAFT_OUTREACH,
        disposition=Disposition.SENT,
    )
    sheets = InMemorySheetsProvider()
    deps = Deps(mail=deps.mail, llm=deps.llm, repo=deps.repo, settings=deps.settings, sheets=sheets)
    sheets.append_row(
        JobSearchRow(
            company="Acme Robotics",
            fit=Fit.STRONG,
            why_it_fits="matches",
            source="greenhouse",
            link="https://x/1",
            date_added=NOW,
            status="interviewing",
        )
    )

    node = make_sync_discovered_node(deps)
    node(_init_state("run-1", NOW))

    rows = {r.link: r.status for r in sheets.list_rows()}
    assert rows["https://x/1"] == "interviewing"


def test_sync_discovered_does_not_mark_sent_for_a_dry_run_draft() -> None:
    deps, repo, _mail = _build()
    repo.upsert(
        Application(
            key="co:acme-robotics",
            company="Acme Robotics",
            stage=Stage.DISCOVERED,
            source="job-search",
            last_outbound_at=NOW,
            first_seen_at=NOW,
        )
    )
    repo.log_action(
        action_id="a1",
        run_id="run-0",
        application_key="co:acme-robotics",
        kind=ActionKind.DRAFT_OUTREACH,
        disposition=Disposition.SAVED_AS_DRAFT,
    )
    sheets = InMemorySheetsProvider()
    deps = Deps(mail=deps.mail, llm=deps.llm, repo=deps.repo, settings=deps.settings, sheets=sheets)
    sheets.append_row(
        JobSearchRow(
            company="Acme Robotics",
            fit=Fit.STRONG,
            why_it_fits="matches",
            source="greenhouse",
            link="https://x/1",
            date_added=NOW,
        )
    )

    node = make_sync_discovered_node(deps)
    node(_init_state("run-1", NOW))

    rows = {r.link: r.status for r in sheets.list_rows()}
    assert rows["https://x/1"] == "new"


def test_sync_discovered_marks_sent_only_after_a_real_send() -> None:
    deps, repo, _mail = _build()
    repo.upsert(
        Application(
            key="co:acme-robotics",
            company="Acme Robotics",
            stage=Stage.DISCOVERED,
            source="job-search",
            last_outbound_at=NOW,
            first_seen_at=NOW,
        )
    )
    repo.log_action(
        action_id="a1",
        run_id="run-0",
        application_key="co:acme-robotics",
        kind=ActionKind.DRAFT_OUTREACH,
        disposition=Disposition.SENT,
    )
    sheets = InMemorySheetsProvider()
    deps = Deps(mail=deps.mail, llm=deps.llm, repo=deps.repo, settings=deps.settings, sheets=sheets)
    sheets.append_row(
        JobSearchRow(
            company="Acme Robotics",
            fit=Fit.STRONG,
            why_it_fits="matches",
            source="greenhouse",
            link="https://x/1",
            date_added=NOW,
        )
    )

    node = make_sync_discovered_node(deps)
    node(_init_state("run-1", NOW))

    rows = {r.link: r.status for r in sheets.list_rows()}
    assert rows["https://x/1"] == "sent"


def test_two_postings_same_company_collapse_to_one_application() -> None:
    deps, repo, _mail = _build()
    sheets = InMemorySheetsProvider()
    deps = Deps(mail=deps.mail, llm=deps.llm, repo=deps.repo, settings=deps.settings, sheets=sheets)
    sheets.append_row(
        JobSearchRow(
            company="Acme Robotics",
            fit=Fit.STRONG,
            why_it_fits="matches",
            source="greenhouse",
            link="https://x/1",
            date_added=NOW,
        )
    )
    sheets.append_row(
        JobSearchRow(
            company="Acme Robotics",
            fit=Fit.GOOD,
            why_it_fits="also matches",
            source="lever",
            link="https://x/2",
            date_added=NOW,
        )
    )

    node = make_sync_discovered_node(deps)
    node(_init_state("run-1", NOW))

    assert len(repo.list_all()) == 1
    assert repo.get("co:acme-robotics") is not None


def test_discovered_application_with_contact_drives_a_draft_outreach_action() -> None:
    deps, repo, mail = _build()
    mail._messages = [m for m in mail._messages if m.thread_id == "t-northbeam" or m.is_outbound]
    repo.upsert(
        Application(
            key="co:acme-robotics",
            company="Acme Robotics",
            role="Backend Engineer",
            stage=Stage.DISCOVERED,
            source="job-search",
            first_seen_at=NOW - timedelta(days=1),
            last_contact_address="hr@acme.com",
        )
    )
    graph = _graph(deps)
    result, config = _run_to_interrupt(graph, "run-1")

    actions_by_app = {a.application_key: a for a in result["planned_actions"]}
    assert actions_by_app["co:acme-robotics"].kind is ActionKind.DRAFT_OUTREACH

    payload = result["__interrupt__"][0].value
    assert any(entry["company"] == "Acme Robotics" for entry in payload)

    draft_actions = [a for a in result["planned_actions"] if a.kind.needs_draft]
    graph.invoke(Command(resume={a.id: {"verdict": "defer"} for a in draft_actions}), config)


def test_outreach_only_skips_ingest_triage_and_reconcile() -> None:
    deps, repo, mail = _build()
    repo.upsert(
        Application(
            key="co:acme-robotics",
            company="Acme Robotics",
            role="Backend Engineer",
            stage=Stage.DISCOVERED,
            source="job-search",
            first_seen_at=NOW - timedelta(days=1),
            last_contact_address="hr@acme.com",
        )
    )
    graph = _graph(deps)

    result, config = _run_to_interrupt(graph, "run-1", outreach_only=True)

    # The fixture mailbox has real messages ingest/triage would normally process -
    # outreach mode must never touch them.
    assert result["raw_messages"] == []
    assert result["triaged"] == []
    assert result["applications_touched"] == []

    draft_actions = [a for a in result["planned_actions"] if a.kind.needs_draft]
    graph.invoke(Command(resume={a.id: {"verdict": "defer"} for a in draft_actions}), config)


def test_outreach_only_drafts_cold_outreach_but_ignores_other_open_loops() -> None:
    deps, repo, mail = _build()
    repo.upsert(
        Application(
            key="co:acme-robotics",
            company="Acme Robotics",
            role="Backend Engineer",
            stage=Stage.DISCOVERED,
            source="job-search",
            first_seen_at=NOW - timedelta(days=1),
            last_contact_address="hr@acme.com",
        )
    )
    # An application a normal run would flag as owed-by-me (a reply is waiting on
    # the candidate) - outreach mode must not surface or act on this.
    repo.upsert(
        Application(
            key="co:owed-co",
            company="Owed Co",
            stage=Stage.SCREEN,
            source="email",
            first_seen_at=NOW - timedelta(days=5),
            last_inbound_at=NOW - timedelta(days=5),
            awaiting_my_reply=True,
            last_contact_address="recruiter@owedco.com",
            last_inbound_message_id="m-owed-1",
        )
    )
    graph = _graph(deps)

    result, config = _run_to_interrupt(graph, "run-1", outreach_only=True)

    kinds = {a.application_key: a.kind for a in result["planned_actions"]}
    assert kinds.get("co:acme-robotics") is ActionKind.DRAFT_OUTREACH
    assert "co:owed-co" not in kinds

    draft_actions = [a for a in result["planned_actions"] if a.kind.needs_draft]
    graph.invoke(Command(resume={a.id: {"verdict": "defer"} for a in draft_actions}), config)
