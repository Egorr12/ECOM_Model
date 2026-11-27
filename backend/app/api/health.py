"""GET /api/health — статус БД, доступность папок и КХД, время последнего снапшота."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from app import __version__
from app.config import get_settings

router = APIRouter(tags=["Служебное"])

CheckStatus = Literal["ok", "error", "not_configured"]


class Check(BaseModel):
    status: CheckStatus
    detail: str | None = None


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    connectors_mode: str
    marketplace_write_enabled: bool
    database: Check
    dwh: Check
    folders: dict[str, Check]
    last_snapshot_at: str | None


def _folder_check(path: Path | None) -> Check:
    if path is None:
        return Check(status="not_configured", detail="путь не задан в .env")
    if not path.exists():
        return Check(status="error", detail="папка недоступна")
    if not os.access(path, os.R_OK):
        return Check(status="error", detail="нет прав на чтение")
    return Check(status="ok")


@router.get("/health", response_model=Health)
def get_health() -> Health:
    s = get_settings()
    last_snapshot_at: str | None = None
    if not s.database_url:
        database = Check(status="not_configured", detail="DATABASE_URL не задан")
    else:
        try:
            from sqlalchemy import func, select

            from app.db import models as m
            from app.db.session import get_engine

            with get_engine().connect() as conn:
                last = conn.execute(
                    select(func.max(m.Snapshot.finished_at)).where(m.Snapshot.status.in_(["ok", "partial"]))
                ).scalar()
            last_snapshot_at = last.isoformat() if last else None
            database = Check(status="ok")
        except Exception as e:
            database = Check(status="error", detail=f"нет соединения с БД ({e.__class__.__name__})")
    dwh = (
        Check(status="ok", detail="задано (проверка соединения — этап 3)")
        if s.dwh_url
        else Check(status="not_configured", detail="DWH_URL не задан")
    )
    folders = {
        "DIR_MP_EXPORTS": _folder_check(s.dir_mp_exports),
        "DIR_1C_EXPORTS": _folder_check(s.dir_1c_exports),
        "DIR_FF_EXPORTS": _folder_check(s.dir_ff_exports),
        "FILE_SKU_REF": _folder_check(s.file_sku_ref),
    }
    degraded = any(c.status == "error" for c in [database, dwh, *folders.values()])
    return Health(
        status="degraded" if degraded else "ok",
        version=__version__,
        connectors_mode=s.connectors_mode.value,
        marketplace_write_enabled=s.marketplace_write_enabled,
        database=database,
        dwh=dwh,
        folders=folders,
        last_snapshot_at=last_snapshot_at,
    )
