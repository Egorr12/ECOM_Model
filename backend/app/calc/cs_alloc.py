"""Шаги 9–10 — распределение свободного ЦС и ЦС-баланс (эталон: «3 Расчёт» хвост, «4 ЦС баланс»)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from app.calc import rules
from app.calc.model import CalcSettings
from app.calc.normalize import round_half_even, select


def cs_resource(stock: pd.DataFrame, settings: CalcSettings) -> pd.Series:
    """Ресурс ЦС по артикулу = «Свободно» ДМД (+ СОХ, если включено)."""
    ch = stock["channel"]
    s = stock[
        (stock["platform"] == rules.CS)
        & (stock["indicator"] == rules.AVAILABLE)
        & ((ch == rules.CH_CS) | ((ch == rules.CH_SOH) & settings.soh_in_cs_resource))
    ]
    return s.groupby("article")["qty"].sum()


def allocate_cs(rows: pd.DataFrame, resource: pd.Series) -> pd.DataFrame:
    """Пропорциональное распределение без двойного счёта: коэф = min(1, ресурс / Σ потребности SKU).

    «Можно с ЦС» = пол до короба (потребность × коэф). Сюда позже добавятся приоритеты (ABC, канал).
    """
    need_total = rows.groupby("article")["need_rounded"].transform("sum")
    res = rows["article"].map(resource).astype("float64").fillna(0.0)
    coef = np.where(need_total > 0, np.minimum(1.0, res / need_total.where(need_total > 0, 1.0)), 1.0)
    k = rows["pack_qty"]
    can = np.where(rows["need_rounded"] > 0, np.floor(rows["need_rounded"] * coef / k) * k, 0.0)
    out = rows.assign(can_from_cs=pd.Series(can, index=rows.index).add(0.0))
    out["cs_limited"] = (out["need_rounded"] > 0) & (out["can_from_cs"] < out["need_rounded"])
    return out


def cs_balance(rows: pd.DataFrame, stock: pd.DataFrame, sku: pd.DataFrame, settings: CalcSettings) -> pd.DataFrame:
    """ЦС против потребности сети по SKU (аналог д_ЦС)."""

    def total(mask: pd.Series) -> pd.Series:
        return stock[mask].groupby("article")["qty"].sum()

    st, ind = stock, stock["indicator"]
    cs_free = total((st["platform"] == rules.CS) & (st["channel"] == rules.CH_CS) & (ind == rules.AVAILABLE))
    pub = (ind == rules.PUBLISHED_FBS) & (st["location"] == rules.LOC_CS_DMD)
    parts = {
        "cs_free": cs_free,
        "cs_reserved": total((st["platform"] == rules.CS) & (ind == rules.RESERVE)),
        "soh": total((st["channel"] == rules.CH_SOH) & (ind == rules.AVAILABLE)),
        "fbs_dmd_ozon": total(pub & (st["platform"] == rules.OZON)),
        "fbs_dmd_wb": total(pub & (st["platform"] == rules.WB)),
        "fbs_dmd_ym": total(pub & (st["platform"] == rules.YM)),
    }
    need = rows.pivot_table(index="article", columns="platform", values="need_rounded", aggfunc="sum")
    for plat, col in [
        (rules.OZON, "need_ozon"),
        (rules.WB, "need_wb"),
        (rules.YM, "need_ym"),
        (rules.FF, "need_ff"),
    ]:
        parts[col] = need[plat] if plat in need.columns else pd.Series(dtype="float64")
    net = rows.groupby("article").agg(
        network_available=("available", "sum"),
        network_inbound=("stock_with_inbound", "sum"),
        demand_day_total=("demand_day_exact", "sum"),
    )
    keys = (
        pd.Index(cs_free.index)
        .union(pd.Index(rows["article"].unique()))
        .union(pd.Index(stock.loc[pub, "article"].unique()))
    )
    b = pd.DataFrame(index=keys.rename("article"))
    for col, ser in parts.items():
        b[col] = ser
    b = b.join(net).fillna(0.0).reset_index()
    b["article"] = b["article"].astype("string")

    attrs = sku[["article", "name", "status_1c", "abc_ozon", "abc_wb", "abc_ym", "in_production"]]
    b = b.merge(attrs.drop_duplicates("article"), on="article", how="left")
    resource = b["cs_free"] + (b["soh"] if settings.soh_in_cs_resource else 0.0)
    need_total = b["need_ozon"] + b["need_wb"] + b["need_ym"] + b["need_ff"]
    deficit = np.maximum(0.0, need_total - resource)
    b = b.assign(
        status_1c=b["status_1c"].fillna(rules.NOT_IN_REF),
        abc_ozon=b["abc_ozon"].fillna(rules.NO_ABC),
        abc_wb=b["abc_wb"].fillna(rules.NO_ABC),
        abc_ym=b["abc_ym"].fillna(rules.NO_ABC),
        in_production=b["in_production"].fillna(0.0),
        cs_resource=resource,
        need_total=need_total,
        cs_deficit=deficit,
        cs_after=resource - np.minimum(resource, need_total),
        demand_day_total=round_half_even(b["demand_day_total"], 2),
        stock_total=b["network_inbound"] + resource,
    )
    b["cs_status"] = select(
        [(need_total > 0) & (resource <= 0), deficit > 0, need_total > 0],
        [rules.CS_NONE, rules.CS_SHORT, rules.CS_COVER],
        default=rules.CS_NO_NEED,
        index=b.index,
    ).astype("string")
    significant = (
        b["cs_free"] + b["need_total"] + b["fbs_dmd_ozon"] + b["fbs_dmd_wb"] + b["fbs_dmd_ym"]
        + b["network_available"] > 0
    )  # fmt: skip
    b = b[significant]
    return b.sort_values(["cs_status", "cs_deficit"], ascending=[True, False], kind="stable").reset_index(drop=True)
