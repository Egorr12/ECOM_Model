"""Вход, сессии и роли (ТЗ, «Безопасность, роли и аудит»).

- Пароли — argon2.
- Сессия — httpOnly-cookie на 12 часов: подписанный HMAC-SHA256 токен (APP_SECRET) с id пользователя и сроком.
  Пользователь перечитывается из БД на каждом запросе: отключённый пользователь теряет доступ сразу.
- CSRF для изменяющих запросов — double-submit: cookie `ecom_csrf` (читается фронтендом) и заголовок X-CSRF-Token.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from typing import Literal

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

Role = Literal["viewer", "planner", "admin"]
ROLES: tuple[Role, ...] = ("viewer", "planner", "admin")
ROLE_RANK = {"viewer": 0, "planner": 1, "admin": 2}
SESSION_COOKIE = "ecom_session"
CSRF_COOKIE = "ecom_csrf"
CSRF_HEADER = "X-CSRF-Token"
SESSION_TTL_S = 12 * 3600
MIN_PASSWORD_LEN = 10

_hasher = PasswordHasher()


@dataclass(frozen=True)
class CurrentUser:
    id: int
    login: str
    name: str | None
    role: Role

    def can(self, role: Role) -> bool:
        return ROLE_RANK[self.role] >= ROLE_RANK[role]


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD_LEN:
        raise ValueError(f"Пароль короче {MIN_PASSWORD_LEN} символов")
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _key(secret: str) -> bytes:
    if len(secret) < 32:
        raise RuntimeError("APP_SECRET не задан или короче 32 символов")
    return hashlib.sha256(("ecom-session:" + secret).encode()).digest()


def make_session_token(user_id: int, secret: str, now: float | None = None) -> str:
    payload = _b64(
        json.dumps(
            {"u": user_id, "exp": int((time.time() if now is None else now) + SESSION_TTL_S), "n": secrets.token_hex(8)}
        ).encode()
    )
    sig = _b64(hmac.new(_key(secret), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def read_session_token(token: str, secret: str, now: float | None = None) -> int | None:
    """id пользователя или None (подделка, истёк срок, мусор)."""
    try:
        payload, sig = token.split(".", 1)
        want = _b64(hmac.new(_key(secret), payload.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, want):
            return None
        data = json.loads(_unb64(payload))
        if int(data["exp"]) < (time.time() if now is None else now):
            return None
        return int(data["u"])
    except (ValueError, KeyError, TypeError):
        return None


def new_csrf_token() -> str:
    return secrets.token_urlsafe(24)
