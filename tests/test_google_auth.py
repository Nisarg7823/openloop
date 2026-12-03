from __future__ import annotations

from pathlib import Path

import pytest

from openloop.providers.google_auth import GMAIL_SCOPE, SHEETS_SCOPE, build_credentials


class _FreshCreds:
    def to_json(self) -> str:
        return "{}"


class _StaleCreds:
    valid = True
    expired = False
    refresh_token = None

    def __init__(self, granted_scopes: list[str]) -> None:
        self._granted_scopes = granted_scopes

    def has_scopes(self, scopes: list[str]) -> bool:
        return all(s in self._granted_scopes for s in scopes)


class _FakeFlow:
    @staticmethod
    def from_client_secrets_file(path: str, scopes: list[str]) -> _FakeFlow:
        return _FakeFlow()

    def run_local_server(self, port: int = 0) -> _FreshCreds:
        return _FreshCreds()


def test_build_credentials_reuses_a_cached_token_that_already_has_the_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    token_path = tmp_path / "token.json"
    token_path.write_text("{}")
    stale = _StaleCreds(granted_scopes=[GMAIL_SCOPE, SHEETS_SCOPE])
    monkeypatch.setattr(
        "google.oauth2.credentials.Credentials.from_authorized_user_file",
        lambda path: stale,
    )

    creds = build_credentials(tmp_path / "credentials.json", token_path, [GMAIL_SCOPE])

    assert creds is stale


def test_build_credentials_reprompts_when_the_cached_token_lacks_a_requested_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    token_path = tmp_path / "token.json"
    token_path.write_text("{}")
    creds_path = tmp_path / "credentials.json"
    creds_path.write_text("{}")

    monkeypatch.setattr(
        "google.oauth2.credentials.Credentials.from_authorized_user_file",
        lambda path: _StaleCreds(granted_scopes=[GMAIL_SCOPE]),
    )
    monkeypatch.setattr("google_auth_oauthlib.flow.InstalledAppFlow", _FakeFlow)

    creds = build_credentials(creds_path, token_path, [GMAIL_SCOPE, SHEETS_SCOPE])

    assert isinstance(creds, _FreshCreds)


def test_build_credentials_reprompts_against_a_real_cached_token_missing_a_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression test for a real bug: ``Credentials.from_authorized_user_file(path,
    scopes)`` silently overwrites ``creds.scopes`` with the *requested* ``scopes``
    argument, not what the token file actually has - so ``has_scopes()`` always passes
    vacuously when ``scopes`` is passed through to it. This test uses the real
    ``Credentials`` class (only the network-touching ``InstalledAppFlow`` is faked) so
    that bug can't hide behind a fake credentials object again.
    """
    import json

    token_path = tmp_path / "token.json"
    token_path.write_text(
        json.dumps(
            {
                "refresh_token": "refresh-token",
                "client_id": "client-id",
                "client_secret": "client-secret",
                "scopes": [GMAIL_SCOPE],  # never actually granted Sheets
            }
        )
    )
    creds_path = tmp_path / "credentials.json"
    creds_path.write_text("{}")
    monkeypatch.setattr("google_auth_oauthlib.flow.InstalledAppFlow", _FakeFlow)

    creds = build_credentials(creds_path, token_path, [GMAIL_SCOPE, SHEETS_SCOPE])

    assert isinstance(creds, _FreshCreds)
