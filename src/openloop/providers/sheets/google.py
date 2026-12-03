"""Google Sheets adapter. google-api imports are deferred into methods: importing this
module must not require the ``gmail`` extra, or ``openloop --help`` breaks for anyone
who hasn't installed it.

Reuses the same cached OAuth token as Gmail (see ``providers.google_auth``) with the
``spreadsheets`` scope added - one consent screen, not a second sign-in.

The Sheets v4 API is a dynamically-discovered RPC surface (``googleapiclient.discovery
.build`` fetches its method shapes from Google at call time, not from static Python
types), so there is no installed client class to introspect offline the way Task 4
checked firecrawl-py; ``spreadsheets().values().get/append/update`` is the documented,
stable call shape for reading and writing a range.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from openloop.domain.enums import Fit
from openloop.domain.models import JobSearchRow
from openloop.providers.google_auth import SHEETS_SCOPE, build_credentials
from openloop.providers.sheets.base import SheetsError

_INSTALL_HINT = (
    "Google Sheets support needs the 'gmail' extra: pip install -e '.[gmail]' "
    "(or run `openloop init` after installing it)."
)

# Company, Role, Location, Fit, Why it fits, Source, Link, Date Added, Contact Email, Status
_LINK_COLUMN = 6
_STATUS_COLUMN = 9


class GoogleSheetsProvider:
    def __init__(
        self,
        credentials_path: Path,
        token_path: Path,
        spreadsheet_id: str,
        tab_name: str,
        extra_scopes: tuple[str, ...] = (),
    ) -> None:
        self._credentials_path = credentials_path
        self._token_path = token_path
        self._spreadsheet_id = spreadsheet_id
        self._tab_name = tab_name
        self._extra_scopes = extra_scopes
        self._service_cache: Any = None

    def list_rows(self) -> list[JobSearchRow]:
        result = self._get_range()
        rows = []
        for raw in result.get("values", []):
            if not raw:
                continue
            row = self._to_row(raw)
            if row is not None:
                rows.append(row)
        return rows

    def append_row(self, row: JobSearchRow) -> None:
        service = self._service()
        try:
            service.spreadsheets().values().append(
                spreadsheetId=self._spreadsheet_id,
                range=f"{self._tab_name}!A:J",
                valueInputOption="RAW",
                body={"values": [self._to_values(row)]},
            ).execute()
        except Exception as exc:
            raise self._wrapped(exc) from exc

    def update_status(self, link: str, status: str) -> None:
        service = self._service()
        result = self._get_range()
        for offset, raw in enumerate(result.get("values", [])):
            if len(raw) > _LINK_COLUMN and raw[_LINK_COLUMN] == link:
                row_number = offset + 2  # +1 for the header row, +1 for 1-based rows
                try:
                    service.spreadsheets().values().update(
                        spreadsheetId=self._spreadsheet_id,
                        range=f"{self._tab_name}!J{row_number}",
                        valueInputOption="RAW",
                        body={"values": [[status]]},
                    ).execute()
                except Exception as exc:
                    raise self._wrapped(exc) from exc
                return

    def _get_range(self) -> dict[str, Any]:
        service = self._service()
        try:
            result: dict[str, Any] = (
                service.spreadsheets()
                .values()
                .get(spreadsheetId=self._spreadsheet_id, range=f"{self._tab_name}!A2:J")
                .execute()
            )
        except Exception as exc:
            raise self._wrapped(exc) from exc
        return result

    @staticmethod
    def _wrapped(exc: Exception) -> SheetsError:
        return SheetsError(f"Google Sheets request failed: {exc}")

    # ------------------------------------------------------------------- internals

    def _service(self) -> Any:
        if self._service_cache is not None:
            return self._service_cache
        try:
            from googleapiclient.discovery import build
        except ImportError as exc:
            raise SheetsError(_INSTALL_HINT) from exc

        try:
            creds = build_credentials(
                self._credentials_path,
                self._token_path,
                [SHEETS_SCOPE, *self._extra_scopes],
            )
        except ImportError as exc:
            raise SheetsError(_INSTALL_HINT) from exc
        except FileNotFoundError as exc:
            raise SheetsError(f"{exc}. {_INSTALL_HINT}") from exc

        self._service_cache = build("sheets", "v4", credentials=creds)
        return self._service_cache

    @staticmethod
    def _to_values(row: JobSearchRow) -> list[str]:
        return [
            row.company,
            row.role or "",
            row.location or "",
            row.fit.value,
            row.why_it_fits,
            row.source,
            row.link,
            row.date_added.isoformat(),
            row.contact_email or "",
            row.status,
        ]

    @staticmethod
    def _to_row(raw: list[str]) -> JobSearchRow | None:
        # A human edits this tab by hand, so a row can hold a differently-cased Fit
        # label, a blank cell, or a typo'd date. Skip it rather than take down the
        # whole sync - the row is still visible to the user to fix in the sheet.
        padded = [*raw, *([""] * (10 - len(raw)))]
        company, role, location, fit, why, source, link, date_added, contact_email, status = padded[
            :10
        ]
        try:
            return JobSearchRow(
                company=company,
                role=role or None,
                location=location or None,
                fit=Fit(fit.strip().lower()),
                why_it_fits=why,
                source=source,
                link=link,
                date_added=datetime.fromisoformat(date_added),
                contact_email=contact_email or None,
                status=status or "new",
            )
        except (ValueError, ValidationError):
            return None
