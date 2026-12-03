"""A deterministic, keyword-based LLM client.

Not a mock - a real implementation of the port. It earns its place three ways: the
repo runs with no API key, tests assert on pipeline behaviour instead of mocked model
calls, and it is a baseline - if a real model doesn't beat keyword matching on your own
inbox, that's worth knowing (see ``scripts/eval_triage.py`` in Phase 9).
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time

from openloop.domain.enums import Category, Fit, Urgency
from openloop.domain.models import (
    Application,
    DraftBody,
    EmailMessage,
    FitResult,
    JobPosting,
    JobSearchCriteria,
    TriageResult,
)

# Ordered specific-before-generic. First match wins, so a message that could plausibly
# fit two categories gets the one implying the furthest stage in the funnel.
_KEYWORD_RULES: tuple[tuple[Category, tuple[str, ...]], ...] = (
    (
        Category.IRRELEVANT,
        (
            "new jobs matching",
            "new jobs that match",
            "jobs matching",
            "job alert",
            "unsubscribe",
            "weekly digest",
            "recommended jobs for you",
            "jobs recommended for you",
        ),
    ),
    (
        Category.OFFER,
        (
            "extend you an offer",
            "extend an offer",
            "pleased to offer you",
            "excited to offer you",
            "formal offer",
            "offer letter",
            "we are offering you the position",
            "we'd like to offer you",
        ),
    ),
    (
        Category.REJECTION,
        (
            "move forward with other candidates",
            "decided not to move forward",
            "will not be moving forward",
            "other candidates whose",
            "decided to pursue other candidates",
            "unable to offer you the position",
        ),
    ),
    (
        Category.ASSESSMENT_TASK,
        (
            "take-home assessment",
            "take home assessment",
            "coding challenge",
            "technical assessment",
            "online assessment",
            "complete a short take-home",
            "complete the following assessment",
        ),
    ),
    (
        Category.INTERVIEW_INVITE,
        (
            "interview invite",
            "first-round interview",
            "next round interview",
            "move forward with a first-round interview",
            "move forward with an interview",
            "schedule an interview",
            "phone interview",
            "onsite interview",
            "technical interview",
            "like to interview you",
            "interview process",
        ),
    ),
    (
        Category.SCHEDULING,
        (
            # Deliberately narrow, scheduling-mechanics phrases. A broad "schedule"
            # keyword would wrongly catch "before we schedule the next round" in a
            # needs_info email that is really asking for information first.
            "confirm the time",
            "what time works",
            "propose a time",
            "reschedule",
            "calendly",
            "move our call",
            "available for a call at",
            "let's find a time",
            "pick a time that works",
        ),
    ),
    (
        Category.NEEDS_INFO,
        (
            "notice period",
            "expected compensation",
            "compensation range",
            "expected salary",
            "salary expectations",
            "open to relocating",
            "relocation",
            "before we schedule the next round",
        ),
    ),
    (
        Category.APPLICATION_ACK,
        (
            "thanks for applying",
            "thank you for applying",
            "received your application",
            "application is under review",
            "currently reviewing your application",
            "received your resume",
        ),
    ),
    (
        Category.RECRUITER_OUTREACH,
        (
            "open to a quick call",
            "open to a call",
            "came across your profile",
            "would love to connect",
            "exciting opportunity",
            "open to new opportunities",
            "quick chat about",
            "reaching out because",
        ),
    ),
)

_REQUIRES_REPLY: dict[Category, bool] = {
    Category.RECRUITER_OUTREACH: True,
    Category.APPLICATION_ACK: False,
    Category.INTERVIEW_INVITE: True,
    Category.ASSESSMENT_TASK: True,
    Category.SCHEDULING: True,
    Category.NEEDS_INFO: True,
    Category.REJECTION: False,
    Category.OFFER: True,
    Category.IRRELEVANT: False,
}

_URGENCY: dict[Category, Urgency] = {
    Category.RECRUITER_OUTREACH: Urgency.NORMAL,
    Category.APPLICATION_ACK: Urgency.LOW,
    Category.INTERVIEW_INVITE: Urgency.NORMAL,
    Category.ASSESSMENT_TASK: Urgency.HIGH,
    Category.SCHEDULING: Urgency.NORMAL,
    Category.NEEDS_INFO: Urgency.NORMAL,
    Category.REJECTION: Urgency.LOW,
    Category.OFFER: Urgency.HIGH,
    Category.IRRELEVANT: Urgency.LOW,
}

# Rule hit: 0.86. Unmatched fallback: 0.4, which sits below the default
# min_triage_confidence (0.55) so unclassifiable mail correctly escalates to a human
# instead of being silently mis-acted on.
_CONFIDENCE_RULE_HIT = 0.86
_CONFIDENCE_FALLBACK = 0.4

_NOREPLY_FRAGMENTS = ("noreply", "no-reply", "donotreply", "do-not-reply", "mailer-daemon")

# Nothing is waiting on a reply from an automated sender, whatever the wording implies.
_NOREPLY_DOWNGRADES = {Category.RECRUITER_OUTREACH, Category.SCHEDULING, Category.NEEDS_INFO}

_SIGNOFF_WORDS = frozenset(
    {
        "regards",
        "best",
        "best regards",
        "warm regards",
        "kind regards",
        "sincerely",
        "thanks",
        "thank you",
        "cheers",
        "respectfully",
        "yours truly",
    }
)

# Stripped from a signature's company line: "Northbeam Labs Engineering" -> "Northbeam Labs",
# "Talent, Tessellate" -> "Tessellate" (via comma-splitting, so these never apply there).
_ORG_NOISE_TOKENS = frozenset(
    {
        "talent",
        "recruiting",
        "recruiter",
        "careers",
        "team",
        "engineering",
        "hr",
        "the",
        "inc",
        "ltd",
        "pvt",
        "llc",
    }
)

_DOMAIN_NOISE_LABELS = frozenset(
    {
        "www",
        "mail",
        "careers",
        "jobs",
        "talent",
        "hr",
        "no-reply",
        "noreply",
        "com",
        "io",
        "co",
        "net",
        "org",
        "ai",
    }
)

_SENIORITY = r"(?:Senior|Staff|Principal|Lead|Junior|Associate)"
_LEVEL = r"(?:I{1,3}|IV|V|[1-5])"
_ROLE_PATTERN = re.compile(
    rf"(?:{_SENIORITY}\s+)?(?:[A-Z][\w/+-]*\s+){{0,3}}(?:Engineer|Developer)(?:\s+{_LEVEL})?\b"
)
_ISO_DATE_PATTERN = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")


class StubLLM:
    def triage(self, message: EmailMessage) -> TriageResult:
        category, rule_hit, matched_phrase = _classify(f"{message.subject}\n{message.body}")

        downgraded = False
        if _looks_like_noreply(message.sender) and category in _NOREPLY_DOWNGRADES:
            category = Category.APPLICATION_ACK
            downgraded = True

        if category is Category.IRRELEVANT:
            company, role, deadline = None, None, None
        else:
            company = _extract_company(message)
            role = _extract_role(message)
            deadline = (
                _extract_deadline(message.body) if category is Category.ASSESSMENT_TASK else None
            )

        return TriageResult(
            category=category,
            confidence=_CONFIDENCE_RULE_HIT if rule_hit else _CONFIDENCE_FALLBACK,
            company=company,
            role=role,
            requires_reply=False if downgraded else _REQUIRES_REPLY[category],
            urgency=_URGENCY[category],
            deadline=deadline,
            summary=_summarize(message.body),
            reasoning=_explain(rule_hit, downgraded, matched_phrase, category),
        )

    def compose(
        self,
        *,
        instruction: str,
        application: Application,
        last_message: EmailMessage | None,
        candidate_name: str,
        candidate_pitch: str,
    ) -> DraftBody:
        company = application.company or "there"
        role = application.role
        contact = (
            last_message.sender_name.split()[0]
            if last_message and last_message.sender_name
            else "there"
        )
        subject = _reply_subject(last_message, application)
        pitch_line = (
            candidate_pitch.strip().splitlines()[0].strip() if candidate_pitch.strip() else ""
        )

        instruction_lower = instruction.lower()
        is_cold_outreach = "outreach" in instruction_lower
        is_follow_up = "follow" in instruction_lower or "nudge" in instruction_lower

        if is_cold_outreach:
            body = _cold_outreach_body(contact, candidate_name, company, role, pitch_line)
            rationale = (
                "Cold outreach using the three-part structure: understood the role, "
                "relevant work, one specific ask."
            )
        elif is_follow_up and application.follow_ups_sent >= 1:
            body = _second_nudge_body(contact, candidate_name, company, role)
            rationale = "Second follow-up: kept it short and gave them an explicit easy out."
        elif is_follow_up:
            body = _first_nudge_body(contact, candidate_name, company, role, pitch_line)
            rationale = "First follow-up: offered something concrete, not only a status check."
        else:
            body = _full_reply_body(contact, candidate_name, company, role, pitch_line)
            rationale = "Reply to inbound message using the three-part outreach structure."

        return DraftBody(subject=subject, body=body, rationale=rationale)

    def judge_fit(
        self, posting: JobPosting, profile: str, criteria: JobSearchCriteria
    ) -> FitResult:
        if posting.company.lower() in {c.lower() for c in criteria.avoid_companies}:
            return FitResult(fit=Fit.CHECK, reason="avoid-listed company")

        role_lower = posting.role.lower()
        matched_role = next(
            (role for role in criteria.target_roles if role.lower() in role_lower), None
        )
        role_match = matched_role is not None

        location_lower = (posting.location or "").lower()
        location_match = (
            not criteria.target_locations
            or posting.location is None
            or any(loc.lower() in location_lower for loc in criteria.target_locations)
        )

        if role_match and location_match:
            return FitResult(fit=Fit.STRONG, reason=f'matched target role "{matched_role}"')
        if role_match and not location_match:
            return FitResult(
                fit=Fit.GOOD, reason=f'matched target role "{matched_role}", but location differs'
            )
        return FitResult(fit=Fit.CHECK, reason="no target-role keyword matched")


# --------------------------------------------------------------------------- triage


def _classify(text: str) -> tuple[Category, bool, str | None]:
    lowered = text.lower()
    for category, phrases in _KEYWORD_RULES:
        for phrase in phrases:
            if phrase in lowered:
                return category, True, phrase
    return Category.RECRUITER_OUTREACH, False, None


def _looks_like_noreply(sender: str) -> bool:
    lowered = sender.lower()
    return any(fragment in lowered for fragment in _NOREPLY_FRAGMENTS)


def _is_signoff_only(line: str) -> bool:
    return line.strip().rstrip(",.").lower() in _SIGNOFF_WORDS


def _strip_noise_tokens(text: str) -> str:
    words = text.split()
    while words and words[-1].strip(".,").lower() in _ORG_NOISE_TOKENS:
        words.pop()
    while words and words[0].strip(".,").lower() in _ORG_NOISE_TOKENS:
        words.pop(0)
    return " ".join(words)


def _from_signature(body: str) -> str | None:
    """The signature block is where company names actually live."""
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    tail = lines[-4:] if len(lines) >= 4 else lines
    for line in reversed(tail):
        if _is_signoff_only(line):
            continue
        if "," in line:
            candidate = line.rsplit(",", 1)[-1].strip()
            return candidate or None
        stripped = _strip_noise_tokens(line)
        if stripped and stripped != line:
            return stripped
        # A substantive line with neither a comma nor a noise token has no structural
        # signal of being an org name - stop rather than keep climbing into body text.
        return None
    return None


def _looks_like_personal_name(text: str) -> bool:
    words = text.split()
    return len(words) == 2 and all(
        w.isalpha() and w[:1].isupper() and w[1:].islower() for w in words
    )


def _clean_domain(domain: str) -> str:
    labels = [label for label in domain.split(".") if label.lower() not in _DOMAIN_NOISE_LABELS]
    if not labels:
        return domain
    return labels[0].capitalize()


def _extract_company(message: EmailMessage) -> str | None:
    if candidate := _from_signature(message.body):
        return candidate
    # A bare personal name (e.g. "Priya Nair") is not a company - fall through to the domain.
    if message.sender_name and not _looks_like_personal_name(message.sender_name):
        return message.sender_name
    return _clean_domain(message.sender_domain) or None


def _extract_role(message: EmailMessage) -> str | None:
    for text in (message.subject, message.body):
        if match := _ROLE_PATTERN.search(text):
            return re.sub(r"\s+", " ", match.group()).strip()
    return None


def _extract_deadline(body: str) -> datetime | None:
    if match := _ISO_DATE_PATTERN.search(body):
        # Date-only mentions default to end of day: a reasonable reading of "by <date>"
        # that doesn't require the sender to have written a time.
        return datetime.combine(date.fromisoformat(match.group()), time(23, 59), tzinfo=UTC)
    return None


def _summarize(body: str, limit: int = 240) -> str:
    collapsed = " ".join(body.split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[:limit].rstrip() + "..."


def _explain(
    rule_hit: bool, downgraded: bool, matched_phrase: str | None, category: Category
) -> str:
    if downgraded:
        return (
            f'stub rule matched "{matched_phrase}"; downgraded because the sender looks automated'
        )
    if rule_hit:
        return f'stub rule matched "{matched_phrase}"'
    return f"no keyword rule matched; defaulting to {category.value} at low confidence"


# -------------------------------------------------------------------------- compose


def _reply_subject(last_message: EmailMessage | None, application: Application) -> str:
    if last_message and last_message.subject:
        subject = last_message.subject
        return subject if subject.lower().startswith("re:") else f"Re: {subject}"
    target = application.company or application.key
    return f"Following up - {target}"


def _first_nudge_body(
    contact: str, candidate_name: str, company: str, role: str | None, pitch_line: str
) -> str:
    role_phrase = f" for the {role} role" if role else ""
    pitch_sentence = f" {pitch_line}" if pitch_line else ""
    return (
        f"Hi {contact},\n\n"
        f"Wanted to check in on my application{role_phrase} at {company} - still very interested."
        f"{pitch_sentence}\n\n"
        "Happy to share anything else that would help on your end.\n\n"
        f"Best,\n{candidate_name}"
    )


def _second_nudge_body(contact: str, candidate_name: str, company: str, role: str | None) -> str:
    role_phrase = f" for the {role} role" if role else ""
    return (
        f"Hi {contact},\n\n"
        f"Following up once more on my application{role_phrase} at {company}. "
        "Totally understand if priorities have shifted on your end - just let me know "
        "either way so I can plan accordingly.\n\n"
        f"Best,\n{candidate_name}"
    )


def _cold_outreach_body(
    contact: str, candidate_name: str, company: str, role: str | None, pitch_line: str
) -> str:
    role_phrase = f" the {role} role at {company}" if role else f" opportunities at {company}"
    pitch_sentence = f" {pitch_line}" if pitch_line else ""
    return (
        f"Hi {contact},\n\n"
        f"I came across{role_phrase} and wanted to reach out directly.{pitch_sentence}\n\n"
        "Would you be open to a short call this week to talk through the role?\n\n"
        f"Best,\n{candidate_name}"
    )


def _full_reply_body(
    contact: str, candidate_name: str, company: str, role: str | None, pitch_line: str
) -> str:
    role_phrase = f" the {role} role at {company}" if role else f" the role at {company}"
    pitch_sentence = f" {pitch_line}" if pitch_line else ""
    return (
        f"Hi {contact},\n\n"
        f"Thanks for reaching out about{role_phrase}.{pitch_sentence}\n\n"
        "Would love to find a short call this week to talk through next steps, "
        "whenever suits you.\n\n"
        f"Best,\n{candidate_name}"
    )
