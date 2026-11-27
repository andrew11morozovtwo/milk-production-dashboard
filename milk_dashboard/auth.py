from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

from .config import (
    ADMIN_LOCKOUT_SECONDS,
    ADMIN_MAX_FAILED_ATTEMPTS,
    PASSWORD_FILENAME,
    PASSWORD_ITERATIONS,
)


class PasswordNotConfiguredError(Exception):
    pass


class InvalidPasswordError(Exception):
    pass


class AuthLockedError(Exception):
    def __init__(self, retry_after: float) -> None:
        super().__init__("Слишком много неудачных попыток. Повторите позже.")
        self.retry_after = retry_after


class InvalidSessionError(Exception):
    pass


class PasswordStore:
    """Локальный солёный PBKDF2-хеш. Открытый пароль не сохраняется."""

    def __init__(self, path: Path | str, *, iterations: int = PASSWORD_ITERATIONS) -> None:
        self.path = Path(path).expanduser().resolve()
        self.iterations = iterations

    def is_configured(self) -> bool:
        return self.path.is_file()

    def set_password(self, password: str) -> None:
        if not password:
            raise ValueError("Пароль не может быть пустым.")
        salt = secrets.token_bytes(16)
        digest = self._derive(password, salt, self.iterations)
        payload = {
            "version": 1,
            "algorithm": "pbkdf2_sha256",
            "iterations": self.iterations,
            "salt": base64.b64encode(salt).decode("ascii"),
            "hash": base64.b64encode(digest).decode("ascii"),
            "created_at": datetime.now().astimezone().isoformat(),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temp_name = tempfile.mkstemp(
            prefix=".password-", suffix=".json", dir=self.path.parent
        )
        temp_path = Path(temp_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                json.dump(payload, output, ensure_ascii=False, indent=2)
                output.flush()
                os.fsync(output.fileno())
            try:
                os.chmod(temp_path, 0o600)
            except OSError:
                pass
            os.replace(temp_path, self.path)
        finally:
            temp_path.unlink(missing_ok=True)

    def verify(self, password: str) -> bool:
        payload = self._read_payload()
        salt = base64.b64decode(payload["salt"])
        expected = base64.b64decode(payload["hash"])
        actual = self._derive(password, salt, int(payload["iterations"]))
        return hmac.compare_digest(expected, actual)

    def _read_payload(self) -> dict:
        if not self.is_configured():
            raise PasswordNotConfiguredError("Пароль администратора не установлен.")
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            if payload.get("algorithm") != "pbkdf2_sha256":
                raise ValueError("Неподдерживаемый формат хеша.")
            base64.b64decode(payload["salt"], validate=True)
            base64.b64decode(payload["hash"], validate=True)
            if int(payload["iterations"]) <= 0:
                raise ValueError("Некорректное число итераций.")
            return payload
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            raise PasswordNotConfiguredError(
                "Файл пароля администратора повреждён. Установите пароль заново."
            ) from exc

    @staticmethod
    def _derive(password: str, salt: bytes, iterations: int) -> bytes:
        return hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt,
            iterations,
            dklen=32,
        )


class AuthService:
    """Проверка пароля, задержка после неудач и серверная сессия админки."""

    SESSION_TTL_SECONDS = 8 * 60 * 60

    def __init__(
        self,
        store: PasswordStore,
        *,
        max_failed_attempts: int = ADMIN_MAX_FAILED_ATTEMPTS,
        lockout_seconds: float = ADMIN_LOCKOUT_SECONDS,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.store = store
        self.max_failed_attempts = max_failed_attempts
        self.lockout_seconds = lockout_seconds
        self._monotonic = monotonic
        self._lock = threading.RLock()
        self._failed_attempts = 0
        self._locked_until = 0.0
        self._session_token: str | None = None
        self._session_expires = 0.0

    def is_configured(self) -> bool:
        return self.store.is_configured()

    def login(self, password: str) -> str:
        with self._lock:
            now = self._monotonic()
            if now < self._locked_until:
                raise AuthLockedError(self._locked_until - now)
            if not self.store.is_configured():
                raise PasswordNotConfiguredError("Пароль администратора не установлен.")
            if not self.store.verify(password):
                self._failed_attempts += 1
                if self._failed_attempts >= self.max_failed_attempts:
                    self._locked_until = now + self.lockout_seconds
                    self._failed_attempts = 0
                    raise AuthLockedError(self.lockout_seconds)
                raise InvalidPasswordError("Неверный пароль.")
            self._failed_attempts = 0
            self._locked_until = 0.0
            self._session_token = secrets.token_urlsafe(32)
            self._session_expires = now + self.SESSION_TTL_SECONDS
            return self._session_token

    def require_session(self, token: str | None) -> None:
        with self._lock:
            now = self._monotonic()
            if (
                not token
                or self._session_token is None
                or not hmac.compare_digest(token, self._session_token)
                or now >= self._session_expires
            ):
                raise InvalidSessionError("Требуется повторный вход в админку.")

    def logout(self) -> None:
        with self._lock:
            self._session_token = None
            self._session_expires = 0.0
