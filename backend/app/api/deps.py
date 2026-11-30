"""Общие зависимости API: пользователь и роль, CSRF, выбор снапшота, кэш данных снапшота."""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from typing import Annotated, Any

import pandas as pd
from fastapi import Depends, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE, CurrentUser, Role, read_session_token
from app.config import get_settings
from app.db import models as m
from app.db.session import get_engine
from app.db.store import read_frame, read_settings
from app.settings_schema import defaults

MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


def current_user(request: Request) -> CurrentUser:
    token = request.cookies.get(SESSION_COOKIE)
    uid = read_session_token(token, get_settings().app_secret.get_secret_value()) if token else None
    if uid is None:
        raise HTTPException(401, "Нужно войти в систему")
    with Session(get_engine()) as s:
        u = s.get(m.AppUser, uid)
        if u is None or not u.active:
            raise HTTPException(401, "Учётная запись отключена или удалена")
        user = CurrentUser(id=u.id, login=u.login, name=u.name, role=u.role)  # type: ignore[arg-type]
    if request.method in MUTATING:
        cookie, header = request.cookies.get(CSRF_COOKIE), request.headers.get(CSRF_HEADER)
        if not cookie or not header or cookie != header:
            raise HTTPException(403, "Нет CSRF-токена: обновите страницу")
    return user


def require(role: Role) -> Callable[..., CurrentUser]:
    def dep(user: Annotated[CurrentUser, Depends(current_user)]) -> CurrentUser:
        if not user.can(role):
            raise HTTPException(403, f"Недостаточно прав: нужна роль {role}")
        return user

    return dep


Viewer = Annotated[CurrentUser, Depends(require("viewer"))]
Planner = Annotated[CurrentUser, Depends(require("planner"))]
Admin = Annotated[CurrentUser, Depends(require("admin"))]


def latest_snapshot_id() -> int | None:
    with get_engine().connect() as conn:
        v = conn.execute(select(func.max(m.Snapshot.id)).where(m.Snapshot.status.in_(["ok", "partial"]))).scalar()
    return int(v) if v is not None else None


def resolve_snapshot(
    snapshot: Annotated[int | None, Query(description="id снапшота; по умолчанию — последний")] = None,
) -> int:
    sid = snapshot if snapshot is not None else latest_snapshot_id()
    if sid is None:
        raise HTTPException(404, "Снапшотов ещё нет: запустите обновление")
    with get_engine().connect() as conn:
        status = conn.execute(select(m.Snapshot.status).where(m.Snapshot.id == sid)).scalar()
    if status is None:
        raise HTTPException(404, f"Снапшот {sid} не найден")
    if status == "running":
        raise HTTPException(409, f"Снапшот {sid} ещё считается")
    return sid


SnapshotId = Annotated[int, Depends(resolve_snapshot)]


@lru_cache(maxsize=48)
def _cached_frame(table: str, snapshot_id: int) -> pd.DataFrame:
    order = "position" if table == "fbs_row" else "id"
    with get_engine().connect() as conn:
        return read_frame(conn, table, snapshot_id, order_by=order)


def frame(table: str, snapshot_id: int) -> pd.DataFrame:
    """Данные снапшота (неизменяемые после записи) — из кэша в памяти; копия, чтобы вызывающий мог менять."""
    return _cached_frame(table, snapshot_id).copy()


def clear_cache() -> None:
    _cached_frame.cache_clear()


def setting_values() -> dict[str, Any]:
    with get_engine().connect() as conn:
        return defaults() | read_settings(conn)
