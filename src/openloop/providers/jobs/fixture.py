"""A fake job-postings source good enough to be the default. Not a test mock: a real
port implementation.

The repo clones and runs end to end with no Firecrawl key because of this adapter.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from openloop.domain.models import JobPosting, JobSearchCriteria
from openloop.providers.jobs.base import JobSearchError


class FixtureJobsProvider:
    """Loads ``fixtures/job_postings.json`` and serves it like a real jobs source.

    ``search`` ignores ``criteria`` and returns every posting in the fixture -
    deterministic, same stub philosophy as ``StubLLM``.
    """

    def __init__(self, path: Path) -> None:
        self._postings = self._load(path)

    def search(self, criteria: JobSearchCriteria) -> list[JobPosting]:
        return list(self._postings)

    @staticmethod
    def _load(path: Path) -> list[JobPosting]:
        if not path.is_file():
            raise JobSearchError(f"fixture postings file not found at {path}")
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError as exc:
            raise JobSearchError(
                f"fixture postings file at {path} is not valid JSON: {exc}"
            ) from exc

        raw_postings = data.get("postings")
        if not isinstance(raw_postings, list):
            raise JobSearchError(f"fixture postings file at {path} has no 'postings' array")

        return [FixtureJobsProvider._parse(raw) for raw in raw_postings]

    @staticmethod
    def _parse(raw: dict[str, Any]) -> JobPosting:
        return JobPosting(
            company=raw["company"],
            role=raw["role"],
            location=raw.get("location"),
            url=raw["url"],
            source=raw["source"],
            description=raw.get("description", ""),
        )
