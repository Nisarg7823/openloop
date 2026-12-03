from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from pathlib import Path

from openloop.config import Settings
from openloop.discover import DiscoverDeps, run_discover
from openloop.domain.enums import Fit
from openloop.domain.models import JobSearchRow
from openloop.providers.jobs.fixture import FixtureJobsProvider
from openloop.providers.llm.stub import StubLLM
from openloop.providers.sheets.fixture import InMemorySheetsProvider

FIXTURE_PATH = Path(__file__).parent.parent / "fixtures" / "job_postings.json"
NOW = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)


def _deps(settings: Settings | None = None) -> DiscoverDeps:
    return DiscoverDeps(
        jobs=FixtureJobsProvider(FIXTURE_PATH),
        sheets=InMemorySheetsProvider(),
        llm=StubLLM(),
        settings=settings or Settings(_env_file=None),
    )


def test_discover_skips_postings_already_in_sheet_by_url() -> None:
    deps = _deps()
    existing_url = "https://boards.greenhouse.io/acmerobotics/jobs/1001"
    deps.sheets.append_row(
        JobSearchRow(
            company="Acme Robotics",
            fit=Fit.STRONG,
            why_it_fits="seen before",
            source="greenhouse",
            link=existing_url,
            date_added=NOW,
        )
    )

    summary = run_discover(deps, profile="", now=NOW)

    assert summary.skipped_duplicate == 1
    seen_links = {r.link for r in deps.sheets.list_rows() if r.why_it_fits != "seen before"}
    assert existing_url not in seen_links
    assert summary.rows_added == 5


def test_discover_caps_at_max_new_rows_per_run() -> None:
    settings = Settings(_env_file=None)
    settings.job_search.max_new_rows_per_run = 1
    deps = _deps(settings)

    summary = run_discover(deps, profile="", now=NOW)

    assert summary.rows_added == 1
    assert summary.skipped_cap == 5
    assert len(deps.sheets.list_rows()) == 1


def test_discover_never_touches_the_database() -> None:
    fields = {f.name for f in dataclasses.fields(DiscoverDeps)}
    assert fields == {"jobs", "sheets", "llm", "settings"}


def test_discover_appends_rows_with_judged_fit() -> None:
    settings = Settings(_env_file=None)
    settings.job_search.target_roles = ("backend engineer",)
    settings.job_search.target_locations = ("remote",)
    deps = _deps(settings)

    run_discover(deps, profile="", now=NOW)

    rows = {r.company: r for r in deps.sheets.list_rows()}
    assert rows["Acme Robotics"].fit is Fit.STRONG
    assert rows["BrightPath Media"].fit is Fit.CHECK
    assert rows["Acme Robotics"].why_it_fits != ""
    assert rows["Acme Robotics"].status == "new"
    assert rows["Acme Robotics"].contact_email is None
    assert rows["Acme Robotics"].date_added == NOW
