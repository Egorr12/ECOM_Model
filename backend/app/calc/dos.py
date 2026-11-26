"""Шаги 6–8 — сборка строк расчёта, атрибуты, показатели DOS, статус и действие (эталон: «3 Расчёт»)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from app.calc import rules
from app.calc.demand import days_in_month, has_locations
from app.calc.model import CalcSettings, Refs
from app.calc.need import need_units, round_to_pack
from app.calc.normalize import best_abc, round_half_even, select

KEY = ["platform", "channel", "location", "article"]
_STOCK_COLS = {
    rules.AVAILABLE: "available",
    rules.IN_TRANSIT: "in_transit",
    rules.REQUESTED: "requested",
    rules.TO_SHIP: "to_ship",
}


def stock_by_key(stock: pd.DataFrame, refs: Refs) -> pd.DataFrame:
    """Остатки FBO / FBY / ФФ в разрезе расчёта: локация — если у пары есть локации, иначе «Всего»."""
    s = stock[
        stock["platform"].isin(rules.CALC_PLATFORMS)
        & stock["channel"].isin(rules.CALC_CHANNELS)
        & stock["indicator"].isin(rules.CALC_INDICATORS)
    ]
    has_loc = has_locations(s, refs)
    s = s.assign(location=s["location"].where(has_loc, rules.LOC_TOTAL))
    piv = s.pivot_table(index=KEY, columns="indicator", values="qty", aggfunc="sum", observed=True)
    piv = piv.reindex(columns=list(_STOCK_COLS)).rename(columns=_STOCK_COLS).fillna(0.0)
    piv.columns.name = None
    return piv.reset_index()


def assemble(stock: pd.DataFrame, demand: pd.DataFrame, refs: Refs) -> pd.DataFrame:
    """Полное внешнее объединение спроса и стока; строки, где всё равно 0, отбрасываются."""
    st = stock_by_key(stock, refs)
    for c in KEY:
        st[c] = st[c].astype("string")
    rows = demand.merge(st, on=KEY, how="outer", sort=False)
    num = ["available", "in_transit", "requested", "to_ship", "demand_month", "fact_day"]
    rows[num] = rows[num].fillna(0.0)
    keep = rows["available"] + rows["in_transit"] + rows["requested"] + rows["to_ship"] + rows["demand_month"] > 0
    return rows[keep].reset_index(drop=True)


def attach_attributes(rows: pd.DataFrame, sku: pd.DataFrame, refs: Refs) -> pd.DataFrame:
    """ABC и категория своей площадки; для ФФ — лучшая ABC из Ozon и WB; стоп-лист; нормативы."""
    attrs = sku[["article", "name", "product_category", "status_1c", "abc_ozon", "abc_wb", "abc_ym",
                 "cat_ozon", "cat_wb", "cat_ym", "pack_qty"]].drop_duplicates("article")  # fmt: skip
    r = rows.merge(attrs, on="article", how="left", sort=False)
    p, idx = r["platform"], r.index
    in_ref = r["name"].notna()
    is_mp = [p == rules.OZON, p == rules.WB, p == rules.YM]

    r["abc"] = select(
        [~in_ref, *is_mp], [rules.NO_ABC, r["abc_ozon"], r["abc_wb"], r["abc_ym"]],
        default=best_abc(r["abc_ozon"], r["abc_wb"]), index=idx,
    ).astype("string")  # fmt: skip

    co, cw = r["cat_ozon"].astype("string"), r["cat_wb"].astype("string")
    same = (co.isna() & cw.isna()) | (co == cw).fillna(False)
    ff_cat = select([same, co.isna() | cw.isna()], [co, None], default=co + " / " + cw, index=idx)
    r["cat_mp"] = select(
        [~in_ref, *is_mp],
        [rules.NOT_IN_REF, r["cat_ozon"], r["cat_wb"], r["cat_ym"]],
        default=ff_cat,
        index=idx,
    ).astype("string")

    stop_ff = co.isin(rules.STOP_CATEGORIES).fillna(False) & cw.isin(rules.STOP_CATEGORIES).fillna(False)
    stop_mp = r["cat_mp"].isin(rules.STOP_CATEGORIES).fillna(False)
    r["stop"] = in_ref & np.where(p == rules.FF, stop_ff, stop_mp)

    # наименование вне справочника остаётся пустым (как в эталоне; M-код писал бы «Нет в справочнике», Э1-4)
    r["status_1c"] = r["status_1c"].fillna(rules.NOT_IN_REF)
    r["pack_qty"] = r["pack_qty"].fillna(1.0)
    r = r.drop(columns=["abc_ozon", "abc_wb", "abc_ym", "cat_ozon", "cat_wb", "cat_ym"])

    norm = refs.norm.drop_duplicates(["platform", "channel", "abc"])[
        ["platform", "channel", "abc", "dos_target", "dos_risk", "dos_over"]
    ]
    r = r.merge(norm, on=["platform", "channel", "abc"], how="left", sort=False)
    # норматив не найден → 0 (fnЧисло(null) в M-коде); такие строки показываются в «Контроле»
    r["norm_missing"] = r["dos_target"].isna()
    for c in ["dos_target", "dos_risk", "dos_over"]:
        r[c] = pd.to_numeric(r[c]).astype("float64").fillna(0.0)
    return r


def compute_metrics(r: pd.DataFrame, settings: CalcSettings) -> pd.DataFrame:
    """Показатели, статус (первое совпадение) и действие."""
    days = days_in_month(settings)
    dd = r["demand_month"] / days
    stock_in = r["available"] + r["in_transit"] + r["requested"] + r["to_ship"]
    target_stock = dd * r["dos_target"]
    has_demand = dd > 0
    # Логика — на точных значениях, округление только для вывода (так считает рабочая книга, см. Э1-3)
    dos_now = r["available"] / dd.where(has_demand)
    dos_in = stock_in / dd.where(has_demand)
    low = has_demand & (dd < settings.min_demand_per_day)
    need = need_units(target_stock, stock_in, r["stop"] | low)
    need_r = round_to_pack(need, r["pack_qty"], settings.pack_round_threshold)

    idx = r.index
    status = select(
        [~has_demand, low, r["available"] <= 0, dos_now < r["dos_risk"], dos_in < r["dos_target"],
         dos_now > r["dos_over"]],
        [rules.ST_NO_DEMAND, rules.ST_LOW_DEMAND, rules.ST_OUT, rules.ST_RISK, rules.ST_BELOW, rules.ST_OVER],
        default=rules.ST_NORM, index=idx,
    )  # fmt: skip
    action = select(
        [r["stop"], need_r > 0, status.isin([rules.ST_OUT, rules.ST_RISK]), status == rules.ST_OVER],
        [rules.ACT_STOP, rules.ACT_REPLENISH, rules.ACT_WAIT, rules.ACT_SURPLUS],
        default=rules.ACT_NONE, index=idx,
    )  # fmt: skip
    return r.assign(
        stock_with_inbound=stock_in,
        demand_month=round_half_even(r["demand_month"], 2),
        demand_day=round_half_even(dd, 2),
        demand_day_exact=dd,
        fact_day=round_half_even(r["fact_day"], 2),
        target_stock=round_half_even(target_stock, 2),
        dos_now=round_half_even(dos_now, 1),
        dos_inbound=round_half_even(dos_in, 1),
        status=status.astype("string"),
        action=action.astype("string"),
        need=need,
        need_rounded=need_r,
    )


def build_calc_rows(
    stock: pd.DataFrame, demand: pd.DataFrame, sku: pd.DataFrame, refs: Refs, settings: CalcSettings
) -> pd.DataFrame:
    rows = compute_metrics(attach_attributes(assemble(stock, demand, refs), sku, refs), settings)
    rows["key"] = rows[KEY].astype("string").agg("|".join, axis=1)
    return rows
