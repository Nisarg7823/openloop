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
import time
from typing import Any

from openloop.domain.models import JobPosting, JobSearchCriteria
from openloop.providers.jobs.base import JobSearchError

_INSTALL_HINT = (
    "Firecrawl support needs the 'firecrawl' extra: pip install -e '.[firecrawl]' "
    "(or set OPENLOOP_JOB_SEARCH__JOBS_PROVIDER=fixture)."
)

_MAX_RATE_LIMIT_RETRIES = 3
_RATE_LIMIT_BACKOFF_SECONDS = 15

# Greenhouse/Lever/Ashby-hosted boards plus general web search - never LinkedIn.
_BOARD_DOMAINS = (
    "boards.greenhouse.io",
    "job-boards.greenhouse.io",
    "jobs.lever.co",
    "jobs.ashbyhq.com",
)
_EXCLUDED_DOMAINS = ("linkedin.com",)

_SOURCE_FOR_DOMAIN: dict[str, str] = {
    "boards.greenhouse.io": "greenhouse",
    "job-boards.greenhouse.io": "greenhouse",
    "jobs.lever.co": "lever",
    "jobs.ashbyhq.com": "ashby",
}


class FirecrawlJobsProvider:
    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key or os.environ.get("FIRECRAWL_API_KEY")
        if not self._api_key:
            raise JobSearchError("no FIRECRAWL_API_KEY set in the environment. " + _INSTALL_HINT)
        self._client_cache: Any = None

    def search(self, criteria: JobSearchCriteria) -> list[JobPosting]:
        client = self._client()
        postings: list[JobPosting] = []
        seen_urls: set[str] = set()

        for query, kwargs in self._queries(criteria):
            result = self._search_with_retry(client, query, kwargs)

            for hit in result.web or []:
                if hit.url in seen_urls:
                    continue
                seen_urls.add(hit.url)
                postings.append(self._to_posting(hit))

        return postings

    # ------------------------------------------------------------------- internals

    @staticmethod
    def _search_with_retry(client: Any, query: str, kwargs: dict[str, list[str]]) -> Any:
        from firecrawl.v2.utils.error_handler import RateLimitError

        for attempt in range(_MAX_RATE_LIMIT_RETRIES + 1):
            try:
                return client.search(query, sources=["web"], limit=10, **kwargs)
            except RateLimitError as exc:
                if attempt == _MAX_RATE_LIMIT_RETRIES:
                    raise JobSearchError(
                        f"Firecrawl search failed for {query!r}: rate limit exceeded "
                        f"after {_MAX_RATE_LIMIT_RETRIES} retries: {exc}"
                    ) from exc
                time.sleep(_RATE_LIMIT_BACKOFF_SECONDS)
            except Exception as exc:
                raise JobSearchError(f"Firecrawl search failed for {query!r}: {exc}") from exc
        raise AssertionError("unreachable")  # loop always returns or raises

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
    def _queries(criteria: JobSearchCriteria) -> list[tuple[str, dict[str, list[str]]]]:
        # firecrawl-py rejects a call that passes both include_domains and
        # exclude_domains, so each query uses exactly one: board queries are
        # restricted with include_domains (never LinkedIn, by construction); general
        # web / career-page queries only exclude it.
        board_kwargs: dict[str, list[str]] = {"include_domains": list(_BOARD_DOMAINS)}
        general_kwargs: dict[str, list[str]] = {"exclude_domains": list(_EXCLUDED_DOMAINS)}

        # One query per role, with every target location folded into a single OR
        # clause rather than crossed with each role - N roles x M locations must
        # produce O(N) queries, never O(N*M): a real run with 5 roles and 6
        # locations once issued 60 Firecrawl calls and blew through the account's
        # per-minute rate limit.
        location_filter = " OR ".join(criteria.target_locations)
        roles = criteria.target_roles or ("",)
        queries: list[tuple[str, dict[str, list[str]]]] = []
        for role in roles:
            location_clause = f"({location_filter})" if location_filter else ""
            text = " ".join(p for p in (role, location_clause) if p)
            if not text:
                continue
            queries.append((text, board_kwargs))
            queries.append((text, general_kwargs))
        for company in criteria.target_companies:
            text = f"{company} careers"
            queries.append((text, board_kwargs))
            queries.append((text, general_kwargs))
        return queries

    @staticmethod
    def _to_posting(hit: Any) -> JobPosting:
        domain = FirecrawlJobsProvider._domain_of(hit.url)
        return JobPosting(
            company=FirecrawlJobsProvider._company_of(hit.url, domain),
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

    @staticmethod
    def _company_of(url: str, domain: str) -> str:
        from urllib.parse import urlparse

        if domain in _SOURCE_FOR_DOMAIN:
            # Board URLs are path-scoped to the company: boards.greenhouse.io/{co}/...,
            # jobs.lever.co/{co}/..., jobs.ashbyhq.com/{co}/... - the hostname is the
            # board, never the company.
            path = urlparse(url).path.strip("/")
            slug = path.split("/")[0] if path else ""
            if slug:
                return slug.replace("-", " ").title()
        # A general web result has no such convention - the cleaned domain is the
        # best available fallback.
        skip = {"www", "com", "io", "co", "net", "org"}
        labels = [label for label in domain.split(".") if label.lower() not in skip]
        return labels[0].capitalize() if labels else domain
