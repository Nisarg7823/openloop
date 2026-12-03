from __future__ import annotations

from pathlib import Path

import pytest

from openloop.config import Settings
from openloop.domain.models import JobSearchCriteria
from openloop.providers.jobs import build_jobs_provider
from openloop.providers.jobs.base import JobSearchError, JobsProvider
from openloop.providers.jobs.fixture import FixtureJobsProvider

FIXTURE_PATH = Path(__file__).parent.parent / "fixtures" / "job_postings.json"


@pytest.fixture
def provider() -> FixtureJobsProvider:
    return FixtureJobsProvider(FIXTURE_PATH)


def test_fixture_jobs_provider_returns_all_postings(provider: FixtureJobsProvider) -> None:
    assert len(provider.search(JobSearchCriteria())) == 6


def test_missing_fixture_file_raises_job_search_error(tmp_path: Path) -> None:
    with pytest.raises(JobSearchError, match="not found"):
        FixtureJobsProvider(tmp_path / "missing.json")


def test_fixture_jobs_provider_satisfies_protocol(provider: FixtureJobsProvider) -> None:
    assert isinstance(provider, JobsProvider)


def test_build_jobs_provider_defaults_to_fixture() -> None:
    settings = Settings(_env_file=None)
    assert isinstance(build_jobs_provider(settings), FixtureJobsProvider)
