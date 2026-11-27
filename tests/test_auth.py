from __future__ import annotations

import json

import pytest

from milk_dashboard.auth import (
    AuthLockedError,
    AuthService,
    InvalidPasswordError,
    InvalidSessionError,
    PasswordNotConfiguredError,
    PasswordStore,
)


def test_no_password_by_default(tmp_path):
    store = PasswordStore(tmp_path / "password.json", iterations=1000)
    assert store.is_configured() is False
    with pytest.raises(PasswordNotConfiguredError):
        store.verify("anything")


def test_password_is_salted_and_not_stored_in_plaintext(tmp_path):
    path = tmp_path / "password.json"
    store = PasswordStore(path, iterations=1000)
    store.set_password("correct horse battery staple")

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["algorithm"] == "pbkdf2_sha256"
    assert payload["salt"] != payload["hash"]
    assert "correct horse battery staple" not in path.read_text(encoding="utf-8")
    assert store.verify("correct horse battery staple") is True
    assert store.verify("wrong") is False


def test_login_logout_and_session_validation(tmp_path):
    store = PasswordStore(tmp_path / "password.json", iterations=1000)
    store.set_password("secret")
    service = AuthService(store)

    with pytest.raises(InvalidPasswordError):
        service.login("wrong")
    token = service.login("secret")
    service.require_session(token)
    service.logout()
    with pytest.raises(InvalidSessionError):
        service.require_session(token)


def test_lockout_after_several_failed_attempts(tmp_path):
    store = PasswordStore(tmp_path / "password.json", iterations=1000)
    store.set_password("secret")
    now = [100.0]
    service = AuthService(
        store,
        max_failed_attempts=3,
        lockout_seconds=5,
        monotonic=lambda: now[0],
    )

    for _ in range(2):
        with pytest.raises(InvalidPasswordError):
            service.login("wrong")
    with pytest.raises(AuthLockedError):
        service.login("wrong")
    with pytest.raises(AuthLockedError):
        service.login("secret")
    now[0] += 5.1
    assert service.login("secret")
