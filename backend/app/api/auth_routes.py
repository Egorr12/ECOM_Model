"""Вход и выход. Сессия — httpOnly-cookie на 12 часов; CSRF-токен — в отдельной cookie для фронтенда."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.audit import audit
from app.auth import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    SESSION_TTL_S,
    CurrentUser,
    make_session_token,
    new_csrf_token,
    verify_password,
)
from app.config import get_settings
from app.db import models as m
from app.db.session import get_engine

router = APIRouter(prefix="/auth", tags=["Вход"])
FAILS_WINDOW_S, FAILS_LIMIT = 300, 5
_fails: dict[str, deque[float]] = defaultdict(deque)


class LoginIn(BaseModel):
    login: str
    password: str


class UserOut(BaseModel):
    id: int
    login: str
    name: str | None
    role: str


def _too_many(login: str) -> bool:
    q, now = _fails[login], time.time()
    while q and now - q[0] > FAILS_WINDOW_S:
        q.popleft()
    return len(q) >= FAILS_LIMIT


def _set_cookies(resp: Response, user_id: int) -> None:
    s = get_settings()
    token = make_session_token(user_id, s.app_secret.get_secret_value())
    resp.set_cookie(
        SESSION_COOKIE, token, max_age=SESSION_TTL_S, httponly=True, samesite="strict", secure=s.cookie_secure, path="/"
    )
    resp.set_cookie(
        CSRF_COOKIE,
        new_csrf_token(),
        max_age=SESSION_TTL_S,
        httponly=False,
        samesite="strict",
        secure=s.cookie_secure,
        path="/",
    )


@router.post("/login", response_model=UserOut)
def login(body: LoginIn, response: Response) -> UserOut:
    key = body.login.strip().lower()
    if _too_many(key):
        raise HTTPException(429, "Слишком много неудачных попыток — подождите 5 минут")
    with Session(get_engine()) as s:
        u = s.scalar(select(m.AppUser).where(func.lower(m.AppUser.login) == key))
    ok = u is not None and u.active and verify_password(u.password_hash, body.password)
    with get_engine().begin() as conn:
        audit(conn, body.login, "login" if ok else "login_failed", "app_user", u.id if u else None)
    if not ok or u is None:
        _fails[key].append(time.time())
        raise HTTPException(401, "Неверный логин или пароль")
    _fails.pop(key, None)
    _set_cookies(response, u.id)
    return UserOut(id=u.id, login=u.login, name=u.name, role=u.role)


@router.post("/logout", status_code=204)
def logout(response: Response, user: Annotated[CurrentUser, Depends(current_user)]) -> None:
    with get_engine().begin() as conn:
        audit(conn, user.login, "logout", "app_user", user.id)
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


@router.get("/me", response_model=UserOut)
def me(request: Request, response: Response, user: Annotated[CurrentUser, Depends(current_user)]) -> UserOut:
    if CSRF_COOKIE not in request.cookies:  # например, cookie удалили вручную — выдаём заново
        response.set_cookie(
            CSRF_COOKIE,
            new_csrf_token(),
            max_age=SESSION_TTL_S,
            httponly=False,
            samesite="strict",
            secure=get_settings().cookie_secure,
            path="/",
        )
    return UserOut(id=user.id, login=user.login, name=user.name, role=user.role)
