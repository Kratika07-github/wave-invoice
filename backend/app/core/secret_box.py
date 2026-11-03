"""Encrypts secrets kept in the database (e.g. a mailbox's app password).

The key comes from ENCRYPTION_KEY in .env if set (a Fernet key), otherwise it
is derived from JWT_SECRET_KEY, so nothing new has to be added to .env.
Changing that key later makes saved secrets unreadable: the mailbox then just
has to be connected again."""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings

_DEFAULT_JWT = "change-me-in-.env"


class SecretError(Exception):
    pass


def _fernet() -> Fernet:
    if settings.encryption_key:
        try:
            return Fernet(settings.encryption_key.encode())
        except ValueError as exc:
            raise SecretError("ENCRYPTION_KEY in the backend .env isn't a valid key.") from exc
    secret = settings.jwt_secret_key or ""
    if not secret or secret == _DEFAULT_JWT:
        raise SecretError("Set JWT_SECRET_KEY in the backend .env to a real secret first (it is used to protect "
                          "saved passwords).")
    key = hashlib.sha256(("email-intake:" + secret).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def seal(text: str) -> str:
    return _fernet().encrypt(text.encode()).decode()


def unseal(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise SecretError("The saved password can't be read any more (the app's secret key changed). "
                          "Disconnect and connect the mailbox again.") from exc
