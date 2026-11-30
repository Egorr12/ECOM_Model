"""Шаг 1 — нормализация стока (эталон: запрос «2 Сток»)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from app.calc import rules
from app.calc.model import Refs
from app.calc.normalize import best_abc, select

STOCK_KEY = ["platform", "channel", "location", "warehouse", "article", "name", "abc", "status_1c",
             "indicator", "physical", "source"]  # fmt: skip


def _first(df: pd.DataFrame, key: list[str]) -> pd.DataFrame:
    """Справочник с уникальным ключом: при дублях берётся первая строка (как {0} в M-коде)."""
    return df.drop_duplicates(key, keep="first")


def supplies_to_stock(supply_raw: pd.DataFrame) -> pd.DataFrame:
    """Поступления WB и ЯМ из реестра поставок. Ozon — только из API остатков (иначе двойной счёт)."""
    s = supply_raw[
        supply_raw["platform"].isin([rules.WB, rules.YM])
        & (supply_raw["remaining"] > 0)
        & (supply_raw["stage"] != rules.STAGE_UNKNOWN)
    ]
    return pd.DataFrame(
        {
            "platform": s["platform"],
            "channel": np.where(s["platform"] == rules.YM, rules.FBY, rules.FBO),
            "location_src": s["location"],
            "warehouse_src": s["warehouse"],
            "article": s["article"],
            "indicator": np.where(s["stage"] == rules.STAGE_REQUEST, rules.REQUESTED, rules.IN_TRANSIT),
            "qty": s["remaining"].astype("float64"),
            "physical": True,
            "source": "Поставки " + s["platform"].astype("string"),
            "loaded_at": s["loaded_at"],
        }
    )


def _map_clients(df: pd.DataFrame, refs: Refs) -> pd.DataFrame:
    """«Не забронировано»: клиент 1С → площадка, канал, локация."""
    is_1c = (df["platform"] == rules.ONEC).to_numpy()
    if not is_1c.any():
        return df
    cl = refs.client.assign(_k=refs.client["client_1c"].astype("string").str.strip())
    cl = _first(cl, ["_k"])[["_k", "platform", "channel", "location"]].rename(
        columns={"platform": "_cpl", "channel": "_cch", "location": "_cloc"}
    )
    part = df[is_1c].assign(_k=df.loc[is_1c, "warehouse_src"].fillna("").astype("string").str.strip())
    part = part.merge(cl, on="_k", how="left")
    matched = part["_cpl"].notna()

    alias = refs.cluster_alias[refs.cluster_alias["platform"] == rules.OZON]
    alias = _first(alias.assign(_a=alias["cluster_src"].astype("string")), ["_a"])
    alias_map = pd.Series(alias["location"].to_numpy(), index=alias["_a"].to_numpy())
    src_loc = part["location_src"].fillna("").astype("string")
    aliased = src_loc.map(alias_map).astype("string").fillna(part["location_src"])

    new_loc = select(
        [~matched, part["_cloc"].notna(), part["_cpl"] == rules.OZON],
        [part["location_src"], part["_cloc"], aliased],
        default=rules.LOC_RF,
        index=part.index,
    )
    part["location_src"] = new_loc.astype("string")
    part["channel"] = np.where(matched, part["_cch"], rules.CH_CLIENT_UNMAPPED)
    part["warehouse_src"] = np.where(matched, rules.WAREHOUSE_UNBOOKED, part["warehouse_src"])
    part["platform"] = np.where(matched, part["_cpl"], rules.ONEC)
    part = part.drop(columns=["_k", "_cpl", "_cch", "_cloc"])
    part.index = df.index[is_1c]
    out = df.copy()
    for col in ["platform", "channel", "location_src", "warehouse_src"]:
        out[col] = out[col].astype("object")
        out.loc[is_1c, col] = part[col].astype("object")
        out[col] = out[col].astype("string")
    return out


def _map_warehouses(df: pd.DataFrame, refs: Refs) -> pd.DataFrame:
    """Склад источника → локация; «Учитывать = Нет» → показатель «Исключено»."""
    wh = _first(refs.warehouse, ["platform", "channel", "warehouse_src"])
    wh = wh.rename(columns={"warehouse_src": "_wh", "location": "_wloc", "counted": "_counted"})
    m = df.assign(_wh=df["warehouse_src"].fillna("").astype("string")).merge(
        wh[["platform", "channel", "_wh", "_wloc", "_counted"]], on=["platform", "channel", "_wh"], how="left"
    )
    found = m["_counted"].notna().to_numpy()
    loc = select(
        [pd.Series(found, index=m.index), m["channel"] == rules.FBS,
         (m["platform"] == rules.WB) & (m["channel"] == rules.FBO), m["location_src"].isna()],
        [m["_wloc"], rules.LOC_UNMAPPED, rules.LOC_RF, rules.LOC_UNMAPPED],
        default=m["location_src"],
        index=m.index,
    )  # fmt: skip
    excluded = found & (m["_counted"] == False).to_numpy(dtype=bool)  # noqa: E712
    m["location"] = loc.astype("string")
    m["indicator"] = np.where(excluded, rules.EXCLUDED, m["indicator"])
    m.index = df.index
    return m.drop(columns=["_wh", "_wloc", "_counted", "location_src"])


def normalize_stock(
    stock_raw: pd.DataFrame, supply_raw: pd.DataFrame, sku: pd.DataFrame, refs: Refs, clip_negative: bool = False
) -> pd.DataFrame:
    """Стандартные строки остатка + поступления → нормализованный сток (аналог д_Сток).

    clip_negative — отрицательные количества ограничиваются нулём (ТЗ, «Контроль качества»; Э1-7).
    """
    cols = ["platform", "channel", "location_src", "warehouse_src", "article", "indicator", "qty", "physical",
            "source", "loaded_at"]  # fmt: skip
    parts = [f[cols] for f in (stock_raw, supplies_to_stock(supply_raw)) if not f.empty]
    df = pd.concat(parts, ignore_index=True) if parts else stock_raw[cols].copy()
    for c in ["platform", "channel", "location_src", "warehouse_src", "article", "indicator", "source"]:
        df[c] = df[c].astype("string")
    df["physical"] = df["physical"].astype(bool)
    if clip_negative:
        df["qty"] = df["qty"].clip(lower=0)
    df = _map_warehouses(_map_clients(df, refs), refs).rename(columns={"warehouse_src": "warehouse"})

    attrs = sku[["article", "name", "status_1c", "abc_ozon", "abc_wb", "abc_ym"]].drop_duplicates("article")
    df = df.merge(attrs, on="article", how="left")
    p = df["platform"]
    df["abc"] = select(
        [p == rules.OZON, p == rules.WB, p == rules.YM, p == rules.FF],
        [df["abc_ozon"], df["abc_wb"], df["abc_ym"], best_abc(df["abc_ozon"], df["abc_wb"])],
        default=None,
        index=df.index,
    ).astype("string")
    out = (
        df.groupby(STOCK_KEY, dropna=False, sort=False)
        .agg(qty=("qty", "sum"), loaded_at=("loaded_at", "max"))
        .reset_index()
    )
    out["name"] = out["name"].fillna(rules.NOT_IN_REF)
    out["status_1c"] = out["status_1c"].fillna(rules.NOT_IN_REF)
    return out[[*STOCK_KEY[:9], "physical", "source", "qty", "loaded_at"]]
