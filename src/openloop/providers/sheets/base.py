"""The sheets port. sync_discovered/discover depend on this Protocol, never on a
concrete provider.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from openloop.domain.models import JobSearchRow


class SheetsError(RuntimeError):
    """Raised by a provider on a configuration, network, or data problem."""


@runtime_checkable
class SheetsProvider(Protocol):
    """Reads and appends rows of the Job Search Tracker sheet tab."""

    def list_rows(self) -> list[JobSearchRow]: ...

    def append_row(self, row: JobSearchRow) -> None: ...

    def update_status(self, link: str, status: str) -> None: ...
