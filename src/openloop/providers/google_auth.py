"""Shared Google OAuth helper for Gmail and Sheets.

Both providers request their scopes in the *same* consent screen and cache to the
*same* token file, so a user who has already connected Gmail never sees a second
sign-in just because Sheets access was turned on - they just get re-prompted once,
for the combined scope list, the next time the cached token needs refreshing.

Imports are deferred into the function: importing this module must not require the
``gmail`` extra.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.modify"
SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"


def build_credentials(credentials_path: Path, token_path: Path, scopes: list[str]) -> Any:
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    creds = None
    if token_path.is_file():
        creds = Credentials.from_authorized_user_file(str(token_path), scopes)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not credentials_path.is_file():
                raise FileNotFoundError(f"no Google credentials at {credentials_path}")
            flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), scopes)
            creds = flow.run_local_server(port=0)
        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(creds.to_json())

    return creds
