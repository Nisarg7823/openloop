from __future__ import annotations

from openloop.config import Settings
from openloop.providers.jobs.base import JobSearchError, JobsProvider
from openloop.providers.jobs.fixture import FixtureJobsProvider

__all__ = ["JobSearchError", "JobsProvider", "build_jobs_provider"]


def build_jobs_provider(settings: Settings) -> JobsProvider:
    if settings.job_search.jobs_provider == "fixture":
        return FixtureJobsProvider(settings.job_search.fixture_postings_path)
    if settings.job_search.jobs_provider == "firecrawl":
        # Deferred import: the firecrawl module defers the firecrawl-py import further,
        # but importing it eagerly here would still require the extra just to build a
        # fixture-backed provider, which every test and CI run does.
        from openloop.providers.jobs.firecrawl import FirecrawlJobsProvider

        return FirecrawlJobsProvider()
    raise JobSearchError(f"unknown jobs provider: {settings.job_search.jobs_provider!r}")
