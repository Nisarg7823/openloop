from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from openloop.providers.mail.base import MailError, MailProvider
from openloop.providers.mail.fixture import FixtureMailProvider
from openloop.providers.mail.gmail import GmailProvider

FIXTURE_PATH = Path(__file__).parent.parent / "fixtures" / "inbox.json"
NOW = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)


@pytest.fixture
def provider() -> FixtureMailProvider:
    return FixtureMailProvider(FIXTURE_PATH, now=NOW)


def test_fixture_loads_twelve_messages(provider: FixtureMailProvider) -> None:
    assert len(provider.fetch(NOW - timedelta(days=365), limit=100)) == 12


def test_relative_dates_land_in_the_right_order(provider: FixtureMailProvider) -> None:
    messages = {m.id: m for m in provider.fetch(NOW - timedelta(days=365), limit=100)}

    assert messages["m-driftwood-1"].received_at < messages["m-driftwood-2"].received_at
    assert messages["m-driftwood-2"].received_at < messages["m-driftwood-3"].received_at
    assert messages["m-vectorly-1"].received_at < messages["m-vectorly-2"].received_at

    # days_ago converts against the injected `now`, not wall-clock time.
    assert messages["m-recruiter-1"].received_at == NOW - timedelta(days=1.2)
    assert messages["m-heliostat-1"].received_at == NOW - timedelta(days=1.8)


def test_since_filters_out_older_mail(provider: FixtureMailProvider) -> None:
    recent = provider.fetch(NOW - timedelta(days=5), limit=100)
    recent_ids = {m.id for m in recent}

    assert "m-recruiter-1" in recent_ids  # 1.2 days old
    assert "m-paloma-1" in recent_ids  # 4.1 days old
    assert "m-vectorly-1" not in recent_ids  # 11 days old
    assert "m-driftwood-1" not in recent_ids  # 46 days old


def test_fetch_respects_limit(provider: FixtureMailProvider) -> None:
    assert len(provider.fetch(NOW - timedelta(days=365), limit=3)) == 3


def test_outbound_messages_are_included(provider: FixtureMailProvider) -> None:
    messages = provider.fetch(NOW - timedelta(days=365), limit=100)
    outbound = [m for m in messages if m.is_outbound]
    assert {m.id for m in outbound} == {"m-vectorly-2", "m-driftwood-2", "m-driftwood-3"}


def test_northbeam_deadline_is_computed_relative_to_now(provider: FixtureMailProvider) -> None:
    northbeam = next(
        m for m in provider.fetch(NOW - timedelta(days=365), limit=100) if m.id == "m-northbeam-1"
    )
    expected_date = (NOW + timedelta(hours=36)).date().isoformat()
    assert expected_date in northbeam.body
    assert "{deadline}" not in northbeam.body


def test_send_and_create_draft_are_recorded(provider: FixtureMailProvider) -> None:
    sent_ref = provider.send(to="a@example.com", subject="Hi", body="Body")
    draft_ref = provider.create_draft(to="b@example.com", subject="Hi", body="Body")

    expected_sent = {
        "to": "a@example.com",
        "subject": "Hi",
        "body": "Body",
        "thread_id": None,
        "in_reply_to": None,
    }
    expected_draft = {**expected_sent, "to": "b@example.com"}
    assert provider.sent == [expected_sent]
    assert provider.drafts == [expected_draft]
    assert sent_ref != draft_ref


def test_missing_fixture_file_raises_mail_error(tmp_path: Path) -> None:
    with pytest.raises(MailError, match="not found"):
        FixtureMailProvider(tmp_path / "missing.json")


def test_bad_json_raises_mail_error(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text("{not valid json")
    with pytest.raises(MailError, match="not valid JSON"):
        FixtureMailProvider(path)


def test_message_without_timestamp_raises_mail_error(tmp_path: Path) -> None:
    path = tmp_path / "inbox.json"
    message = {"id": "m-1", "thread_id": "t-1", "sender": "a@b.com"}
    path.write_text(json.dumps({"messages": [message]}))
    with pytest.raises(MailError, match="no timestamp"):
        FixtureMailProvider(path)


def test_both_adapters_satisfy_mail_provider_protocol(provider: FixtureMailProvider) -> None:
    gmail = GmailProvider(Path(".secrets/credentials.json"), Path(".secrets/token.json"), "")
    assert isinstance(provider, MailProvider)
    assert isinstance(gmail, MailProvider)


def test_gmail_fetch_combines_configured_query_with_the_date_filter() -> None:
    # The whole point of OPENLOOP_MAIL__QUERY (e.g. a label) is to narrow the search -
    # if fetch() ignores it, the setting is dead and every run searches the whole mailbox.
    gmail = GmailProvider(
        Path(".secrets/credentials.json"),
        Path(".secrets/token.json"),
        "",
        query="label:job-search",
    )
    captured: dict[str, str] = {}

    class _Request:
        def execute(self) -> dict[str, object]:
            return {"messages": []}

    class _FakeMessages:
        def list(self, *, userId: str, q: str, maxResults: int) -> _Request:  # noqa: N803
            captured["q"] = q
            return _Request()

        def list_next(self, *_args: object, **_kwargs: object) -> None:
            return None

    class _FakeUsers:
        def messages(self) -> _FakeMessages:
            return _FakeMessages()

    class _FakeService:
        def users(self) -> _FakeUsers:
            return _FakeUsers()

    gmail._service_cache = _FakeService()
    gmail.fetch(NOW, 10)

    assert captured["q"] == f"label:job-search after:{NOW.date().isoformat()}"


def test_import_mail_package_succeeds_without_gmail_extra() -> None:
    # A clean subprocess, not just "the module is already imported here", proves the
    # import graph itself has no eager google-api dependency.
    result = subprocess.run(
        [sys.executable, "-I", "-c", "import openloop.providers.mail; print('ok')"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "ok" in result.stdout
