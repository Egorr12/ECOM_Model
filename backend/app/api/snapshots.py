"""Снапшоты, запуск обновления и ручная загрузка файла-источника (смотреть — viewer, запускать — planner)."""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Planner, Viewer
from app.config import get_settings
from app.connectors.registry import SOURCES_BY_CODE
from app.db import models as m
from app.db.session import get_engine
from app.db.store import read_settings
from app.pipeline.config import source_config
from app.pipeline.refresh import RefreshBusyError, RefreshOptions, start_refresh_in_background

router = APIRouter(tags=["Снапшоты"])
MAX_UPLOAD_BYTES = 50 * 1024 * 1024


class SourceLoadOut(BaseModel):
    source_code: str
    title: str
    status: str
    rows: int
    qty_sum: float
    source_ts: dt.datetime | None
    file_name: str | None
    error_text: str | None
    duration_ms: int
    copied_from_snapshot_id: int | None


class SnapshotOut(BaseModel):
    id: int
    started_at: dt.datetime
    finished_at: dt.datetime | None
    status: str
    trigger: str
    base_snapshot_id: int | None
    plan_version_id: int | None
    error_text: str | None
    warnings: list[Any]


class SnapshotDetail(SnapshotOut):
    sources: list[SourceLoadOut]


class RefreshIn(BaseModel):
    sources: list[str] | None = None
    recalc_only: bool = False


class RefreshOut(BaseModel):
    snapshot_id: int


def _snap(s: m.Snapshot) -> dict[str, Any]:
    return {c: getattr(s, c) for c in SnapshotOut.model_fields}


@router.get("/snapshots", response_model=list[SnapshotOut])
def list_snapshots(_: Viewer, limit: int = 50) -> list[dict[str, Any]]:
    with Session(get_engine()) as session:
        rows = session.scalars(select(m.Snapshot).order_by(m.Snapshot.id.desc()).limit(min(limit, 500))).all()
        return [_snap(s) for s in rows]


@router.get("/snapshots/{snapshot_id}", response_model=SnapshotDetail)
def get_snapshot(snapshot_id: int, _: Viewer) -> dict[str, Any]:
    with Session(get_engine()) as session:
        s = session.get(m.Snapshot, snapshot_id)
        if s is None:
            raise HTTPException(404, f"Снапшот {snapshot_id} не найден")
        loads = session.scalars(
            select(m.SourceLoad).where(m.SourceLoad.snapshot_id == snapshot_id).order_by(m.SourceLoad.id)
        ).all()
        sources = [
            {
                **{c: getattr(ld, c) for c in SourceLoadOut.model_fields if c != "title"},
                "title": SOURCES_BY_CODE[ld.source_code].title if ld.source_code in SOURCES_BY_CODE else ld.source_code,
            }
            for ld in loads
        ]
        return {**_snap(s), "sources": sources}


def _start(opts: RefreshOptions) -> int:
    engine = get_engine()
    with engine.connect() as conn:
        cfg = source_config(get_settings(), read_settings(conn))
    try:
        return start_refresh_in_background(engine, cfg, opts)
    except RefreshBusyError as e:
        raise HTTPException(409, "Обновление уже идёт — дождитесь его окончания") from e


@router.post("/refresh", response_model=RefreshOut, status_code=202)
def post_refresh(body: RefreshIn, user: Planner) -> RefreshOut:
    unknown = [c for c in body.sources or [] if c not in SOURCES_BY_CODE]
    if unknown:
        raise HTTPException(422, f"Неизвестные источники: {', '.join(unknown)}")
    opts = RefreshOptions(
        trigger="recalc" if body.recalc_only else "manual",
        sources=body.sources,
        recalc_only=body.recalc_only,
        user=user.login,
    )
    return RefreshOut(snapshot_id=_start(opts))


@router.post("/files/upload/{source}", response_model=RefreshOut, status_code=202)
async def upload_file(source: str, file: Annotated[UploadFile, File()], user: Planner) -> RefreshOut:
    """Ручная загрузка файла-источника (если папка недоступна): тот же парсер, частичное обновление."""
    spec = SOURCES_BY_CODE.get(source)
    if spec is None or spec.group != "file" or spec.file is None:
        raise HTTPException(422, f"Источник {source} не файловый или не существует")
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Файл больше 50 МБ")
    suffix = Path(spec.file.file_name).suffix
    if Path(file.filename or "").suffix.lower() != suffix.lower():
        raise HTTPException(422, f"Ожидается файл {suffix} ({spec.file.file_name})")
    folder = get_settings().data_dir / "uploads" / source
    folder.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    safe = re.sub(r"[^\w.\- ]", "_", Path(spec.file.file_name).stem)
    path = folder / f"{safe}_{stamp}{suffix}"
    path.write_bytes(data)
    opts = RefreshOptions(trigger="file", sources=[source], source_overrides={source: path}, user=user.login)
    return RefreshOut(snapshot_id=_start(opts))
