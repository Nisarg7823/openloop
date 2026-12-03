"""The jobs port. discover() depends on this Protocol, never on a concrete provider."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from openloop.domain.models import JobPosting, JobSearchCriteria


class JobSearchError(RuntimeError):
    """Raised by a provider on a configuration, network, or data problem."""


@runtime_checkable
class JobsProvider(Protocol):
    """Searches job sources for postings matching the given criteria."""

    def search(self, criteria: JobSearchCriteria) -> list[JobPosting]: ...
