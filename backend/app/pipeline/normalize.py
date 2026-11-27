"""Сборка входа расчёта из результатов источников (эталон: «1 Остатки», «1 Поставки», «1 Справочник SKU»)."""

from __future__ import annotations

import datetime as dt

import pandas as pd

from app.calc import rules
from app.calc.model import Refs
from app.calc.supplies import normalize_supplies
from app.connectors.base import STOCK_RAW_COLUMNS, SUPPLY_RAW_COLUMNS, SourceResult

SKU_COLUMNS = [
    "article",
    "name",
    "brand",
    "series",
    "product_category",
    "type",
    "barcode",
    "cat_ozon",
    "cat_wb",
    "cat_ym",
    "abc_ozon",
    "abc_wb",
    "abc_ym",
    "status_1c",
    "pack_qty",
    "fact_ozon",
    "fact_wb",
    "fact_ym",
    "in_production",
]
SUPPLY_COLUMNS = [*SUPPLY_RAW_COLUMNS[:3], "stage", *SUPPLY_RAW_COLUMNS[3:], "age_days"]


def _usable(results: list[SourceResult], kind: str) -> list[pd.DataFrame]:
    return [r.frame for r in results if r.kind == kind and r.usable and r.frame is not None and not r.frame.empty]


def build_stock_raw(results: list[SourceResult]) -> pd.DataFrame:
    """Источник с ошибкой не роняет снапшот: его строки отсутствуют (а не равны нулю)."""
    parts = _usable(results, "stock")
    if not parts:
        return pd.DataFrame(columns=STOCK_RAW_COLUMNS)
    df = pd.concat(parts, ignore_index=True)
    for c in ["platform", "channel", "location_src", "warehouse_src", "article", "indicator", "source"]:
        df[c] = df[c].astype("string")
    df["physical"] = df["physical"].astype(bool)
    return df[STOCK_RAW_COLUMNS]


def build_supply_raw(results: list[SourceResult], refs: Refs, today: dt.date) -> pd.DataFrame:
    parts = _usable(results, "supply")
    if not parts:
        return pd.DataFrame(columns=SUPPLY_COLUMNS)
    raw = pd.concat(parts, ignore_index=True)
    for c in ["platform", "supply_no", "status_src", "location", "warehouse", "article"]:
        raw[c] = raw[c].astype("string")
    out = normalize_supplies(raw, refs)
    planned = pd.to_datetime(out["planned_date"])
    out["age_days"] = (pd.Timestamp(today) - planned).dt.days.astype("Float64")
    return out[SUPPLY_COLUMNS]


def build_sku(results: list[SourceResult]) -> pd.DataFrame:
    """Справочник SKU на дату снапшота: справочник + статусы 1С + кратность + факт + в производстве."""
    by_kind: dict[str, pd.DataFrame] = {r.kind: r.frame for r in results if r.usable and r.frame is not None}
    ref = by_kind.get("sku_ref")
    if ref is None:
        return pd.DataFrame(columns=SKU_COLUMNS)
    out = ref.copy()
    joins = {
        "sku_status": ["status_1c"],
        "sku_logistics": ["pack_qty"],
        "sku_fact": ["fact_ozon", "fact_wb", "fact_ym"],
        "sku_production": ["in_production"],
    }
    for kind, cols in joins.items():
        part = by_kind.get(kind)
        if part is None:
            part = pd.DataFrame(columns=["article", *cols])
        out = out.merge(part[["article", *cols]], on="article", how="left")
    out["status_1c"] = out["status_1c"].astype("string").fillna("Нет статуса")
    pack = pd.to_numeric(out["pack_qty"]).astype("float64")
    out["pack_qty"] = pack.where(pack > 0, 1.0).fillna(1.0)
    for c in ["fact_ozon", "fact_wb", "fact_ym", "in_production"]:
        out[c] = pd.to_numeric(out[c]).astype("float64").fillna(0.0)
    for c in ["abc_ozon", "abc_wb", "abc_ym"]:
        out[c] = out[c].astype("string").fillna(rules.NO_ABC)
    return out[SKU_COLUMNS]
