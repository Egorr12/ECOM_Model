"""Решения FBS и пополнения (ТЗ, «Решения и выгрузки»): черновик → утверждено → выгружено → загружено в кабинет.

Проверка по ЦС повторяет «5 Проверка решений» книги:
остаток ЦС после = свободно − добавки на FBS − уже опубликовано на FBS с ЦС − пополнение.
Утверждение при превышении ЦС — только с явным подтверждением; по направлению с блокировкой качества — нельзя,
пока блокировку не сняли вручную с комментарием (экран «Контроль»).
"""

from __future__ import annotations

from typing import Any, Literal

import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Planner, SnapshotId, Viewer, frame, latest_snapshot_id
from app.api.query import clean
from app.audit import audit
from app.calc import rules
from app.calc.normalize import norm_article, norm_platform
from app.db import models as m
from app.db.session import get_engine
from app.quality import compute as compute_quality
from app.quality import direction_blocks

router = APIRouter(tags=["Решения"])
Kind = Literal["fbs", "replenishment"]
ACTIVE = ("draft", "approved", "exported")  # ещё не отражены в данных снапшота
TRANSITIONS = {"draft": {"cancelled"}, "approved": {"cancelled", "draft"}, "exported": {"done", "cancelled"}}


class DecisionIn(BaseModel):
    kind: Kind
    platform: str
    channel: str | None = None
    location: str | None = None
    article: str
    qty: float = Field(gt=0)
    comment: str | None = None


class DecisionPatch(BaseModel):
    qty: float | None = Field(default=None, gt=0)
    comment: str | None = None
    status: str | None = None


def _out(d: m.Decision) -> dict[str, Any]:
    return {
        c: clean(getattr(d, c))
        for c in (
            "id",
            "kind",
            "snapshot_id",
            "platform",
            "channel",
            "location",
            "article",
            "qty",
            "comment",
            "status",
            "created_by",
            "created_at",
            "approved_by",
            "export_id",
        )
    }


def _normalize(body: DecisionIn, sid: int) -> tuple[dict[str, Any], list[str]]:
    """Проверка и нормализация решения по данным снапшота. Возвращает поля и предупреждения."""
    article = norm_article(pd.Series([body.article])).iloc[0]
    if pd.isna(article):
        raise HTTPException(422, f"Артикул «{body.article}» не похож на артикул (должен начинаться с M)")
    if body.qty != int(body.qty):
        raise HTTPException(422, "Количество — целое число штук")
    warnings: list[str] = []
    if body.kind == "fbs":
        platform = norm_platform(pd.Series([body.platform])).iloc[0]
        if pd.isna(platform):
            raise HTTPException(422, "Площадка FBS — Ozon, WB или ЯМ")
        fbs = frame("fbs_row", sid)
        if not ((fbs["platform"] == platform) & (fbs["article"] == article)).any():
            warnings.append(f"{platform} · {article} нет в очереди FBS снапшота {sid}")
        return {"platform": platform, "channel": rules.FBS, "location": rules.LOC_CS_DMD, "article": article}, warnings
    calc = frame("calc_row", sid)
    row = calc[
        (calc["platform"] == body.platform)
        & (calc["channel"] == body.channel)
        & (calc["location"] == body.location)
        & (calc["article"] == article)
    ]
    if row.empty:
        raise HTTPException(422, f"Нет строки расчёта {body.platform} · {body.channel} · {body.location} · {article}")
    r = row.iloc[0]
    if body.qty % r["pack_qty"]:
        warnings.append(f"Количество {body.qty:g} не кратно коробу ({r['pack_qty']:g} шт)")
    if body.qty > r["can_from_cs"]:
        warnings.append(f"Больше, чем «Можно с ЦС» ({r['can_from_cs']:g})")
    return {"platform": body.platform, "channel": body.channel, "location": body.location, "article": article}, warnings


@router.get("/decisions")
def list_decisions(
    _: Viewer, status: str | None = None, kind: str | None = None, article: str | None = None, limit: int = 500
) -> list[dict[str, Any]]:
    q = select(m.Decision).order_by(m.Decision.id.desc()).limit(min(limit, 5000))
    if status:
        q = q.where(m.Decision.status.in_(status.split(",")))
    if kind:
        q = q.where(m.Decision.kind == kind)
    if article:
        q = q.where(m.Decision.article == article.strip().upper())
    with Session(get_engine()) as s:
        return [_out(d) for d in s.scalars(q)]


@router.post("/decisions", status_code=201)
def create_decision(body: DecisionIn, user: Planner, sid: SnapshotId) -> dict[str, Any]:
    fields, warnings = _normalize(body, sid)
    with Session(get_engine()) as s:
        d = m.Decision(
            kind=body.kind,
            snapshot_id=sid,
            qty=float(body.qty),
            comment=body.comment,
            status="draft",
            created_by=user.login,
            **fields,
        )
        s.add(d)
        s.commit()
        out = _out(d)
    with get_engine().begin() as conn:
        audit(conn, user.login, "decision_create", "decision", out["id"], after=out)
    return {**out, "warnings": warnings}


class BatchIn(BaseModel):
    items: list[DecisionIn] = Field(min_length=1, max_length=5000)


@router.post("/decisions/batch", status_code=201)
def create_batch(body: BatchIn, user: Planner, sid: SnapshotId) -> dict[str, Any]:
    """Много черновиков одной транзакцией (ввод количеств в очереди FBS и на экране пополнения)."""
    prepared = [(item, *_normalize(item, sid)) for item in body.items]
    with Session(get_engine()) as s:
        objs = [
            m.Decision(
                kind=item.kind,
                snapshot_id=sid,
                qty=float(item.qty),
                comment=item.comment,
                status="draft",
                created_by=user.login,
                **fields,
            )
            for item, fields, _ in prepared
        ]
        s.add_all(objs)
        s.commit()
        out = [_out(d) for d in objs]
    with get_engine().begin() as conn:
        for rec in out:
            audit(conn, user.login, "decision_create", "decision", rec["id"], after=rec)
    warnings = [
        f"{rec['platform']} · {rec['article']}: {w}" for rec, (_, _, ws) in zip(out, prepared, strict=True) for w in ws
    ]
    return {"created": out, "warnings": warnings}


@router.patch("/decisions/{decision_id}")
def patch_decision(decision_id: int, body: DecisionPatch, user: Planner) -> dict[str, Any]:
    with Session(get_engine()) as s:
        d = s.get(m.Decision, decision_id)
        if d is None:
            raise HTTPException(404, "Нет такого решения")
        before = _out(d)
        if body.qty is not None or body.comment is not None:
            if d.status != "draft":
                raise HTTPException(409, "Менять количество и комментарий можно только у черновика")
            if body.qty is not None:
                if body.qty != int(body.qty):
                    raise HTTPException(422, "Количество — целое число штук")
                d.qty = float(body.qty)
            if body.comment is not None:
                d.comment = body.comment
        if body.status is not None and body.status != d.status:
            if body.status not in TRANSITIONS.get(d.status, set()):
                raise HTTPException(409, f"Нельзя перевести решение из «{d.status}» в «{body.status}»")
            d.status = body.status
        s.commit()
        after = _out(d)
    with get_engine().begin() as conn:
        audit(conn, user.login, "decision_update", "decision", decision_id, before=before, after=after)
    return after


@router.delete("/decisions/{decision_id}", status_code=204)
def delete_decision(decision_id: int, user: Planner) -> None:
    with Session(get_engine()) as s:
        d = s.get(m.Decision, decision_id)
        if d is None:
            raise HTTPException(404, "Нет такого решения")
        if d.status != "draft":
            raise HTTPException(409, "Удалить можно только черновик; утверждённое — отменить")
        before = _out(d)
        s.delete(d)
        s.commit()
    with get_engine().begin() as conn:
        audit(conn, user.login, "decision_delete", "decision", decision_id, before=before)


class CheckItem(BaseModel):
    kind: Kind
    article: str
    qty: float = Field(gt=0)


class CheckIn(BaseModel):
    items: list[CheckItem] = []
    include_saved: bool = True  # учитывать уже сохранённые черновики и утверждённые решения


def cs_check(
    sid: int, proposed: list[tuple[str, str, float]], include_saved: bool = True, exclude_ids: set[int] | None = None
) -> list[dict[str, Any]]:
    """По артикулам: свободно на ЦС, уже на FBS с ЦС, добавки FBS, пополнение, остаток ЦС после, проверка."""
    rows = list(proposed)
    if include_saved:
        with Session(get_engine()) as s:
            for d in s.scalars(select(m.Decision).where(m.Decision.status.in_(ACTIVE))):
                if exclude_ids and d.id in exclude_ids:
                    continue
                rows.append((d.kind, d.article, d.qty))
    if not rows:
        return []
    df = pd.DataFrame(rows, columns=["kind", "article", "qty"])
    df["article"] = norm_article(df["article"])
    agg = (
        df.pivot_table(index="article", columns="kind", values="qty", aggfunc="sum")
        .reindex(columns=["fbs", "replenishment"])
        .fillna(0.0)
    )
    cs = frame("cs_balance", sid).set_index("article")
    sku = frame("sku", sid).set_index("article")["name"]
    out = []
    for art, r in agg.iterrows():
        free = float(cs["cs_free"].get(art, 0.0))
        already = float(sum(cs[c].get(art, 0.0) for c in ("fbs_dmd_ozon", "fbs_dmd_wb", "fbs_dmd_ym")))
        left = free - r["fbs"] - already - r["replenishment"]
        out.append(
            {
                "article": art,
                "name": clean(sku.get(art)),
                "fbs_add": r["fbs"],
                "fbs_already": already,
                "replenishment": r["replenishment"],
                "cs_free": free,
                "cs_left": left,
                "check": "Превышает ЦС" if left < 0 else "OK",
            }
        )
    return sorted(out, key=lambda x: (x["check"] == "OK", x["article"]))


@router.post("/decisions/check")
def check_decisions(body: CheckIn, sid: SnapshotId, _: Viewer) -> list[dict[str, Any]]:
    """Проверка по ЦС без сохранения (живая проверка при вводе количеств)."""
    return cs_check(sid, [(i.kind, i.article, i.qty) for i in body.items], body.include_saved)


class ApproveIn(BaseModel):
    ids: list[int] = Field(min_length=1)
    confirm_over_cs: bool = False


@router.post("/decisions/approve")
def approve(body: ApproveIn, user: Planner) -> dict[str, Any]:
    sid = latest_snapshot_id()
    if sid is None:
        raise HTTPException(409, "Нет снапшота для проверки")
    with Session(get_engine()) as s:
        ds = s.scalars(select(m.Decision).where(m.Decision.id.in_(body.ids))).all()
        missing = set(body.ids) - {d.id for d in ds}
        if missing:
            raise HTTPException(404, f"Нет решений: {sorted(missing)}")
        not_draft = [d.id for d in ds if d.status != "draft"]
        if not_draft:
            raise HTTPException(409, f"Утвердить можно только черновики; не черновики: {not_draft}")
        blocked = set(compute_quality(sid).blocked)
        hits = sorted({b for d in ds for b in direction_blocks(d.kind, d.platform, d.channel) if b in blocked})
        if hits:
            raise HTTPException(
                409,
                f"Заблокировано контролем качества: {', '.join(hits)}. "
                "Проверьте источники или снимите блокировку с комментарием на экране «Контроль»",
            )
        articles = {d.article for d in ds}
        over = [c for c in cs_check(sid, []) if c["check"] != "OK" and c["article"] in articles]
        if over and not body.confirm_over_cs:
            raise HTTPException(
                409, {"message": "Решения превышают свободный остаток ЦС — нужно явное подтверждение", "over": over}
            )
        for d in ds:
            d.status, d.approved_by = "approved", user.login
        s.commit()
        out = [_out(d) for d in ds]
    with get_engine().begin() as conn:
        for rec in out:
            audit(
                conn,
                user.login,
                "decision_approve",
                "decision",
                rec["id"],
                after={**rec, "confirmed_over_cs": bool(over)},
            )
    return {"approved": out, "over_cs": over}


class OverrideIn(BaseModel):
    block: str
    comment: str = Field(min_length=5)


@router.post("/control/override", status_code=201)
def override_block(body: OverrideIn, user: Planner, sid: SnapshotId) -> dict[str, Any]:
    """Снять блокировку качества по направлению на этом снапшоте — только с комментарием (пишется в аудит)."""
    report = compute_quality(sid)
    raw = {b for c in report.checks if c.severity in ("error", "warning") for b in c.blocks}
    if body.block not in raw:
        raise HTTPException(422, f"На снапшоте {sid} нет блокировки «{body.block}»")
    with Session(get_engine()) as s:
        if s.scalar(
            select(m.QualityOverride.id).where(
                m.QualityOverride.snapshot_id == sid, m.QualityOverride.block == body.block
            )
        ):
            raise HTTPException(409, "Блокировка уже снята")
        s.add(m.QualityOverride(snapshot_id=sid, block=body.block, comment=body.comment, created_by=user.login))
        s.commit()
    with get_engine().begin() as conn:
        audit(
            conn, user.login, "quality_override", "snapshot", sid, after={"block": body.block, "comment": body.comment}
        )
    return {"snapshot_id": sid, "block": body.block}
