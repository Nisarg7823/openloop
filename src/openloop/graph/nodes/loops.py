"""Pure pass-through to the policy layer. Runs over the whole live pipeline, not just
this run's delta - a conversation can go cold without any new mail arriving today.
"""

from __future__ import annotations

from typing import Any

from openloop.graph.state import Deps, GraphNode, GraphState
from openloop.policy.cadence import detect_loops


def make_loops_node(deps: Deps) -> GraphNode:
    def loops(state: GraphState) -> dict[str, Any]:
        apps = deps.repo.list_all(include_terminal=False)
        detected = detect_loops(apps, deps.settings.cadence, state["now"])
        return {"open_loops": detected}

    return loops
