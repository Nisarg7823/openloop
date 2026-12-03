"""Firecrawl adapter. firecrawl-py imports are deferred into methods: importing this
module must not require the ``firecrawl`` extra, or ``openloop --help`` breaks for
anyone who hasn't installed it.

Verified against firecrawl-py 4.60.0's installed client, not guessed: the search
client lives at ``firecrawl.v2.client.FirecrawlClient``, its ``search()`` method
returns a ``SearchData`` whose ``.web`` list holds ``SearchResultWeb`` entries with
``url``/``title``/``description`` - there is no job-board-specific endpoint, so target
roles/locations/companies are turned into site-scoped web search queries instead.
"""

from __future__ import annotations

import os
from typing import Any

from openloop.domain.models import JobPosting, JobSearchCriteria
from openloop.providers.jobs.base import JobSearchError

_INSTALL_HINT = (
    "Firecrawl support needs the 'firecrawl' extra: pip install -e '.[firecrawl]' "
    "(or set OPENLOOP_JOB_SEARCH__JOBS_PROVIDER=fixture)."
)

# Greenhouse/Lever/Ashby-hosted boards plus general web search - never LinkedIn.
_BOARD_DOMAINS = (
    "boards.greenhouse.io",
    "jobs.lever.co",
    "jobs.ashbyhq.com",
)
_EXCLUDED_DOMAINS = ("linkedin.com",)

_SOURCE_FOR_DOMAIN: dict[str, str] = {
    "boards.greenhouse.io": "greenhouse",
    "jobs.lever.co": "lever",
    "jobs.ashbyhq.com": "ashby",
}


class FirecrawlJobsProvider:
    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key or os.environ.get("FIRECRAWL_API_KEY")
        if not self._api_key:
            raise JobSearchError(
                "no FIRECRAWL_API_KEY set in the environment. " + _INSTALL_HINT
            )
        self._client_cache: Any = None

    def search(self, criteria: JobSearchCriteria) -> list[JobPosting]:
        client = self._client()
        postings: list[JobPosting] = []
        seen_urls: set[str] = set()

        for query in self._queries(criteria):
            try:
                result = client.search(
                    query,
                    sources=["web"],
                    include_domains=list(_BOARD_DOMAINS),
                    exclude_domains=list(_EXCLUDED_DOMAINS),
                    limit=10,
                )
            except Exception as exc:
                raise JobSearchError(f"Firecrawl search failed for {query!r}: {exc}") from exc

            for hit in result.web or []:
                if hit.url in seen_urls:
                    continue
                seen_urls.add(hit.url)
                postings.append(self._to_posting(hit))

        return postings

    # ------------------------------------------------------------------- internals

    def _client(self) -> Any:
        if self._client_cache is not None:
            return self._client_cache
        try:
            from firecrawl.v2.client import FirecrawlClient
        except ImportError as exc:
            raise JobSearchError(_INSTALL_HINT) from exc

        self._client_cache = FirecrawlClient(api_key=self._api_key)
        return self._client_cache

    @staticmethod
    def _queries(criteria: JobSearchCriteria) -> list[str]:
        board_filter = " OR ".join(f"site:{domain}" for domain in _BOARD_DOMAINS)
        roles = criteria.target_roles or ("",)
        locations = criteria.target_locations or ("",)
        queries = []
        for role in roles:
            for location in locations:
                parts = [p for p in (role, location, f"({board_filter})") if p]
                queries.append(" ".join(parts))
        for company in criteria.target_companies:
            queries.append(f"{company} careers ({board_filter})")
        return queries

    @staticmethod
    def _to_posting(hit: Any) -> JobPosting:
        domain = FirecrawlJobsProvider._domain_of(hit.url)
        return JobPosting(
            company=domain,
            role=hit.title or "",
            location=None,
            url=hit.url,
            source=_SOURCE_FOR_DOMAIN.get(domain, "web"),
            description=hit.description or "",
        )

    @staticmethod
    def _domain_of(url: str) -> str:
        from urllib.parse import urlparse

        return urlparse(url).netloc
