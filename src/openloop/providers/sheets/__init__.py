from __future__ import annotations

from openloop.config import Settings
from openloop.providers.sheets.base import SheetsError, SheetsProvider
from openloop.providers.sheets.fixture import InMemorySheetsProvider

__all__ = ["SheetsError", "SheetsProvider", "build_sheets_provider"]


def build_sheets_provider(settings: Settings) -> SheetsProvider:
    if settings.job_search.sheets_provider == "fixture":
        return InMemorySheetsProvider()
    if settings.job_search.sheets_provider == "google":
        # Deferred import: see providers/sheets/google.py's own docstring.
        from openloop.providers.sheets.google import GoogleSheetsProvider

        return GoogleSheetsProvider(
            settings.mail.credentials_path,
            settings.mail.token_path,
            settings.job_search.spreadsheet_id,
            settings.job_search.sheet_tab_name,
        )
    raise SheetsError(f"unknown sheets provider: {settings.job_search.sheets_provider!r}")
