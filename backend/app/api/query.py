"""Фильтры, группировка, итоги, сортировка и страницы для табличных эндпоинтов.

Правила агрегации (ТЗ, «Агрегация в интерфейсе и API»):
- штуки — сумма;
- DOS на любом уровне = сумма запаса / сумма спроса (по точному спросу, Э1-2); среднее по строкам запрещено;
- взвешенная цель = сумма целевого запаса / сумма спроса;
- счётчики подписаны точно: «позиций» (строк) и «уникальных SKU» (count distinct).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from fastapi import HTTPException
from starlette.datastructures import QueryParams

MAX_GROUP_LEVELS = 3
MAX_LIMIT = 20_000
RESERVED = {"snapshot", "group_by", "sort", "offset", "limit", "q", "view"}


@dataclass(frozen=True)
class Ratio:
    """Итог = сумма num / сумма den (den=None — просто сумма num с округлением)."""

    num: str
    den: str | None
    digits: int = 1


@dataclass(frozen=True)
class TableSpec:
    name: str
    filters: tuple[str, ...]
    groups: tuple[str, ...]
    sums: tuple[str, ...]
    ratios: dict[str, Ratio] = field(default_factory=dict)
    search: tuple[str, ...] = ("article", "name")
    sku_col: str | None = "article"
    hidden: tuple[str, ...] = ()  # служебные колонки (точный спрос) — для расчёта итогов, не для вывода


@dataclass
class TableResult:
    total_rows: int
    offset: int
    limit: int
    rows: list[dict[str, Any]]
    totals: dict[str, Any]
    group_by: list[str]
    groups: list[dict[str, Any]]


def clean(v: Any) -> Any:
    if v is None or v is pd.NA or v is pd.NaT:
        return None
    if isinstance(v, float | np.floating):
        f = float(v)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, np.bool_):
        return bool(v)
    if isinstance(v, pd.Timestamp):
        return v.isoformat()
    return v


def records(df: pd.DataFrame) -> list[dict[str, Any]]:
    cols = list(df.columns)
    return [{c: clean(v) for c, v in zip(cols, row, strict=True)} for row in df.itertuples(index=False, name=None)]


def parse_filters(params: QueryParams, spec: TableSpec) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for key in params:
        if key in RESERVED:
            continue
        if key not in spec.filters:
            raise HTTPException(
                422, f"Фильтр «{key}» не поддерживается для {spec.name}; доступны: {', '.join(spec.filters)}"
            )
        out[key] = params.getlist(key)
    return out


def apply_filters(df: pd.DataFrame, filters: dict[str, list[str]], q: str | None, spec: TableSpec) -> pd.DataFrame:
    mask = pd.Series(True, index=df.index)
    for col, values in filters.items():
        s = df[col]
        if pd.api.types.is_bool_dtype(s.dtype):
            want = {v.lower() in ("1", "true", "да", "yes") for v in values}
            mask &= s.isin(want)
        else:
            mask &= s.astype("string").isin(values).fillna(False)
    if q:
        needle = q.strip().lower()
        hit = pd.Series(False, index=df.index)
        for col in spec.search:
            if col in df.columns:
                hit |= df[col].astype("string").str.lower().str.contains(needle, regex=False).fillna(False)
        mask &= hit
    return df[mask]


def aggregate(df: pd.DataFrame, spec: TableSpec) -> dict[str, Any]:
    out: dict[str, Any] = {"rows": len(df)}
    if spec.sku_col:
        out["skus"] = int(df[spec.sku_col].nunique())
    sums = {c: float(df[c].sum()) for c in spec.sums if c in df.columns}
    for c, v in sums.items():
        if c not in spec.hidden:
            out[c] = round(v, 6)  # убрать хвосты сложения float (7177.009999…)
    for name, r in spec.ratios.items():
        if r.den is None:
            out[name] = round(sums.get(r.num, 0.0), r.digits)
            continue
        den = sums.get(r.den, 0.0)
        out[name] = round(sums.get(r.num, 0.0) / den, r.digits) if den > 0 else None
    return {k: clean(v) for k, v in out.items()}


def grouped(df: pd.DataFrame, by: list[str], spec: TableSpec) -> list[dict[str, Any]]:
    if not by:
        return []
    out = []
    for keys, g in df.groupby(by, dropna=False, sort=True):
        keys_t = keys if isinstance(keys, tuple) else (keys,)
        out.append({**{c: clean(k) for c, k in zip(by, keys_t, strict=True)}, **aggregate(g, spec)})
    return out


def sort_frame(df: pd.DataFrame, sort: str | None) -> pd.DataFrame:
    if not sort:
        return df
    cols, asc = [], []
    for part in sort.split(","):
        part = part.strip()
        if not part:
            continue
        col = part.lstrip("-")
        if col not in df.columns:
            raise HTTPException(422, f"Нельзя сортировать по «{col}»")
        cols.append(col)
        asc.append(not part.startswith("-"))
    return df.sort_values(cols, ascending=asc, kind="stable", na_position="last") if cols else df


def run_table(
    df: pd.DataFrame,
    spec: TableSpec,
    params: QueryParams,
    *,
    group_by: str | None,
    sort: str | None,
    offset: int,
    limit: int,
    q: str | None,
) -> TableResult:
    by = [c.strip() for c in (group_by or "").split(",") if c.strip()]
    if len(by) > MAX_GROUP_LEVELS:
        raise HTTPException(422, f"Группировка — не более {MAX_GROUP_LEVELS} уровней")
    bad = [c for c in by if c not in spec.groups]
    if bad:
        raise HTTPException(422, f"Нельзя группировать по {', '.join(bad)}; доступны: {', '.join(spec.groups)}")
    if not 0 < limit <= MAX_LIMIT or offset < 0:
        raise HTTPException(422, f"limit — от 1 до {MAX_LIMIT}, offset ≥ 0")
    view = apply_filters(df, parse_filters(params, spec), q, spec)
    view = sort_frame(view, sort)
    page = view.iloc[offset : offset + limit].drop(columns=[c for c in spec.hidden if c in view.columns])
    return TableResult(
        total_rows=len(view),
        offset=offset,
        limit=limit,
        rows=records(page),
        totals=aggregate(view, spec),
        group_by=by,
        groups=grouped(view, by, spec),
    )
