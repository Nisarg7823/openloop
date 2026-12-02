"""Limits on what the agent is allowed to do to the outside world, independent of what
it plans. Pure functions: policy decides, nodes carry out.
"""

from __future__ import annotations

import re

from openloop.config import GuardrailSettings
from openloop.domain.models import PlannedAction


def screen_recipient(address: str, guardrails: GuardrailSettings) -> str | None:
    """None when the address is fine to send to; otherwise the reason it was blocked.

    Nudging a no-reply address is the classic embarrassing bug this exists to prevent.
    """
    lowered = address.lower().strip()
    _, _, domain = lowered.rpartition("@")

    for blocked in guardrails.blocked_domains:
        if domain == blocked.lower() or domain.endswith(f".{blocked.lower()}"):
            return f"domain '{domain}' is blocked"

    for fragment in guardrails.blocked_address_fragments:
        if fragment.lower() in lowered:
            return f"address contains blocked fragment '{fragment}'"

    return None


def cap_actions(
    actions: list[PlannedAction], limit: int
) -> tuple[list[PlannedAction], list[PlannedAction]]:
    """Split into (allowed, deferred), preserving the caller's priority order.

    A runaway agent that mails forty companies in one morning is worse than one that
    mails five - callers pass actions already sorted by priority, highest first, so
    the cut lands on the least urgent ones.
    """
    if limit < 0:
        raise ValueError("limit must not be negative")
    return actions[:limit], actions[limit:]


# Deliberately simple: good enough to keep an obvious address or phone number out of
# shared demo output and logs, not a general PII scrubber.
_EMAIL_PATTERN = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE_PATTERN = re.compile(r"(?:\+?\d[\d\-. ]{7,}\d)")


def redact(text: str) -> str:
    """Mask anything that looks like an email address or a phone number."""
    text = _EMAIL_PATTERN.sub("[redacted-email]", text)
    return _PHONE_PATTERN.sub("[redacted-phone]", text)
