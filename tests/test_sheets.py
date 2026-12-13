from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from openloop.config import Settings
from openloop.domain.enums import Fit
from openloop.domain.models import JobSearchRow
from openloop.providers.sheets import build_sheets_provider
from openloop.providers.sheets.base import SheetsProvider
from openloop.providers.sheets.database import DatabaseSheetsProvider
from openloop.providers.sheets.fixture import InMemorySheetsProvider
from openloop.providers.sheets.google import GoogleSheetsProvider

NOW = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)


@pytest.fixture
def provider() -> InMemorySheetsProvider:
    return InMemorySheetsProvider()


def test_append_then_list_round_trips(provider: InMemorySheetsProvider) -> None:
    row = JobSearchRow(
        company="Acme",
        fit=Fit.GOOD,
        why_it_fits="x",
        source="web",
        link="https://x",
        date_added=NOW,
    )
    provider.append_row(row)
    assert provider.list_rows() == [row]


def test_update_status_changes_only_the_matching_row(provider: InMemorySheetsProvider) -> None:
    row_a = JobSearchRow(
        company="Acme",
        fit=Fit.GOOD,
        why_it_fits="x",
        source="web",
        link="https://a",
        date_added=NOW,
    )
    row_b = JobSearchRow(
        company="Beta",
        fit=Fit.STRONG,
        why_it_fits="y",
        source="web",
        link="https://b",
        date_added=NOW,
    )
    provider.append_row(row_a)
    provider.append_row(row_b)

    provider.update_status(link="https://a", status="sent")

    rows = {r.link: r.status for r in provider.list_rows()}
    assert rows["https://a"] == "sent"
    assert rows["https://b"] == "new"


def test_update_status_is_a_noop_when_no_row_matches(provider: InMemorySheetsProvider) -> None:
    row = JobSearchRow(
        company="Acme",
        fit=Fit.GOOD,
        why_it_fits="x",
        source="web",
        link="https://a",
        date_added=NOW,
    )
    provider.append_row(row)
    provider.update_status(link="https://missing", status="sent")
    assert provider.list_rows() == [row]


def test_both_sheets_adapters_satisfy_protocol() -> None:
    assert isinstance(InMemorySheetsProvider(), SheetsProvider)
    assert isinstance(
        GoogleSheetsProvider(
            Path(".secrets/credentials.json"), Path(".secrets/token.json"), "sheet-id", "tab"
        ),
        SheetsProvider,
    )


# ------------------------------------------------------------- database provider


@pytest.fixture
def database_provider() -> DatabaseSheetsProvider:
    return DatabaseSheetsProvider("sqlite:///:memory:")


def test_database_sheets_provider_satisfies_protocol(
    database_provider: DatabaseSheetsProvider,
) -> None:
    assert isinstance(database_provider, SheetsProvider)


def test_database_provider_append_then_list_round_trips(
    database_provider: DatabaseSheetsProvider,
) -> None:
    row = JobSearchRow(
        company="Acme",
        fit=Fit.GOOD,
        why_it_fits="x",
        source="web",
        link="https://x",
        date_added=NOW,
    )
    database_provider.append_row(row)
    assert database_provider.list_rows() == [row]


def test_database_provider_update_status_changes_only_the_matching_row(
    database_provider: DatabaseSheetsProvider,
) -> None:
    row_a = JobSearchRow(
        company="Acme",
        fit=Fit.GOOD,
        why_it_fits="x",
        source="web",
        link="https://a",
        date_added=NOW,
    )
    row_b = JobSearchRow(
        company="Beta",
        fit=Fit.STRONG,
        why_it_fits="y",
        source="web",
        link="https://b",
        date_added=NOW,
    )
    database_provider.append_row(row_a)
    database_provider.append_row(row_b)

    database_provider.update_status(link="https://a", status="sent")

    rows = {r.link: r.status for r in database_provider.list_rows()}
    assert rows["https://a"] == "sent"
    assert rows["https://b"] == "new"


def test_build_sheets_provider_database_option(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{tmp_path / 'openloop.db'}",
        job_search={"sheets_provider": "database"},
    )
    assert isinstance(build_sheets_provider(settings), DatabaseSheetsProvider)


def test_google_sheets_provider_requests_only_the_sheets_scope_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    monkeypatch.setattr(
        "openloop.providers.sheets.google.build_credentials",
        lambda creds_path, token_path, scopes: captured.setdefault("scopes", scopes) and None,
    )
    monkeypatch.setattr("googleapiclient.discovery.build", lambda *args, **kwargs: object())

    provider = GoogleSheetsProvider(
        Path(".secrets/credentials.json"), Path(".secrets/token.json"), "sheet-id", "tab"
    )
    provider._service()

    from openloop.providers.google_auth import GMAIL_SCOPE, SHEETS_SCOPE

    assert captured["scopes"] == [SHEETS_SCOPE]
    assert GMAIL_SCOPE not in captured["scopes"]  # type: ignore[operator]


def test_google_sheets_provider_also_requests_gmail_scope_when_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    monkeypatch.setattr(
        "openloop.providers.sheets.google.build_credentials",
        lambda creds_path, token_path, scopes: captured.setdefault("scopes", scopes) and None,
    )
    monkeypatch.setattr("googleapiclient.discovery.build", lambda *args, **kwargs: object())

    from openloop.providers.google_auth import GMAIL_SCOPE, SHEETS_SCOPE

    provider = GoogleSheetsProvider(
        Path(".secrets/credentials.json"),
        Path(".secrets/token.json"),
        "sheet-id",
        "tab",
        extra_scopes=(GMAIL_SCOPE,),
    )
    provider._service()

    assert set(captured["scopes"]) == {SHEETS_SCOPE, GMAIL_SCOPE}  # type: ignore[arg-type]


class _FakeValues:
    def __init__(self, rows: list[list[str]], *, raise_on_get: Exception | None = None) -> None:
        self._rows = rows
        self._raise_on_get = raise_on_get

    def get(self, **kwargs: object) -> _FakeValues:
        if self._raise_on_get:
            raise self._raise_on_get
        return self

    def execute(self) -> dict[str, object]:
        return {"values": self._rows}


class _FakeSpreadsheets:
    def __init__(self, values: _FakeValues) -> None:
        self._values = values

    def values(self) -> _FakeValues:
        return self._values


class _FakeService:
    def __init__(self, values: _FakeValues) -> None:
        self._values = values

    def spreadsheets(self) -> _FakeSpreadsheets:
        return _FakeSpreadsheets(self._values)


def _row_of(*, fit: str = "strong", link: str = "https://x") -> list[str]:
    return ["Acme", "Eng", "Remote", fit, "why", "web", link, NOW.isoformat(), "", "new"]


def _provider_with(monkeypatch: pytest.MonkeyPatch, service: _FakeService) -> GoogleSheetsProvider:
    monkeypatch.setattr(
        "openloop.providers.sheets.google.build_credentials", lambda *a, **k: object()
    )
    monkeypatch.setattr("googleapiclient.discovery.build", lambda *a, **k: service)
    return GoogleSheetsProvider(
        Path(".secrets/credentials.json"), Path(".secrets/token.json"), "sheet-id", "tab"
    )


def test_list_rows_parses_fit_case_insensitively(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _FakeService(_FakeValues([_row_of(fit="Strong")]))
    provider = _provider_with(monkeypatch, service)

    rows = provider.list_rows()

    assert rows[0].fit is Fit.STRONG


def test_list_rows_skips_a_row_with_an_unparseable_fit(monkeypatch: pytest.MonkeyPatch) -> None:
    service = _FakeService(_FakeValues([_row_of(fit="not-a-fit"), _row_of(fit="Good")]))
    provider = _provider_with(monkeypatch, service)

    rows = provider.list_rows()

    assert len(rows) == 1
    assert rows[0].fit is Fit.GOOD


def test_list_rows_wraps_an_http_error_as_a_sheets_error(monkeypatch: pytest.MonkeyPatch) -> None:
    from googleapiclient.errors import HttpError

    error = HttpError(resp=type("Resp", (), {"status": 404, "reason": "not found"})(), content=b"")
    service = _FakeService(_FakeValues([], raise_on_get=error))
    provider = _provider_with(monkeypatch, service)

    from openloop.providers.sheets.base import SheetsError

    with pytest.raises(SheetsError):
        provider.list_rows()
