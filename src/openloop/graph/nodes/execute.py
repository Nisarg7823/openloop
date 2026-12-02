"""The only node that touches the outside world: it sends mail, closes out ghosted
applications, and writes every disposition to the audit log.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from openloop.domain.enums import ActionKind, Disposition, Stage, Verdict
from openloop.domain.models import Draft, ExecutionResult, PlannedAction, ReviewDecision
from openloop.graph.state import Deps, GraphNode, GraphState
from openloop.providers.mail.base import MailError

_SENT_DISPOSITIONS = frozenset({Disposition.SENT, Disposition.SAVED_AS_DRAFT})


def make_execute_node(deps: Deps) -> GraphNode:
    def execute(state: GraphState) -> dict[str, Any]:
        # Drafts the recipient-screen already rejected are logged there; carry them
        # forward into the final tally rather than re-deciding them here.
        results: list[ExecutionResult] = list(state["executed"])
        errors: list[str] = []
        draft_by_action = {d.action_id: d for d in state["drafts"]}

        for action in state["planned_actions"]:
            if action.kind is ActionKind.MARK_GHOSTED:
                results.append(_mark_ghosted(deps, state["run_id"], action))
            elif action.kind in (ActionKind.ESCALATE_TO_HUMAN, ActionKind.LOG_ONLY):
                results.append(_no_outbound_needed(deps, state["run_id"], action))
            elif action.kind.needs_draft:
                draft = draft_by_action.get(action.id)
                if draft is None:
                    continue  # already resolved (blocked_by_guardrail) or never drafted
                decision = state["decisions"].get(action.id)
                result, error = _send_or_skip(deps, state, action, draft, decision)
                results.append(result)
                if error:
                    errors.append(error)

        return {"executed": results, "errors": errors}

    return execute


def _mark_ghosted(deps: Deps, run_id: str, action: PlannedAction) -> ExecutionResult:
    app = deps.repo.get(action.application_key)
    if app is not None:
        app.stage = Stage.GHOSTED
        deps.repo.upsert(app)
    result = ExecutionResult(
        action_id=action.id,
        application_key=action.application_key,
        disposition=Disposition.SKIPPED,
        detail="marked ghosted",
    )
    _log(deps, run_id, action, result)
    return result


def _no_outbound_needed(deps: Deps, run_id: str, action: PlannedAction) -> ExecutionResult:
    result = ExecutionResult(
        action_id=action.id,
        application_key=action.application_key,
        disposition=Disposition.SKIPPED,
        detail="no outbound action for this kind",
    )
    _log(deps, run_id, action, result)
    return result


def _send_or_skip(
    deps: Deps,
    state: GraphState,
    action: PlannedAction,
    draft: Draft,
    decision: ReviewDecision | None,
) -> tuple[ExecutionResult, str | None]:
    verdict = decision.verdict if decision else Verdict.DEFER

    if verdict in (Verdict.REJECT, Verdict.DEFER):
        result = ExecutionResult(
            action_id=action.id,
            application_key=action.application_key,
            disposition=Disposition.SKIPPED,
            detail=f"verdict: {verdict.value}",
        )
        _log(deps, state["run_id"], action, result, verdict=verdict)
        return result, None

    body = draft.body
    if verdict is Verdict.EDIT and decision and decision.edited_body:
        body = decision.edited_body

    error: str | None = None
    provider_ref: str | None = None
    try:
        if deps.settings.dry_run:
            provider_ref = deps.mail.create_draft(
                to=draft.to,
                subject=draft.subject,
                body=body,
                thread_id=draft.thread_id,
                in_reply_to=draft.in_reply_to,
            )
            disposition = Disposition.SAVED_AS_DRAFT
        else:
            provider_ref = deps.mail.send(
                to=draft.to,
                subject=draft.subject,
                body=body,
                thread_id=draft.thread_id,
                in_reply_to=draft.in_reply_to,
            )
            disposition = Disposition.SENT
    except MailError as exc:
        disposition = Disposition.FAILED
        error = f"send failed for action {action.id}: {exc}"

    if disposition in _SENT_DISPOSITIONS:
        _bump_cadence(deps, state["now"], action)

    result = ExecutionResult(
        action_id=action.id,
        application_key=action.application_key,
        disposition=disposition,
        detail=verdict.value,
        provider_ref=provider_ref,
    )
    _log(deps, state["run_id"], action, result, verdict=verdict)
    return result, error


def _bump_cadence(deps: Deps, now: datetime, action: PlannedAction) -> None:
    app = deps.repo.get(action.application_key)
    if app is None:
        return
    app.last_outbound_at = now
    app.awaiting_my_reply = False
    if action.kind is ActionKind.DRAFT_FOLLOW_UP:
        app.follow_ups_sent += 1
        app.last_follow_up_at = now
    deps.repo.upsert(app)


def _log(
    deps: Deps,
    run_id: str,
    action: PlannedAction,
    result: ExecutionResult,
    *,
    verdict: Verdict | None = None,
) -> None:
    deps.repo.log_action(
        action_id=action.id,
        run_id=run_id,
        application_key=action.application_key,
        kind=action.kind,
        verdict=verdict,
        disposition=result.disposition,
        detail=result.detail,
    )
