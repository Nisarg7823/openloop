"""Session tokens for the dashboard login. Pure functions - no cookies, no
request handling here, that's ``api/app.py``'s job. A token is
``username.issued_at.signature``; the signature binds it to both the configured
username and secret, so changing either invalidates every outstanding session.
"""

from __future__ import annotations

import hashlib
import hmac
import time

from openloop.config import AuthSettings

_SEPARATOR = "."


def check_credentials(auth: AuthSettings, username: str, password: str) -> bool:
    return hmac.compare_digest(username, auth.username) and hmac.compare_digest(
        password, auth.password
    )


def issue_session_token(auth: AuthSettings) -> str:
    payload = f"{auth.username}{_SEPARATOR}{int(time.time())}"
    return f"{payload}{_SEPARATOR}{_sign(auth.secret_key, payload)}"


def verify_session_token(auth: AuthSettings, token: str | None) -> bool:
    if not token:
        return False
    parts = token.split(_SEPARATOR)
    if len(parts) != 3:
        return False
    username, issued_at, signature = parts
    payload = f"{username}{_SEPARATOR}{issued_at}"
    if not hmac.compare_digest(_sign(auth.secret_key, payload), signature):
        return False
    return hmac.compare_digest(username, auth.username)


def _sign(secret: str, payload: str) -> str:
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
