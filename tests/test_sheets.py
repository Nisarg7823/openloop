from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from openloop.domain.enums import Fit
from openloop.domain.models import JobSearchRow
from openloop.providers.sheets.base import SheetsProvider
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
