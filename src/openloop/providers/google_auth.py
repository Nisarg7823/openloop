"""Shared Google OAuth helper for Gmail and Sheets.

Both providers request their scopes in the *same* consent screen and cache to the
*same* token file, so a user who has already connected Gmail never sees a second
sign-in just because Sheets access was turned on - they just get re-prompted once,
for the combined scope list, the next time ``build_credentials`` runs (not merely
when the cached token expires: a cached token missing a now-requested scope is
dropped immediately, since google-auth's own ``.valid`` never checks scope).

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
        # Deliberately NOT `from_authorized_user_file(path, scopes)`: passing scopes
        # there makes google-auth overwrite creds.scopes with what we *asked* for,
        # not what the token file actually has - so a later has_scopes(scopes) check
        # would always pass vacuously. Leaving scopes unset preserves the file's own
        # recorded scopes, which is what we need to compare honestly below.
        creds = Credentials.from_authorized_user_file(str(token_path))
        if creds and not creds.has_scopes(scopes):
            # A cached token for a narrower scope set (e.g. Gmail-only, before Sheets
            # was turned on) is silently accepted by google-auth: .valid only checks
            # expiry, never scope. Drop it so the flow below re-prompts for consent.
            creds = None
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
