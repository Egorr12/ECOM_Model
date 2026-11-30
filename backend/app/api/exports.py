"""Выгрузки по утверждённым решениям (ТЗ, «Выгрузки»).

- WB FBS: Баркод | Количество; Ozon FBS: Склад | Артикул | Количество; ЯМ FBS: Ваш SKU | Доступное количество.
  «Количество» = текущая публикация с ЦС + добавка: кабинеты заменяют остаток, а не прибавляют.
- Заявка на пополнение: отдельный лист на каждое направление (площадка · канал · локация), коробов = ⌈шт / кратность⌉.
- Заголовки и листы — из параметра «Шаблоны выгрузок»: при смене формата кабинета код не меняется.
- Каждый файл хранится в export_batch; решения → «выгружено». После загрузки в кабинет пользователь ставит «загружено»,
  а следующий снапшот подтверждает публикацию или показывает расхождение (опубликовано ≠ ожидаемому).
"""

from __future__ import annotations

import io
import math
from typing import Any
from urllib.parse import quote

import pandas as pd
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import Planner, Viewer, frame, latest_snapshot_id, setting_values
from app.api.query import clean
from app.audit import audit
from app.calc import rules
from app.db import models as m
from app.db.session import get_engine
from app.pipeline.refresh import moscow_now
from app.quality import compute as compute_quality
from app.quality import direction_blocks

router = APIRouter(tags=["Выгрузки"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
KINDS: dict[str, tuple[str, str | None, str]] = {
    "wb_fbs": ("fbs", rules.WB, "WB_FBS"),
    "ozon_fbs": ("fbs", rules.OZON, "Ozon_FBS"),
    "ym_fbs": ("fbs", rules.YM, "ЯМ_FBS"),
    "replenishment": ("replenishment", None, "Заявка_пополнение"),
}
FIELDS = {
    "wb_fbs": {"barcode", "article", "qty"},
    "ozon_fbs": {"warehouse", "article", "qty"},
    "ym_fbs": {"article", "qty"},
    "replenishment": {"platform", "channel", "location", "article", "name", "qty", "pack_qty", "boxes", "comment"},
}


def publications(sid: int) -> dict[tuple[str, str], float]:
    """Опубликовано на FBS с ЦС ДМД по площадке и артикулу (из нормализованного стока снапшота)."""
    st = frame("stock", sid)
    pub = st[(st["indicator"] == rules.PUBLISHED_FBS) & (st["location"] == rules.LOC_CS_DMD)]
    g = pub.groupby(["platform", "article"], as_index=False)["qty"].sum()
    return {(str(p), str(a)): float(q) for p, a, q in zip(g["platform"], g["article"], g["qty"], strict=True)}


def _template(kind: str) -> dict[str, Any]:
    tpl = (setting_values().get("export_templates") or {}).get(kind)
    if not tpl or not tpl.get("columns"):
        raise HTTPException(422, f"Нет шаблона выгрузки «{kind}» в параметре «Шаблоны выгрузок»")
    try:
        cols = {str(f): str(t) for f, t in tpl["columns"]}
    except (TypeError, ValueError):
        raise HTTPException(422, f"Шаблон «{kind}»: колонки задаются списком пар [поле, заголовок]") from None
    unknown = set(cols) - FIELDS[kind]
    if unknown:
        raise HTTPException(422, f"В шаблоне «{kind}» неизвестные поля: {', '.join(sorted(unknown))}")
    return {**tpl, "columns": cols}


def _sheet_rows(df: pd.DataFrame, columns: dict[str, str]) -> list[list[Any]]:
    out: list[list[Any]] = [list(columns.values())]
    for r in df[list(columns)].itertuples(index=False, name=None):
        out.append([None if (isinstance(v, float) and math.isnan(v)) else v for v in r])
    return out


def _xlsx(sheets: list[tuple[str, list[list[Any]]]]) -> bytes:
    wb = Workbook(write_only=True)
    used: set[str] = set()
    for title, rows in sheets:
        name = title[:31] or "Лист"
        i = 2
        while name in used:
            name = f"{title[:28]}_{i}"
            i += 1
        used.add(name)
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _fbs_file(
    kind: str, platform: str, ds: list[m.Decision], sid: int
) -> tuple[bytes, list[dict[str, Any]], list[str]]:
    tpl = _template(kind)
    pub = publications(sid)
    raw = pd.DataFrame({"article": [d.article for d in ds], "add": [d.qty for d in ds]})
    adds: pd.DataFrame = raw.groupby("article", as_index=False).agg(add=("add", "sum"))
    adds["published"] = [pub.get((platform, a), 0.0) for a in adds["article"]]
    adds["qty"] = adds["published"] + adds["add"]
    sku = frame("sku", sid).set_index("article")
    adds["barcode"] = [clean(sku["barcode"].get(a)) for a in adds["article"]]
    adds["warehouse"] = str(setting_values().get("ozon_fbs_warehouse") or "")
    warnings: list[str] = []
    if "barcode" in tpl["columns"]:
        missing = adds.loc[adds["barcode"].isna(), "article"].tolist()
        if missing:
            raise HTTPException(
                422, f"Нет штрихкода в справочнике у артикулов: {', '.join(missing)} — WB принимает остатки по баркоду"
            )
    adds = adds.sort_values("article")
    adds["qty"] = adds["qty"].astype(int)
    lines = [
        {"platform": platform, "article": str(a), "published_before": float(pb), "add": float(ad), "expected": float(q)}
        for a, pb, ad, q in zip(adds["article"], adds["published"], adds["add"], adds["qty"], strict=True)
    ]
    return _xlsx([(tpl.get("sheet") or "Остатки", _sheet_rows(adds, tpl["columns"]))]), lines, warnings


def _replenishment_file(ds: list[m.Decision], sid: int) -> tuple[bytes, list[dict[str, Any]], list[str]]:
    tpl = _template("replenishment")
    sku = frame("sku", sid).set_index("article")
    rows = []
    for d in ds:
        pack = max(int(clean(sku["pack_qty"].get(d.article)) or 1), 1)
        rows.append({"platform": d.platform, "channel": d.channel, "location": d.location, "article": d.article,
                     "name": clean(sku["name"].get(d.article)), "qty": int(d.qty), "pack_qty": pack,
                     "boxes": math.ceil(d.qty / pack), "comment": d.comment})  # fmt: skip
    df = pd.DataFrame(rows).sort_values(["platform", "channel", "location", "article"])
    sheets = [
        (f"{p} {c} {loc}", _sheet_rows(g, tpl["columns"]))
        for (p, c, loc), g in df.groupby(["platform", "channel", "location"], sort=True)
    ]
    warnings = [
        f"{r['article']}: {r['qty']} шт не кратно коробу {r['pack_qty']}" for r in rows if r["qty"] % r["pack_qty"]
    ]
    return _xlsx(sheets), [{k: clean(v) for k, v in r.items()} for r in rows], warnings


@router.get("/exports/pending")
def pending(_: Viewer) -> list[dict[str, Any]]:
    """Сколько утверждённых решений ждёт файла — по видам выгрузки (кнопки на экране «Решения и выгрузки»)."""
    with Session(get_engine()) as s:
        rows = s.execute(
            select(m.Decision.kind, m.Decision.platform, func.count(), func.count(func.distinct(m.Decision.article)))
            .where(m.Decision.status == "approved")
            .group_by(m.Decision.kind, m.Decision.platform)
        ).all()
    out = []
    for kind, (dkind, platform, title) in KINDS.items():
        hit = [r for r in rows if r[0] == dkind and (platform is None or r[1] == platform)]
        decisions, skus = sum(r[2] for r in hit), sum(r[3] for r in hit)
        out.append({"kind": kind, "title": title.replace("_", " "), "decisions": decisions, "skus": skus})
    return out


@router.post("/exports/{kind}", status_code=201)
def create_export(kind: str, user: Planner) -> dict[str, Any]:
    if kind not in KINDS:
        raise HTTPException(404, f"Нет выгрузки «{kind}»; доступны: {', '.join(KINDS)}")
    dkind, platform, title = KINDS[kind]
    sid = latest_snapshot_id()
    if sid is None:
        raise HTTPException(409, "Нет снапшота")
    with Session(get_engine()) as s:
        q = select(m.Decision).where(m.Decision.status == "approved", m.Decision.kind == dkind)
        if platform:
            q = q.where(m.Decision.platform == platform)
        ds = list(s.scalars(q.order_by(m.Decision.id)))
        if not ds:
            raise HTTPException(422, "Нет утверждённых решений для этой выгрузки")
        blocked = set(compute_quality(sid).blocked)
        hits = sorted({b for d in ds for b in direction_blocks(d.kind, d.platform, d.channel) if b in blocked})
        if hits:
            msg = "Проверьте источники или снимите блокировку с комментарием на экране «Контроль»"
            raise HTTPException(409, f"Выгрузка заблокирована контролем качества: {', '.join(hits)}. {msg}")
        if dkind == "fbs":
            content, lines, warnings = _fbs_file(kind, str(platform), ds, sid)
        else:
            content, lines, warnings = _replenishment_file(ds, sid)
        now = moscow_now()
        name = f"{title}_{now:%Y-%m-%d_%H%M}.xlsx"
        batch = m.ExportBatch(kind=kind, snapshot_id=sid, file_name=name, rows=len(lines), created_by=user.login,
                              created_at=now, file=content, lines=lines)  # fmt: skip
        s.add(batch)
        s.flush()
        for d in ds:
            d.status, d.export_id = "exported", batch.id
        s.commit()
        out = {"id": batch.id, "kind": kind, "file_name": name, "rows": len(lines), "decisions": [d.id for d in ds],
               "snapshot_id": sid, "warnings": warnings}  # fmt: skip
    with get_engine().begin() as conn:
        audit(
            conn,
            user.login,
            "export",
            "export_batch",
            out["id"],
            after={k: out[k] for k in ("kind", "file_name", "rows", "decisions")},
        )
    return out


def reconcile(batch: m.ExportBatch) -> dict[str, Any]:
    """Сверка FBS-выгрузки со снапшотом, начатым после загрузки в кабинет (или после формирования файла)."""
    if not batch.kind.endswith("_fbs"):
        return {"state": "n/a", "lines": batch.lines}
    since = batch.done_at or batch.created_at
    with Session(get_engine()) as s:
        ok = m.Snapshot.status.in_(["ok", "partial"])
        q = select(m.Snapshot.id).where(ok, m.Snapshot.started_at >= since).order_by(m.Snapshot.id.desc()).limit(1)
        sid = s.scalar(q)
    if sid is None:
        return {
            "state": "pending",
            "snapshot_id": None,
            "lines": [{**ln, "actual": None, "match": None} for ln in batch.lines],
        }
    pub = publications(int(sid))
    lines = []
    for ln in batch.lines:
        actual = pub.get((ln["platform"], ln["article"]), 0.0)
        lines.append({**ln, "actual": actual, "match": abs(actual - ln["expected"]) < 0.5})
    bad = sum(1 for x in lines if not x["match"])
    return {"state": "mismatch" if bad else "ok", "snapshot_id": int(sid), "mismatches": bad, "lines": lines}


def _batch_out(b: m.ExportBatch, with_lines: bool = False) -> dict[str, Any]:
    rec = reconcile(b)
    out = {"id": b.id, "kind": b.kind, "file_name": b.file_name, "rows": b.rows, "snapshot_id": b.snapshot_id,
           "created_by": b.created_by, "created_at": clean(b.created_at), "done_at": clean(b.done_at),
           "done_by": b.done_by, "reconcile": {k: v for k, v in rec.items() if k != "lines"}}  # fmt: skip
    if with_lines:
        out["lines"] = rec["lines"]
    return out


@router.get("/exports")
def list_exports(_: Viewer, limit: int = 100) -> list[dict[str, Any]]:
    with Session(get_engine()) as s:
        rows = s.scalars(select(m.ExportBatch).where(m.ExportBatch.kind != "table").order_by(m.ExportBatch.id.desc())
                         .limit(min(limit, 500))).all()  # fmt: skip
        return [_batch_out(b) for b in rows]


@router.get("/exports/{batch_id}")
def get_export(batch_id: int, _: Viewer) -> dict[str, Any]:
    with Session(get_engine()) as s:
        b = s.get(m.ExportBatch, batch_id)
        if b is None:
            raise HTTPException(404, "Нет такой выгрузки")
        return _batch_out(b, with_lines=True)


@router.get("/exports/{batch_id}/file", response_class=StreamingResponse)
def download_export(batch_id: int, _: Viewer) -> StreamingResponse:
    with Session(get_engine()) as s:
        b = s.get(m.ExportBatch, batch_id)
        if b is None:
            raise HTTPException(404, "Нет такой выгрузки")
        data, name = b.file, b.file_name
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"}
    return StreamingResponse(iter([data]), headers=headers, media_type=XLSX)


@router.post("/exports/{batch_id}/done")
def mark_done(batch_id: int, user: Planner) -> dict[str, Any]:
    """«Загружено в кабинет»: решения выгрузки → done; сверка пойдёт по снапшотам после этого момента."""
    with Session(get_engine()) as s:
        b = s.get(m.ExportBatch, batch_id)
        if b is None:
            raise HTTPException(404, "Нет такой выгрузки")
        if b.done_at is not None:
            raise HTTPException(409, "Уже отмечено как загруженное")
        ds = list(
            s.scalars(select(m.Decision).where(m.Decision.export_id == batch_id, m.Decision.status == "exported"))
        )
        dec_ids = [d.id for d in ds]
        for d in ds:
            d.status = "done"
        b.done_at, b.done_by = moscow_now(), user.login
        s.commit()
        out = _batch_out(b)
    with get_engine().begin() as conn:
        audit(conn, user.login, "export_done", "export_batch", batch_id, after={"decisions": dec_ids})
    return out
