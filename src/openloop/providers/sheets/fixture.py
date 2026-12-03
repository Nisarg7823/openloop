"""An in-memory sheet good enough to be the default. Not a test mock: a real port
implementation - the repo clones and runs ``openloop discover`` end to end with no
Google project because of this adapter.
"""

from __future__ import annotations

from openloop.domain.models import JobSearchRow


class InMemorySheetsProvider:
    def __init__(self) -> None:
        self.rows: list[JobSearchRow] = []

    def list_rows(self) -> list[JobSearchRow]:
        return list(self.rows)

    def append_row(self, row: JobSearchRow) -> None:
        self.rows.append(row)

    def update_status(self, link: str, status: str) -> None:
        for i, row in enumerate(self.rows):
            if row.link == link:
                self.rows[i] = row.model_copy(update={"status": status})
                return
