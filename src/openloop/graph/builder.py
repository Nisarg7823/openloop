"""Wire the nodes into a graph, including the human-in-the-loop pause.

Linear up to ``plan``, then a conditional edge: nothing to draft skips straight to
``report`` (no point pausing a graph with nothing to approve), otherwise the approval
gate runs: ``draft -> review -> execute -> report``.
"""

from __future__ import annotations

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from openloop.graph.nodes.draft import make_draft_node
from openloop.graph.nodes.execute import make_execute_node
from openloop.graph.nodes.ingest import make_ingest_node
from openloop.graph.nodes.loops import make_loops_node
from openloop.graph.nodes.plan import make_plan_node
from openloop.graph.nodes.reconcile import make_reconcile_node
from openloop.graph.nodes.report import make_report_node
from openloop.graph.nodes.review import make_review_node
from openloop.graph.nodes.sync_discovered import make_sync_discovered_node
from openloop.graph.nodes.triage import make_triage_node
from openloop.graph.serde import make_serializer
from openloop.graph.state import Deps, GraphState


def _has_draftable_actions(state: GraphState) -> str:
    if any(action.kind.needs_draft for action in state["planned_actions"]):
        return "draft"
    return "report"


def _route_after_sync(state: GraphState) -> str:
    # outreach_only skips mail entirely: no ingest, no triage LLM calls, no reconcile.
    return "loops" if state["outreach_only"] else "ingest"


def build_graph(
    deps: Deps, checkpointer: BaseCheckpointSaver[str] | None = None
) -> CompiledStateGraph[GraphState, None, GraphState, GraphState]:
    graph: StateGraph[GraphState, None, GraphState, GraphState] = StateGraph(GraphState)

    graph.add_node("sync_discovered", make_sync_discovered_node(deps))
    graph.add_node("ingest", make_ingest_node(deps))
    graph.add_node("triage", make_triage_node(deps))
    graph.add_node("reconcile", make_reconcile_node(deps))
    graph.add_node("loops", make_loops_node(deps))
    graph.add_node("plan", make_plan_node(deps))
    graph.add_node("draft", make_draft_node(deps))
    graph.add_node("review", make_review_node(deps))
    graph.add_node("execute", make_execute_node(deps))
    graph.add_node("report", make_report_node(deps))

    graph.add_edge(START, "sync_discovered")
    graph.add_conditional_edges(
        "sync_discovered", _route_after_sync, {"ingest": "ingest", "loops": "loops"}
    )
    graph.add_edge("ingest", "triage")
    graph.add_edge("triage", "reconcile")
    graph.add_edge("reconcile", "loops")
    graph.add_edge("loops", "plan")
    graph.add_conditional_edges(
        "plan", _has_draftable_actions, {"draft": "draft", "report": "report"}
    )
    graph.add_edge("draft", "review")
    graph.add_edge("review", "execute")
    graph.add_edge("execute", "report")
    graph.add_edge("report", END)

    # interrupt() is mandatory: a checkpointer is required, or review raises
    # MISSING_CHECKPOINTER the moment it tries to pause.
    return graph.compile(checkpointer=checkpointer or InMemorySaver(serde=make_serializer()))
