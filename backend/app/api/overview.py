"""Пульт, «Контроль», карточка SKU, поиск SKU и агрегаты S&OE."""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any

import pandas as pd
from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import Date, cast, func, select
from sqlalchemy.orm import Session

from app.api.deps import SnapshotId, Viewer, frame
from app.api.query import aggregate, clean, records
from app.api.tables import CALC, CS, FBS, _calc
from app.calc import rules
from app.db import models as m
from app.db.session import get_engine
from app.quality import compute as compute_quality

router = APIRouter(tags=["Обзор"])
CARD_ORDER = [("Ozon", "FBO"), ("WB", "FBO"), ("ЯМ", "FBY"), ("ФФ", "ФФ")]


def daily_snapshots(since: dt.date, until: dt.date | None = None) -> dict[dt.date, int]:
    """Последний успешный снапшот каждого дня (для трендов, истории и S&OE)."""
    day = cast(m.Snapshot.started_at, Date)
    q = select(day, func.max(m.Snapshot.id)).where(m.Snapshot.status.in_(["ok", "partial"]), day >= since)
    if until is not None:
        q = q.where(day <= until)
    with get_engine().connect() as conn:
        return {d: int(i) for d, i in conn.execute(q.group_by(day).order_by(day)).all()}


def calc_by_day(ids: dict[dt.date, int], by: list[str], article: str | None = None) -> pd.DataFrame:
    """Суммы запаса и точного спроса по дням (SQL-агрегация) → DOS = сумма / сумма."""
    if not ids:
        return pd.DataFrame(
            columns=["date", *by, "available", "stock_with_inbound", "demand", "dos_now", "dos_inbound"]
        )
    t = m.CalcRow.__table__
    cols = [t.c[c] for c in by]
    q = select(
        t.c.snapshot_id,
        *cols,
        func.sum(t.c.available),
        func.sum(t.c.stock_with_inbound),
        func.sum(t.c.demand_day_exact),
        func.sum(t.c.need_rounded),
        func.sum(t.c.can_from_cs),
    ).where(t.c.snapshot_id.in_(list(ids.values())))
    if article:
        q = q.where(t.c.article == article)
    with get_engine().connect() as conn:
        rows = conn.execute(q.group_by(t.c.snapshot_id, *cols)).all()
    df = pd.DataFrame(
        rows, columns=["snapshot_id", *by, "available", "stock_with_inbound", "demand", "need_rounded", "can_from_cs"]
    )
    day_of = {v: k for k, v in ids.items()}
    df.insert(0, "date", df.pop("snapshot_id").map(day_of))
    den = df["demand"].where(df["demand"] > 0)
    df["dos_now"] = (df["available"] / den).round(1)
    df["dos_inbound"] = (df["stock_with_inbound"] / den).round(1)
    df["demand"] = df["demand"].round(2)
    return df.sort_values(["date", *by]).reset_index(drop=True)


def _snapshot_info(sid: int) -> dict[str, Any]:
    with Session(get_engine()) as s:
        snap = s.get_one(m.Snapshot, sid)
        loads = s.scalars(select(m.SourceLoad).where(m.SourceLoad.snapshot_id == sid)).all()
        return {
            "id": sid,
            "started_at": snap.started_at.isoformat(),
            "status": snap.status,
            "trigger": snap.trigger,
            "sources": {st: sum(1 for x in loads if x.status == st) for st in ("ok", "stale", "no_data", "error")},
            "oldest_source_ts": clean(min((x.source_ts for x in loads if x.source_ts), default=None)),
        }


@router.get("/dashboard")
def dashboard(sid: SnapshotId, _: Viewer) -> dict[str, Any]:
    """Пульт одним ответом: карточки площадок, матрица канал × статус, FBS, ЦС, сеть, тренд DOS за 30 дней, контроль."""
    calc = _calc(sid)
    calc["pair"] = calc["platform"] + " · " + calc["channel"]
    cards = []
    for plat, ch in CARD_ORDER:
        part = calc[(calc["platform"] == plat) & (calc["channel"] == ch)]
        cards.append({"platform": plat, "channel": ch, **aggregate(part, CALC)})
    matrix = [
        {"pair": pair, "status": st, "rows": len(g), "skus": int(g["article"].nunique())}
        for (pair, st), g in calc.groupby(["pair", "status"], sort=True)
    ]
    fbs = frame("fbs_row", sid)
    fbs_block = [
        {"platform": p, "signal": s, "rows": len(g), "needs_cover": int(g["needs_cover"].sum())}
        for (p, s), g in fbs.groupby(["platform", "signal"], sort=True)
    ]
    cs = frame("cs_balance", sid)
    cs_block = {
        **{
            k: v
            for k, v in aggregate(cs, CS).items()
            if k in ("rows", "cs_free", "cs_resource", "need_total", "cs_deficit")
        },
        "skus_deficit": int((cs["cs_deficit"] > 0).sum()),
        "skus_no_cs": int((cs["cs_status"] == rules.CS_NONE).sum()),
        "by_status": cs.groupby("cs_status").size().to_dict(),
    }
    stock = frame("stock", sid)
    network = [
        {"platform": p, "indicator": i, "qty": clean(float(g["qty"].sum()))}
        for (p, i), g in stock.groupby(["platform", "indicator"], sort=True)
    ]
    trend = calc_by_day(daily_snapshots(dt.date.today() - dt.timedelta(days=30)), ["platform", "channel"])
    quality = compute_quality(sid)
    return {
        "snapshot": _snapshot_info(sid),
        "cards": cards,
        "status_matrix": matrix,
        "fbs": fbs_block,
        "fbs_totals": aggregate(fbs, FBS),
        "cs": cs_block,
        "network": network,
        "dos_trend": records(trend),
        "quality": {
            "light": quality.light,
            "blocked": quality.blocked,
            "errors": sum(c.severity == "error" for c in quality.checks),
            "warnings": sum(c.severity == "warning" for c in quality.checks),
        },
    }


@router.get("/control")
def control(sid: SnapshotId, _: Viewer) -> dict[str, Any]:
    """Экран «Контроль»: источники снапшота, проверки качества, что блокируется, последние запуски."""
    report = compute_quality(sid).as_dict()
    with Session(get_engine()) as s:
        loads = s.scalars(select(m.SourceLoad).where(m.SourceLoad.snapshot_id == sid).order_by(m.SourceLoad.id)).all()
        runs = s.scalars(select(m.Snapshot).order_by(m.Snapshot.id.desc()).limit(20)).all()
        from app.connectors.registry import SOURCES_BY_CODE

        report["sources"] = [
            {
                "source_code": x.source_code,
                "title": SOURCES_BY_CODE[x.source_code].title if x.source_code in SOURCES_BY_CODE else x.source_code,
                "status": x.status,
                "rows": x.rows,
                "qty_sum": x.qty_sum,
                "source_ts": clean(x.source_ts),
                "file_name": x.file_name,
                "error_text": x.error_text,
                "duration_ms": x.duration_ms,
                "copied_from_snapshot_id": x.copied_from_snapshot_id,
            }
            for x in loads
        ]
        report["runs"] = [
            {
                "id": r.id,
                "started_at": clean(r.started_at),
                "finished_at": clean(r.finished_at),
                "status": r.status,
                "trigger": r.trigger,
                "created_by": r.created_by,
                "error_text": r.error_text,
            }
            for r in runs
        ]
    return report


@router.get("/sku")
def search_sku(
    sid: SnapshotId, _: Viewer, q: Annotated[str, Query(min_length=2)], limit: int = 20
) -> list[dict[str, Any]]:
    """Поиск SKU по артикулу или названию (Ctrl+K)."""
    sku = frame("sku", sid)
    needle = q.strip().lower()
    hit = sku["article"].str.lower().str.contains(needle, regex=False) | sku["name"].astype(
        "string"
    ).str.lower().str.contains(needle, regex=False).fillna(False)
    found = sku[hit].assign(_exact=sku["article"].str.lower() != needle).sort_values(["_exact", "article"])
    return records(found[["article", "name", "status_1c", "abc_ozon", "abc_wb", "abc_ym"]].head(min(limit, 100)))


@router.get("/sku/{article}")
def sku_card(article: str, sid: SnapshotId, _: Viewer) -> dict[str, Any]:
    """Карточка SKU: атрибуты, строки расчёта, сток по складам, FBS, поставки, ЦС, история за 60 дней, решения."""
    article = article.strip().upper()
    sku = frame("sku", sid)
    attrs = sku[sku["article"] == article]
    calc = _calc(sid)
    rows = calc[calc["article"] == article]
    stock = frame("stock", sid)
    st = stock[stock["article"] == article]
    if attrs.empty and rows.empty and st.empty:
        raise HTTPException(404, f"Артикул {article} не найден в снапшоте {sid}")
    sup = frame("supply_raw", sid)
    fbs = frame("fbs_row", sid)
    cs = frame("cs_balance", sid)
    history = calc_by_day(daily_snapshots(dt.date.today() - dt.timedelta(days=60)), ["platform", "channel"], article)
    with Session(get_engine()) as s:
        decisions = s.scalars(
            select(m.Decision)
            .where(m.Decision.article == article, m.Decision.status != "cancelled")
            .order_by(m.Decision.id.desc())
            .limit(50)
        ).all()
        dec = [
            {
                c: clean(getattr(d, c))
                for c in (
                    "id",
                    "kind",
                    "platform",
                    "channel",
                    "location",
                    "qty",
                    "status",
                    "comment",
                    "created_by",
                    "created_at",
                    "snapshot_id",
                )
            }
            for d in decisions
        ]
    by_pair = [
        {"platform": p, "channel": c, **aggregate(g, CALC)} for (p, c), g in rows.groupby(["platform", "channel"])
    ]
    return {
        "snapshot_id": sid,
        "article": article,
        "attributes": records(attrs)[0] if len(attrs) else None,
        "totals": aggregate(rows, CALC),
        "by_channel": by_pair,
        "calc_rows": records(rows.drop(columns=["demand_day_exact", "_target_exact"])),
        "stock_by_warehouse": records(st.sort_values(["platform", "channel", "location", "warehouse", "indicator"])),
        "fbs": records(fbs[fbs["article"] == article]),
        "supplies": records(sup[sup["article"] == article].sort_values(["platform", "planned_date"])),
        "cs": records(cs[cs["article"] == article])[0] if (cs["article"] == article).any() else None,
        "history": records(history),
        "decisions": dec,
    }


@router.get("/soe")
def soe(
    _: Viewer,
    date_from: Annotated[dt.date, Query(alias="from")],
    date_to: Annotated[dt.date | None, Query(alias="to")] = None,
) -> dict[str, Any]:
    """Агрегаты для S&OE по дням (последний снапшот дня): запас, DOS, потребность по площадкам и ABC; дефицит ЦС."""
    ids = daily_snapshots(date_from, date_to)
    by_abc = calc_by_day(ids, ["platform", "channel", "abc"])
    t = m.CsBalance.__table__
    with get_engine().connect() as conn:
        rows = (
            conn.execute(
                select(
                    t.c.snapshot_id,
                    func.sum(t.c.cs_free),
                    func.sum(t.c.need_total),
                    func.sum(t.c.cs_deficit),
                    func.count().filter(t.c.cs_deficit > 0),
                )
                .where(t.c.snapshot_id.in_(list(ids.values())))
                .group_by(t.c.snapshot_id)
            ).all()
            if ids
            else []
        )
    day_of = {v: k for k, v in ids.items()}
    cs = [
        {"date": clean(day_of[r[0]]), "cs_free": r[1], "need_total": r[2], "cs_deficit": r[3], "skus_deficit": r[4]}
        for r in sorted(rows, key=lambda r: day_of[r[0]])
    ]
    return {
        "days": [{"date": d.isoformat(), "snapshot_id": i} for d, i in ids.items()],
        "by_platform_abc": records(by_abc),
        "cs": cs,
    }
