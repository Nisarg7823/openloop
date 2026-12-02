"""The checkpointer's serializer, with every domain type that can appear in
``GraphState`` explicitly allowlisted.

Without this, LangGraph's default serializer warns on every custom Pydantic type it
checkpoints ("will be blocked in a future version") - and once that happens, a paused
run could fail to resume. Allowlisting beats the simpler ``allowed_msgpack_modules=True``
because it only trusts the specific types this graph actually produces, not anything a
checkpoint file might contain.
"""

from __future__ import annotations

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from openloop.domain.enums import (
    ActionKind,
    Category,
    Disposition,
    LoopKind,
    Stage,
    Urgency,
    Verdict,
)
from openloop.domain.models import (
    Application,
    BriefItem,
    DailyBrief,
    Draft,
    EmailMessage,
    ExecutionResult,
    OpenLoop,
    PlannedAction,
    ReviewDecision,
    StageChange,
    TriagedMessage,
    TriageResult,
)

_ALLOWED_TYPES = (
    Category,
    Stage,
    LoopKind,
    ActionKind,
    Urgency,
    Verdict,
    Disposition,
    EmailMessage,
    TriageResult,
    TriagedMessage,
    Application,
    OpenLoop,
    PlannedAction,
    Draft,
    ReviewDecision,
    ExecutionResult,
    StageChange,
    BriefItem,
    DailyBrief,
)


def make_serializer() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=list(_ALLOWED_TYPES))
