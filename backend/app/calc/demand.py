"""Шаги 2–5 — план, доли каналов, доли локаций, спрос строки (эталон: «3 Расчёт», часть «план»)."""

from __future__ import annotations

import calendar

import numpy as np
import pandas as pd

from app.calc import rules
from app.calc.model import CalcSettings, PlanMonthMissingError, Refs
from app.calc.normalize import norm_article, norm_platform, select


def days_in_month(settings: CalcSettings) -> int:
    m = settings.plan_month
    return calendar.monthrange(m.year, m.month)[1]


def plan_by_platform(plan: pd.DataFrame, settings: CalcSettings) -> pd.DataFrame:
    """План площадки × артикул на расчётный месяц: platform, article, plan."""
    month = settings.plan_month.strftime("%Y-%m")
    p = plan[plan["month"].astype("string").str.strip().str.startswith(month).fillna(False)]
    if p.empty:
        raise PlanMonthMissingError(f"В активной версии плана нет месяца {month}")
    df = pd.DataFrame(
        {
            "platform": norm_platform(p["platform_raw"]),
            "article": norm_article(p["article_raw"]),
            "plan": p["qty"],
        }
    ).dropna(subset=["platform", "article"])
    return df.groupby(["platform", "article"], sort=False, as_index=False).agg(plan=("plan", "sum"))


def _db_shares(refs: Refs, settings: CalcSettings) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Доли каналов из заказов БД: по SKU (≥ порога шт) и по площадке. Колонки platform, [article,] channel, share."""
    o = refs.channel_orders_db
    ff_wh = refs.warehouse[
        (refs.warehouse["channel"] == rules.FBS)
        & refs.warehouse["location"].astype("string").str.startswith(rules.LOC_FF_PREFIX).fillna(False)
    ]
    is_ff = pair_isin(o, ["platform", "warehouse"], ff_wh, ["platform", "warehouse_src"])
    # FBS-отгрузки со склада ФФ → ФФ; FBO и FBS с ЦС → FBO (подстраховка закрывает спрос FBO)
    channel = np.where((o["warehouse"] != rules.FBO).fillna(True).to_numpy() & is_ff.to_numpy(), rules.CH_FF, rules.FBO)
    by_ch = (
        o.assign(channel=channel).groupby(["platform", "article", "channel"], as_index=False, sort=False)["qty"].sum()
    )
    total = by_ch.groupby(["platform", "article"])["qty"].transform("sum")
    sku = by_ch.assign(share=by_ch["qty"] / total)[total >= settings.min_orders_for_sku_share]
    mp = by_ch.groupby(["platform", "channel"], as_index=False, sort=False)["qty"].sum()
    mp["share"] = mp["qty"] / mp.groupby("platform")["qty"].transform("sum")
    return sku[["platform", "article", "channel", "share"]], mp[["platform", "channel", "share"]]


def channel_shares(plan_pp: pd.DataFrame, refs: Refs, settings: CalcSettings) -> pd.DataFrame:
    """План × доли каналов: platform, article, plan, channel, share.

    Приоритет: доли SKU из БД → доли площадки из БД → таблица «Доли каналов».
    """
    base = refs.channel_share[["platform", "channel", "share"]]
    use_db = settings.channel_shares_from_db and not refs.channel_orders_db.empty
    if not use_db:
        return plan_pp.merge(base, on="platform", how="inner", sort=False)
    sku, mp = _db_shares(refs, settings)
    parts = []
    with_sku = plan_pp.merge(sku, on=["platform", "article"], how="inner", sort=False)
    parts.append(with_sku)
    rest = plan_pp.merge(with_sku[["platform", "article"]].drop_duplicates(), how="left", indicator=True)
    rest = rest[rest["_merge"] == "left_only"].drop(columns="_merge")
    with_mp = rest.merge(mp, on="platform", how="inner", sort=False)
    parts.append(with_mp)
    rest2 = rest[~rest["platform"].isin(mp["platform"])]
    parts.append(rest2.merge(base, on="platform", how="inner", sort=False))
    return pd.concat(parts, ignore_index=True)


def location_shares(refs: Refs) -> pd.DataFrame:
    """Доли «Обслуживается = да», нормированные к 1 внутри площадка × канал."""
    served = refs.location_share["served"].astype(bool).to_numpy()
    ls = refs.location_share.loc[served, ["platform", "channel", "location", "share"]].copy()
    total = ls.groupby(["platform", "channel"])["share"].transform("sum")
    ls["loc_share"] = np.where(total > 0, ls["share"] / total, 0.0)
    return ls[["platform", "channel", "location", "loc_share"]]


def has_locations(df: pd.DataFrame, refs: Refs) -> pd.Series:
    """Есть ли у пары площадка × канал строки локаций (у остальных — одна локация «Всего»)."""
    return pair_isin(df, ["platform", "channel"], location_shares(refs), ["platform", "channel"])


def pair_isin(df: pd.DataFrame, cols: list[str], ref: pd.DataFrame, ref_cols: list[str]) -> pd.Series:
    """Векторная проверка: входит ли пара значений строки в набор пар справочника."""
    left = pd.MultiIndex.from_frame(df[cols].astype("string").fillna("∅"))
    right = pd.MultiIndex.from_frame(ref[ref_cols].astype("string").fillna("∅").set_axis(cols, axis=1))
    return pd.Series(left.isin(right), index=df.index, dtype=bool)


def demand_rows(plan_pp: pd.DataFrame, sku: pd.DataFrame, refs: Refs, settings: CalcSettings) -> pd.DataFrame:
    """Спрос строки: platform, channel, location, article, demand_month, fact_day (суммарно по ключу)."""
    pc = channel_shares(plan_pp, refs, settings)
    facts = sku[["article", "fact_ozon", "fact_wb", "fact_ym"]].drop_duplicates("article")
    pc = pc.merge(facts, on="article", how="left", sort=False)
    fact_mp = select(
        [pc["platform"] == rules.OZON, pc["platform"] == rules.WB],
        [pc["fact_ozon"], pc["fact_wb"]],
        default=pc["fact_ym"],
        index=pc.index,
    )
    pc["fact_mp"] = pd.to_numeric(fact_mp).astype("float64").fillna(0.0)
    # площадка строки для канала ФФ = «ФФ»: спрос ФФ = часть Ozon + часть WB
    pc["target"] = np.where(pc["channel"] == rules.CH_FF, rules.FF, pc["platform"])
    ls = location_shares(refs).rename(columns={"platform": "target"})
    d = pc.merge(ls, on=["target", "channel"], how="left", sort=False)
    d["location"] = d["location"].astype("string").fillna(rules.LOC_TOTAL)
    loc_share = pd.to_numeric(d["loc_share"]).astype("float64").fillna(1.0)
    out = pd.DataFrame(
        {
            "platform": d["target"].astype("string"),
            "channel": d["channel"].astype("string"),
            "location": d["location"].astype("string"),
            "article": d["article"].astype("string"),
            "demand_month": d["plan"] * d["share"] * loc_share,
            "fact_day": d["fact_mp"] * d["share"] * loc_share,
        }
    )
    return out.groupby(["platform", "channel", "location", "article"], as_index=False, sort=False).sum()
