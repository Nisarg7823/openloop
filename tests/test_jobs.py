from __future__ import annotations

import subprocess
import sys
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


def test_firecrawl_jobs_provider_satisfies_protocol(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-key")
    from openloop.providers.jobs.firecrawl import FirecrawlJobsProvider

    assert isinstance(FirecrawlJobsProvider(), JobsProvider)


def test_firecrawl_jobs_provider_without_key_raises_job_search_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FIRECRAWL_API_KEY", raising=False)
    from openloop.providers.jobs.firecrawl import FirecrawlJobsProvider

    with pytest.raises(JobSearchError):
        FirecrawlJobsProvider()


def test_import_jobs_package_succeeds_without_firecrawl_extra() -> None:
    # A clean subprocess, not just "the module is already imported here", proves the
    # import graph itself has no eager firecrawl-py dependency.
    result = subprocess.run(
        [sys.executable, "-I", "-c", "import openloop.providers.jobs; print('ok')"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "ok" in result.stdout


class _FakeHit:
    def __init__(self, url: str, title: str = "", description: str = "") -> None:
        self.url = url
        self.title = title
        self.description = description


class _FakeResult:
    def __init__(self, web: list[_FakeHit]) -> None:
        self.web = web


class _FakeFirecrawlClient:
    """Records every call's kwargs so tests can assert on the exact request shape -
    firecrawl-py 4.60.0 rejects a call that passes both include_domains and
    exclude_domains, so this is the only reliable way to pin that without a live key.
    """

    def __init__(self, api_key: str | None = None) -> None:
        self.calls: list[dict[str, object]] = []

    def search(self, query: str, **kwargs: object) -> _FakeResult:
        self.calls.append({"query": query, **kwargs})
        return _FakeResult([])


@pytest.fixture
def fake_firecrawl_client(monkeypatch: pytest.MonkeyPatch) -> _FakeFirecrawlClient:
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-key")
    client = _FakeFirecrawlClient()
    monkeypatch.setattr("firecrawl.v2.client.FirecrawlClient", lambda api_key=None: client)
    return client


def test_firecrawl_search_never_combines_include_and_exclude_domains(
    fake_firecrawl_client: _FakeFirecrawlClient,
) -> None:
    from openloop.providers.jobs.firecrawl import FirecrawlJobsProvider

    criteria = JobSearchCriteria(target_roles=("backend engineer",), target_companies=("Acme",))
    FirecrawlJobsProvider().search(criteria)

    assert fake_firecrawl_client.calls  # at least one query was issued
    for call in fake_firecrawl_client.calls:
        assert not ("include_domains" in call and "exclude_domains" in call), call


def test_firecrawl_board_query_is_restricted_to_the_three_boards(
    fake_firecrawl_client: _FakeFirecrawlClient,
) -> None:
    from openloop.providers.jobs.firecrawl import FirecrawlJobsProvider

    criteria = JobSearchCriteria(target_roles=("backend engineer",))
    FirecrawlJobsProvider().search(criteria)

    board_calls = [c for c in fake_firecrawl_client.calls if "include_domains" in c]
    assert board_calls
    for call in board_calls:
        assert "exclude_domains" not in call


def test_firecrawl_general_query_excludes_linkedin_only(
    fake_firecrawl_client: _FakeFirecrawlClient,
) -> None:
    from openloop.providers.jobs.firecrawl import FirecrawlJobsProvider

    criteria = JobSearchCriteria(target_companies=("Acme",))
    FirecrawlJobsProvider().search(criteria)

    general_calls = [c for c in fake_firecrawl_client.calls if "include_domains" not in c]
    assert general_calls
    for call in general_calls:
        assert call.get("exclude_domains") == ["linkedin.com"]


def test_firecrawl_parses_company_from_greenhouse_board_url(
    fake_firecrawl_client: _FakeFirecrawlClient,
) -> None:
    from openloop.providers.jobs.firecrawl import FirecrawlJobsProvider

    fake_firecrawl_client.search = lambda query, **kwargs: _FakeResult(  # type: ignore[method-assign]
        [_FakeHit("https://boards.greenhouse.io/acmerobotics/jobs/1001", title="Backend Engineer")]
    )

    postings = FirecrawlJobsProvider().search(JobSearchCriteria(target_roles=("backend",)))

    assert postings
    assert all(p.company.lower() != "boards.greenhouse.io" for p in postings)
    assert any("acmerobotics" in p.company.lower() for p in postings)


def test_firecrawl_does_not_cross_multiply_roles_and_locations(
    fake_firecrawl_client: _FakeFirecrawlClient,
) -> None:
    """Regression test: with N roles and M locations, the query count must grow with
    N (and M only as extra context folded into each role's query), never with N*M -
    a real run with 5 roles and 6 locations once issued 60 Firecrawl calls in a
    single `discover`, blowing through the account's per-minute rate limit.
    """
    from openloop.providers.jobs.firecrawl import FirecrawlJobsProvider

    criteria = JobSearchCriteria(
        target_roles=("a", "b", "c", "d", "e"),
        target_locations=("v", "w", "x", "y", "z", "q"),
    )
    FirecrawlJobsProvider().search(criteria)

    # 2 query "flavors" (board-scoped, general) per role - never per role*location.
    assert len(fake_firecrawl_client.calls) == len(criteria.target_roles) * 2


def test_firecrawl_retries_once_after_a_rate_limit_error(
    fake_firecrawl_client: _FakeFirecrawlClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from firecrawl.v2.utils.error_handler import RateLimitError

    from openloop.providers.jobs.firecrawl import FirecrawlJobsProvider

    monkeypatch.setattr("time.sleep", lambda seconds: None)
    attempts = {"n": 0}

    def flaky_search(query: str, **kwargs: object) -> _FakeResult:
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RateLimitError("rate limited", 429)
        return _FakeResult([])

    fake_firecrawl_client.search = flaky_search  # type: ignore[method-assign]

    postings = FirecrawlJobsProvider().search(JobSearchCriteria(target_roles=("backend",)))

    assert postings == []
    assert attempts["n"] >= 2


def test_firecrawl_gives_up_after_repeated_rate_limit_errors(
    fake_firecrawl_client: _FakeFirecrawlClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from firecrawl.v2.utils.error_handler import RateLimitError

    from openloop.providers.jobs.firecrawl import FirecrawlJobsProvider

    monkeypatch.setattr("time.sleep", lambda seconds: None)

    def always_limited(query: str, **kwargs: object) -> _FakeResult:
        raise RateLimitError("rate limited", 429)

    fake_firecrawl_client.search = always_limited  # type: ignore[method-assign]

    with pytest.raises(JobSearchError):
        FirecrawlJobsProvider().search(JobSearchCriteria(target_roles=("backend",)))
