"""Конвейер обновления: lock → snapshot → источники → calc() → запись одной транзакцией.

- Источник, упавший с ошибкой, не останавливает снапшот: его строк нет, статус и текст — в source_load.
- Частичное обновление: источники вне запуска копируются из прошлого успешного снапшота с исходным source_ts.
- Пересчёт без загрузки (recalc): все источники копируются, пересчитываются только параметры/справочники/план.
- Неизменившийся файл (тот же sha256) не перечитывается.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import threading
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import Connection, Engine, delete, func, insert, select, text, update
from sqlalchemy.orm import Session

from app.calc import CalcError, calc
from app.calc.model import CalcResult
from app.config import get_settings
from app.connectors.base import FileInfo, SourceResult, SourceStatus
from app.connectors.registry import SOURCES_BY_CODE, SourceConfig, load_source
from app.db import models as m
from app.db.store import (
    active_plan,
    load_payload,
    load_refs,
    read_settings,
    save_payload,
    write_frame,
)
from app.pipeline.normalize import build_sku, build_stock_raw, build_supply_raw
from app.settings_schema import calc_settings

LOCK_KEY = 0x45434F4D  # «ECOM»: одна задача обновления за раз
TRIGGERS = ("schedule", "manual", "file", "recalc")


class RefreshBusyError(Exception):
    """Обновление уже идёт."""


@dataclass
class RefreshOptions:
    trigger: str = "manual"
    sources: list[str] | None = None  # None — все источники
    recalc_only: bool = False
    user: str | None = None
    now: dt.datetime | None = None
    source_overrides: dict[str, Any] = field(default_factory=dict)  # код → путь загруженного вручную файла


def moscow_now() -> dt.datetime:
    return dt.datetime.now(ZoneInfo(get_settings().app_tz)).replace(tzinfo=None, microsecond=0)


# ---------------------------------------------------------------- блокировка и запуск


def try_lock(conn: Connection) -> bool:
    return bool(conn.execute(select(func.pg_try_advisory_lock(LOCK_KEY))).scalar())


def unlock(conn: Connection) -> None:
    conn.execute(select(func.pg_advisory_unlock(LOCK_KEY)))


def create_snapshot(engine: Engine, opts: RefreshOptions) -> int:
    with engine.begin() as conn:
        base = last_good_snapshot(conn)
        sid = conn.execute(
            insert(m.Snapshot)
            .values(
                started_at=opts.now or moscow_now(),
                status="running",
                trigger=opts.trigger,
                base_snapshot_id=base,
                created_by=opts.user,
                warnings=[],
            )
            .returning(m.Snapshot.id)
        ).scalar_one()
        if opts.user:
            conn.execute(
                insert(m.AuditLog).values(
                    user=opts.user,
                    action="refresh",
                    entity="snapshot",
                    entity_id=str(sid),
                    after={"trigger": opts.trigger, "sources": opts.sources, "recalc_only": opts.recalc_only},
                )
            )
    return int(sid)


def refresh(engine: Engine, cfg: SourceConfig, opts: RefreshOptions | None = None) -> int:
    """Синхронное обновление (CLI, тесты). Возвращает id снапшота."""
    opts = opts or RefreshOptions()
    with engine.connect() as lock_conn:
        if not try_lock(lock_conn):
            raise RefreshBusyError("Обновление уже идёт")
        try:
            sid = create_snapshot(engine, opts)
            run_snapshot(engine, cfg, sid, opts)
            return sid
        finally:
            unlock(lock_conn)
            lock_conn.commit()


def start_refresh_in_background(engine: Engine, cfg: SourceConfig, opts: RefreshOptions) -> int:
    """Для API: снапшот создаётся сразу (его id возвращается), расчёт идёт в фоне под той же блокировкой."""
    lock_conn = engine.connect()
    if not try_lock(lock_conn):
        lock_conn.close()
        raise RefreshBusyError("Обновление уже идёт")
    try:
        sid = create_snapshot(engine, opts)
    except Exception:
        unlock(lock_conn)
        lock_conn.close()
        raise

    def work() -> None:
        try:
            run_snapshot(engine, cfg, sid, opts)
        finally:
            unlock(lock_conn)
            lock_conn.commit()
            lock_conn.close()

    threading.Thread(target=work, name=f"refresh-{sid}", daemon=True).start()
    return sid


# ---------------------------------------------------------------- снапшот


def last_good_snapshot(conn: Connection, before: int | None = None) -> int | None:
    q = select(func.max(m.Snapshot.id)).where(m.Snapshot.status.in_(["ok", "partial"]))
    if before is not None:
        q = q.where(m.Snapshot.id < before)
    v = conn.execute(q).scalar()
    return int(v) if v is not None else None


def _base_results(conn: Connection, base: int | None, codes: Iterable[str]) -> dict[str, SourceResult]:
    """Результаты источников прошлого снапшота (данные из source_payload)."""
    if base is None:
        return {}
    rows = (
        Session(bind=conn)
        .scalars(
            select(m.SourceLoad).where(m.SourceLoad.snapshot_id == base, m.SourceLoad.source_code.in_(list(codes)))
        )
        .all()
    )
    out: dict[str, SourceResult] = {}
    for r in rows:
        frame = load_payload(conn, r.payload_hash) if r.payload_hash else None
        files = (
            [FileInfo(r.file_name, r.file_size or 0, r.file_mtime, r.file_sha256)]
            if r.file_name and r.file_sha256 and r.file_mtime
            else []
        )
        out[r.source_code] = SourceResult(
            code=r.source_code,
            kind=r.kind,  # type: ignore[arg-type]
            status=SourceStatus(r.status),
            frame=frame,
            source_ts=r.source_ts,
            files=files,
            error_text=r.error_text,
            copied_from_snapshot=r.copied_from_snapshot_id or base,
        )
    return out


def _restale(res: SourceResult, cfg: SourceConfig, now: dt.datetime) -> SourceResult:
    """Скопированный источник мог устареть с прошлого снапшота."""
    limit = cfg.stale_hours.get(res.code)
    old = res.source_ts is not None and limit is not None and now - res.source_ts > dt.timedelta(hours=limit)
    if res.status == SourceStatus.ok and old and res.source_ts is not None and limit is not None:
        res.status = SourceStatus.stale
        res.error_text = f"Данные старше {limit:g} ч (от {res.source_ts:%d.%m.%Y %H:%M})"
    return res


def collect_sources(
    engine: Engine, cfg: SourceConfig, sid: int, opts: RefreshOptions, now: dt.datetime
) -> list[SourceResult]:
    with engine.connect() as conn:
        base = conn.execute(select(m.Snapshot.base_snapshot_id).where(m.Snapshot.id == sid)).scalar()
        all_codes = [s.code for s in cfg.enabled()]
        prev = _base_results(conn, base, all_codes)
        wanted = set() if opts.recalc_only else set(opts.sources or all_codes)
        to_load = [c for c in all_codes if c in wanted or c not in prev]

        def reuse(code: str, sha: str) -> pd.DataFrame | None:
            p = prev.get(code)
            if p and p.files and p.files[0].sha256 == sha and p.frame is not None and p.usable:
                return p.frame
            return None

        def one(code: str) -> SourceResult:
            spec = SOURCES_BY_CODE[code]
            override = opts.source_overrides.get(code)
            c = cfg
            if override is not None:
                c = SourceConfig(**{**cfg.__dict__, "file_paths": {**cfg.file_paths, code: override}})
            return load_source(spec, c, now, reuse=reuse)

        with ThreadPoolExecutor(max_workers=4) as pool:
            loaded = dict(zip(to_load, pool.map(one, to_load), strict=True))
    return [loaded[c] if c in loaded else _restale(prev[c], cfg, now) for c in all_codes]


def _params_snapshot(settings: dict[str, Any], refs: Any, plan_version: int | None) -> dict[str, Any]:
    def records(df: pd.DataFrame) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = json.loads(df.to_json(orient="records", force_ascii=False))
        return out

    return {
        "settings": settings,
        "refs": {
            k: records(getattr(refs, k))
            for k in [
                "norm",
                "channel_share",
                "location_share",
                "warehouse",
                "client",
                "cluster_alias",
                "supply_status",
            ]
        },
        "plan_version_id": plan_version,
    }


def run_snapshot(engine: Engine, cfg: SourceConfig, sid: int, opts: RefreshOptions) -> None:
    now = opts.now or moscow_now()
    try:
        results = collect_sources(engine, cfg, sid, opts, now)
        with engine.connect() as conn:
            values = read_settings(conn)
            orders = next((r.frame for r in results if r.kind == "orders_share" and r.usable), None)
            refs = load_refs(conn, orders)
            plan_version, plan = active_plan(conn)

        stock_raw = build_stock_raw(results)
        supply_raw = build_supply_raw(results, refs, now.date())
        sku = build_sku(results)
        result: CalcResult | None = None
        calc_error: str | None = None
        try:
            result = calc(stock_raw, supply_raw, sku, plan, calc_settings(values), refs)
        except CalcError as e:
            calc_error = str(e)

        params = _params_snapshot(values, refs, plan_version)
        params_hash = hashlib.sha256(json.dumps(params, sort_keys=True, default=str).encode()).hexdigest()
        bad = [r for r in results if r.status != SourceStatus.ok]
        status = "failed" if result is None else ("partial" if bad else "ok")
        warnings = [f"{SOURCES_BY_CODE[r.code].title}: {r.error_text or r.status.value}" for r in bad]
        warnings += result.warnings if result else []

        with engine.begin() as conn:
            conn.execute(insert(m.SnapshotParams).values(snapshot_id=sid, params=params))
            code_of_source: dict[str, str] = {}
            for r in results:
                payload = save_payload(conn, r.kind, r.frame) if r.frame is not None else None
                f0 = r.files[0] if r.files else None
                conn.execute(
                    insert(m.SourceLoad).values(
                        snapshot_id=sid,
                        source_code=r.code,
                        kind=r.kind,
                        status=r.status.value,
                        rows=r.rows,
                        qty_sum=r.qty_sum,
                        source_ts=r.source_ts,
                        file_name=f0.name if f0 else None,
                        file_sha256=f0.sha256 if f0 else None,
                        file_size=f0.size if f0 else None,
                        file_mtime=f0.mtime if f0 else None,
                        error_text=r.error_text,
                        duration_ms=r.duration_ms,
                        copied_from_snapshot_id=r.copied_from_snapshot,
                        payload_hash=payload,
                    )
                )
                if r.kind == "stock" and r.frame is not None and not r.frame.empty:
                    code_of_source.update(dict.fromkeys(r.frame["source"].unique(), r.code))
            if not stock_raw.empty:
                write_frame(
                    conn, "stock_raw", sid, stock_raw.assign(source_code=stock_raw["source"].map(code_of_source))
                )
            if not supply_raw.empty:
                sup_code = {"Ozon": "OZ_SUP", "WB": "WB_SUP", "ЯМ": "YM_SUP"}
                write_frame(
                    conn, "supply_raw", sid, supply_raw.assign(source_code=supply_raw["platform"].map(sup_code))
                )
            write_frame(conn, "sku", sid, sku)
            if result is not None:
                write_frame(conn, "stock", sid, result.stock)
                write_frame(conn, "calc_row", sid, result.calc_row)
                write_frame(conn, "cs_balance", sid, result.cs_balance)
                write_frame(conn, "fbs_row", sid, result.fbs_row.assign(position=range(1, len(result.fbs_row) + 1)))
            conn.execute(
                update(m.Snapshot)
                .where(m.Snapshot.id == sid)
                .values(
                    status=status,
                    finished_at=moscow_now(),
                    params_hash=params_hash,
                    plan_version_id=plan_version,
                    error_text=calc_error,
                    warnings=warnings,
                )
            )
    except Exception as e:
        with engine.begin() as conn:
            conn.execute(
                update(m.Snapshot)
                .where(m.Snapshot.id == sid)
                .values(status="failed", finished_at=moscow_now(), error_text=f"{e.__class__.__name__}: {e}")
            )
        raise


# ---------------------------------------------------------------- обслуживание


def changed_file_sources(engine: Engine, cfg: SourceConfig) -> list[str]:
    """Файловые источники, у которых sha256 отличается от последнего снапшота (для опроса папок)."""
    from app.connectors.registry import source_path

    with engine.connect() as conn:
        base = last_good_snapshot(conn)
        known = (
            dict(
                conn.execute(
                    select(m.SourceLoad.source_code, m.SourceLoad.file_sha256).where(m.SourceLoad.snapshot_id == base)
                ).all()
            )
            if base
            else {}
        )
    changed = []
    for spec in cfg.enabled():
        if spec.group != "file" or spec.code in cfg.db_variants:
            continue
        try:
            path = source_path(spec, cfg)
        except Exception:
            continue
        if path.is_file() and FileInfo.of(path, cfg.tz).sha256 != known.get(spec.code):
            changed.append(spec.code)
    return changed


def cleanup_snapshots(conn: Connection, now: dt.datetime, keep_days: int, keep_daily: bool) -> int:
    """90 дней — все снапшоты; старше — один (последний успешный) в сутки, если keep_daily."""
    border = now - dt.timedelta(days=keep_days)
    old = select(m.Snapshot.id).where(m.Snapshot.started_at < border)
    if keep_daily:
        daily = (
            select(func.max(m.Snapshot.id))
            .where(m.Snapshot.status.in_(["ok", "partial"]))
            .group_by(func.date(m.Snapshot.started_at))
        )
        old = old.where(m.Snapshot.id.not_in(daily))
    n = conn.execute(delete(m.Snapshot).where(m.Snapshot.id.in_(old))).rowcount
    conn.execute(
        text(
            f"DELETE FROM {m.SCHEMA}.source_payload p WHERE NOT EXISTS "
            f"(SELECT 1 FROM {m.SCHEMA}.source_load l WHERE l.payload_hash = p.hash)"
        )
    )
    return int(n or 0)
