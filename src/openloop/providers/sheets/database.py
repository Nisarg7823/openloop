"""Database-backed sheets adapter - the dashboard's sheet replacement. Delegates
every operation to ``TrackerRepository``, which stays the only module that imports
SQLAlchemy; this class owns no SQL of its own.
"""

from __future__ import annotations

from openloop.domain.models import JobSearchRow
from openloop.store.repository import TrackerRepository


class DatabaseSheetsProvider:
    def __init__(self, database_url: str) -> None:
        self._repo = TrackerRepository.from_url(database_url)

    def list_rows(self) -> list[JobSearchRow]:
        return self._repo.list_job_search_entries()

    def append_row(self, row: JobSearchRow) -> None:
        self._repo.upsert_job_search_entry(row)

    def update_status(self, link: str, status: str) -> None:
        self._repo.update_job_search_status(link, status)
