from __future__ import annotations

from openloop.config import Settings
from openloop.providers.google_auth import SHEETS_SCOPE
from openloop.providers.mail.base import MailError, MailProvider
from openloop.providers.mail.fixture import FixtureMailProvider

__all__ = ["MailError", "MailProvider", "build_mail_provider"]


def build_mail_provider(settings: Settings) -> MailProvider:
    if settings.mail.provider == "fixture":
        return FixtureMailProvider(settings.mail.fixture_path)
    if settings.mail.provider == "gmail":
        # Deferred import: the gmail module itself defers the google-api imports further,
        # but importing it eagerly here would still require the extra just to build a
        # fixture-backed provider, which every test and CI run does.
        from openloop.providers.mail.gmail import GmailProvider

        extra_scopes = (
            (SHEETS_SCOPE,) if settings.job_search.sheets_provider == "google" else ()
        )
        return GmailProvider(
            settings.mail.credentials_path,
            settings.mail.token_path,
            settings.candidate_email,
            extra_scopes=extra_scopes,
        )
    raise MailError(f"unknown mail provider: {settings.mail.provider!r}")
