"""Compose a draft for every action that needs one. A blocked recipient is turned into
an ExecutionResult here and never reaches review - there is nothing to approve.
"""

from __future__ import annotations

from typing import Any

from openloop.domain.enums import ActionKind, Disposition
from openloop.domain.models import Application, Draft, EmailMessage, ExecutionResult
from openloop.graph.state import Deps, GraphNode, GraphState
from openloop.policy.guardrails import screen_recipient
from openloop.providers.llm.base import LLMError


def make_draft_node(deps: Deps) -> GraphNode:
    def draft(state: GraphState) -> dict[str, Any]:
        drafts: list[Draft] = []
        executed: list[ExecutionResult] = []
        errors: list[str] = []

        for action in state["planned_actions"]:
            if not action.kind.needs_draft:
                continue

            app = deps.repo.get(action.application_key)
            if app is None or not app.last_contact_address:
                errors.append(f"no recipient known for {action.application_key}, skipping draft")
                continue

            if reason := screen_recipient(app.last_contact_address, deps.settings.guardrails):
                result = ExecutionResult(
                    action_id=action.id,
                    application_key=action.application_key,
                    disposition=Disposition.BLOCKED_BY_GUARDRAIL,
                    detail=reason,
                )
                executed.append(result)
                deps.repo.log_action(
                    action_id=action.id,
                    run_id=state["run_id"],
                    application_key=action.application_key,
                    kind=action.kind,
                    disposition=result.disposition,
                    detail=result.detail,
                )
                continue

            last_message = _resolve_last_message(app, state)
            if action.kind is ActionKind.DRAFT_REPLY:
                instruction = "draft a reply"
            elif action.kind is ActionKind.DRAFT_FOLLOW_UP:
                instruction = "draft a follow-up"
            else:
                instruction = "draft cold outreach"
            try:
                composed = deps.llm.compose(
                    instruction=instruction,
                    application=app,
                    last_message=last_message,
                    candidate_name=deps.settings.candidate_name,
                    candidate_pitch=deps.settings.candidate_pitch,
                )
            except LLMError as exc:
                errors.append(f"compose failed for action {action.id}: {exc}")
                continue

            drafts.append(
                Draft(
                    action_id=action.id,
                    application_key=action.application_key,
                    to=app.last_contact_address,
                    subject=composed.subject,
                    body=composed.body,
                    rationale=composed.rationale,
                    in_reply_to=last_message.id if last_message else None,
                    thread_id=last_message.thread_id if last_message else None,
                )
            )

        return {"drafts": drafts, "executed": executed, "errors": errors}

    return draft


def _resolve_last_message(app: Application, state: GraphState) -> EmailMessage | None:
    # Prefer a message actually seen this run - it carries the real subject and body.
    for tm in state["triaged"]:
        if tm.message.thread_id in app.thread_ids:
            return tm.message

    # No new mail this run is exactly the situation a nudge exists for. Reconstruct
    # just enough from what reconcile persisted to let compose() build a sensible
    # "Re: ..." subject and address the right person - a graceful degrade, not a crash.
    if app.last_contact_address and app.last_inbound_message_id:
        thread_id = min(app.thread_ids) if app.thread_ids else app.key
        return EmailMessage(
            id=app.last_inbound_message_id,
            thread_id=thread_id,
            sender=app.last_contact_address,
            subject=f"{app.role or 'your role'} at {app.company or app.key}",
            received_at=app.last_inbound_at or app.first_seen_at,
        )
    return None
