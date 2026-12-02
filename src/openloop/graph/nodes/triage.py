"""Classify each inbound message. One bad message must not kill the run."""

from __future__ import annotations

from typing import Any

from openloop.domain.models import TriagedMessage
from openloop.graph.state import Deps, GraphNode, GraphState


def make_triage_node(deps: Deps) -> GraphNode:
    def triage(state: GraphState) -> dict[str, Any]:
        triaged: list[TriagedMessage] = []
        errors: list[str] = []

        for message in state["raw_messages"]:
            if message.is_outbound:
                continue  # nothing to classify about our own mail
            try:
                result = deps.llm.triage(message)
            except Exception as exc:  # noqa: BLE001 - degrade, don't crash the run
                errors.append(f"triage failed for message {message.id}: {exc}")
                continue
            triaged.append(TriagedMessage(message=message, triage=result))

        return {"triaged": triaged, "errors": errors}

    return triage
