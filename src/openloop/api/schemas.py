"""Request/response shapes the API needs beyond the domain models themselves -
``Application``/``JobSearchRow``/``DailyBrief`` etc. are already Pydantic and get
used directly.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel

from openloop.domain.models import DailyBrief


class RunRequest(BaseModel):
    mode: Literal["run", "outreach"] = "run"
    once: bool = False
    # Auto-approves every draft. Same rule as the CLI's --yes: only works under
    # dry_run, so there is no way to both skip review and send real mail.
    yes: bool = False


class ReviewDecisionInput(BaseModel):
    verdict: Literal["approve", "edit", "reject", "defer"]
    edited_body: str | None = None
    comment: str | None = None


class ResumeRequest(BaseModel):
    decisions: dict[str, ReviewDecisionInput]


class RunResult(BaseModel):
    run_id: str
    status: Literal["completed", "paused"]
    brief: DailyBrief | None = None
    # The raw interrupt payload: one dict per draft awaiting review (action_id,
    # company, role, subject, body, rationale, why).
    drafts: list[dict[str, Any]] | None = None


class JobSearchEntryUpdate(BaseModel):
    contact_email: str | None = None
    status: str | None = None
