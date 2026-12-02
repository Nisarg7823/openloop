"""Gmail adapter. Google imports are deferred into methods: importing this module must
not require the ``gmail`` extra, or ``openloop --help`` breaks for anyone who hasn't
installed it.
"""

from __future__ import annotations

import base64
import re
from email import utils as email_utils
from email.message import EmailMessage as MimeMessage
from email.utils import parseaddr
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openloop.domain.models import EmailMessage
from openloop.providers.mail.base import MailError

if TYPE_CHECKING:
    from datetime import datetime

# Drafts need modify; never request the full-mailbox https://mail.google.com/ scope.
_SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]

_INSTALL_HINT = (
    "Gmail support needs the 'gmail' extra: pip install -e '.[gmail]' "
    "(or run `openloop init` after installing it)."
)


class GmailProvider:
    def __init__(
        self, credentials_path: Path, token_path: Path, candidate_email: str, query: str = ""
    ) -> None:
        self._credentials_path = credentials_path
        self._token_path = token_path
        self._candidate_email = candidate_email.lower()
        # Narrows the search (e.g. to a label) on top of the date filter fetch() adds.
        # Left empty, this searches the whole mailbox - which is why the plan strongly
        # recommends narrowing it (e.g. OPENLOOP_MAIL__QUERY="label:job-search").
        self._query = query.strip()
        self._service_cache: Any = None

    def fetch(self, since: datetime, limit: int) -> list[EmailMessage]:
        service = self._service()
        # after: is day-granular. Querying one day wider and filtering precisely in
        # Python avoids silently dropping mail received earlier today.
        query_since = since.date().isoformat()
        query = f"{self._query} after:{query_since}".strip()

        messages: list[EmailMessage] = []
        request = service.users().messages().list(userId="me", q=query, maxResults=limit)
        while request is not None and len(messages) < limit:
            response = request.execute()
            for ref in response.get("messages", []):
                raw = (
                    service.users()
                    .messages()
                    .get(userId="me", id=ref["id"], format="full")
                    .execute()
                )
                parsed = self._to_domain(raw)
                if parsed.received_at >= since:
                    messages.append(parsed)
            request = service.users().messages().list_next(request, response)
        messages.sort(key=lambda m: m.received_at)
        return messages[:limit]

    def create_draft(
        self,
        *,
        to: str,
        subject: str,
        body: str,
        thread_id: str | None = None,
        in_reply_to: str | None = None,
    ) -> str:
        service = self._service()
        raw = self._build_mime(to=to, subject=subject, body=body, in_reply_to=in_reply_to)
        payload: dict[str, Any] = {"message": {"raw": raw}}
        if thread_id:
            payload["message"]["threadId"] = thread_id
        result = service.users().drafts().create(userId="me", body=payload).execute()
        return str(result["id"])

    def send(
        self,
        *,
        to: str,
        subject: str,
        body: str,
        thread_id: str | None = None,
        in_reply_to: str | None = None,
    ) -> str:
        service = self._service()
        raw = self._build_mime(to=to, subject=subject, body=body, in_reply_to=in_reply_to)
        payload: dict[str, Any] = {"raw": raw}
        if thread_id:
            payload["threadId"] = thread_id
        result = service.users().messages().send(userId="me", body=payload).execute()
        return str(result["id"])

    # ------------------------------------------------------------------- internals

    def _service(self) -> Any:
        if self._service_cache is not None:
            return self._service_cache
        try:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from google_auth_oauthlib.flow import InstalledAppFlow
            from googleapiclient.discovery import build
        except ImportError as exc:
            raise MailError(_INSTALL_HINT) from exc

        creds = None
        if self._token_path.is_file():
            creds = Credentials.from_authorized_user_file(str(self._token_path), _SCOPES)
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                if not self._credentials_path.is_file():
                    raise MailError(
                        f"no Gmail credentials at {self._credentials_path}. {_INSTALL_HINT}"
                    )
                flow = InstalledAppFlow.from_client_secrets_file(
                    str(self._credentials_path), _SCOPES
                )
                creds = flow.run_local_server(port=0)
            self._token_path.parent.mkdir(parents=True, exist_ok=True)
            self._token_path.write_text(creds.to_json())

        self._service_cache = build("gmail", "v1", credentials=creds)
        return self._service_cache

    def _to_domain(self, raw: dict[str, Any]) -> EmailMessage:
        headers = {h["name"].lower(): h["value"] for h in raw.get("payload", {}).get("headers", [])}
        display_name, address = parseaddr(headers.get("from", ""))
        label_ids = raw.get("labelIds", [])

        received_at = None
        if date_header := headers.get("date"):
            parsed = email_utils.parsedate_to_datetime(date_header)
            if parsed is not None:
                received_at = parsed
        if received_at is None:
            # internalDate is epoch milliseconds, always present, and the reliable fallback
            # when the Date header is missing or malformed.
            from datetime import UTC, datetime

            received_at = datetime.fromtimestamp(int(raw["internalDate"]) / 1000, tz=UTC)

        is_outbound = "SENT" in label_ids or address.lower() == self._candidate_email

        return EmailMessage(
            id=raw["id"],
            thread_id=raw.get("threadId", raw["id"]),
            sender=address,
            sender_name=display_name,
            recipients=tuple(a for _, a in email_utils.getaddresses([headers.get("to", "")]) if a),
            subject=headers.get("subject", ""),
            body=self._decode_body(raw.get("payload", {})),
            received_at=received_at,
            is_outbound=is_outbound,
            labels=tuple(label_ids),
        )

    @staticmethod
    def _decode_body(payload: dict[str, Any]) -> str:
        plain, html = GmailProvider._walk_mime(payload)
        if plain is not None:
            return plain
        if html is not None:
            # Crude de-tagging: good enough for triage, which only needs the gist.
            text = re.sub(r"<[^>]+>", " ", html)
            return re.sub(r"\s+", " ", text).strip()
        return ""

    @staticmethod
    def _walk_mime(part: dict[str, Any]) -> tuple[str | None, str | None]:
        mime_type = part.get("mimeType", "")
        body_data = part.get("body", {}).get("data")

        if mime_type == "text/plain" and body_data:
            return GmailProvider._decode_part(body_data), None
        if mime_type == "text/html" and body_data:
            return None, GmailProvider._decode_part(body_data)

        plain: str | None = None
        html: str | None = None
        for sub in part.get("parts", []):
            sub_plain, sub_html = GmailProvider._walk_mime(sub)
            plain = plain or sub_plain
            html = html or sub_html
        return plain, html

    @staticmethod
    def _decode_part(data: str) -> str:
        padded = data + "=" * (-len(data) % 4)
        return base64.urlsafe_b64decode(padded).decode("utf-8", errors="replace")

    @staticmethod
    def _build_mime(*, to: str, subject: str, body: str, in_reply_to: str | None = None) -> str:
        message = MimeMessage()
        message["To"] = to
        message["Subject"] = subject
        if in_reply_to:
            message["In-Reply-To"] = in_reply_to
            message["References"] = in_reply_to
        message.set_content(body)
        return base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
