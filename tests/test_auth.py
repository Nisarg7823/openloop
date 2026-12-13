from __future__ import annotations

from openloop.auth import check_credentials, issue_session_token, verify_session_token
from openloop.config import AuthSettings


def _auth(**overrides: object) -> AuthSettings:
    fields: dict[str, object] = {"username": "nisarg", "password": "secret", "secret_key": "k1"}
    fields.update(overrides)
    return AuthSettings.model_validate(fields)


def test_check_credentials_accepts_the_right_username_and_password() -> None:
    assert check_credentials(_auth(), "nisarg", "secret") is True


def test_check_credentials_rejects_a_wrong_password() -> None:
    assert check_credentials(_auth(), "nisarg", "wrong") is False


def test_check_credentials_rejects_a_wrong_username() -> None:
    assert check_credentials(_auth(), "someone-else", "secret") is False


def test_issued_token_verifies_against_the_same_settings() -> None:
    auth = _auth()
    token = issue_session_token(auth)
    assert verify_session_token(auth, token) is True


def test_token_does_not_verify_with_a_different_secret_key() -> None:
    token = issue_session_token(_auth(secret_key="k1"))
    assert verify_session_token(_auth(secret_key="k2"), token) is False


def test_token_does_not_verify_if_the_configured_username_changed() -> None:
    token = issue_session_token(_auth(username="nisarg"))
    assert verify_session_token(_auth(username="someone-else"), token) is False


def test_verify_session_token_rejects_none_and_garbage() -> None:
    auth = _auth()
    assert verify_session_token(auth, None) is False
    assert verify_session_token(auth, "not-a-real-token") is False
    assert verify_session_token(auth, "") is False
