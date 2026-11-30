"""Расчётное ядро: чистые функции на pandas без сети и БД.

calc(stock_raw, supply_raw, sku, plan, settings, refs) -> CalcResult(stock, calc_row, cs_balance, fbs_row)
Эталон — запросы «2 Сток», «3 Расчёт», «4 ЦС баланс», «4 FBS» из docs/ECOM_Monitor_PowerQuery.m.
"""

from __future__ import annotations

import pandas as pd

from app.calc.cs_alloc import allocate_cs, cs_balance, cs_resource
from app.calc.demand import demand_rows, plan_by_platform
from app.calc.dos import build_calc_rows
from app.calc.fbs import fbs_queue
from app.calc.model import CalcError, CalcInput, CalcResult, CalcSettings, PlanMonthMissingError, Refs
from app.calc.stock import normalize_stock

__all__ = ["CalcError", "CalcInput", "CalcResult", "CalcSettings", "PlanMonthMissingError", "Refs", "calc"]

CALC_ROW_COLUMNS = [
    "key", "platform", "channel", "location", "article", "name", "product_category", "abc", "status_1c",
    "cat_mp", "available", "in_transit", "requested", "to_ship", "stock_with_inbound", "demand_month",
    "demand_day", "demand_day_exact", "fact_day", "dos_target", "dos_risk", "dos_over", "target_stock",
    "dos_now", "dos_inbound",
    "status", "action", "need", "pack_qty", "need_rounded", "can_from_cs", "cs_limited",
]  # fmt: skip


def calc(
    stock_raw: pd.DataFrame,
    supply_raw: pd.DataFrame,
    sku: pd.DataFrame,
    plan: pd.DataFrame,
    settings: CalcSettings,
    refs: Refs,
) -> CalcResult:
    """Полный расчёт снапшота. Шаги идут строго в порядке ТЗ («Расчётное ядро», 1–10)."""
    warnings: list[str] = []
    stock = normalize_stock(stock_raw, supply_raw, sku, refs, settings.clip_negative_stock)  # 1
    plan_pp = plan_by_platform(plan, settings)  # 2
    demand = demand_rows(plan_pp, sku, refs, settings)  # 3–5
    rows = build_calc_rows(stock, demand, sku, refs, settings)  # 6–8
    missing = rows.loc[rows["norm_missing"], ["platform", "channel", "abc"]].drop_duplicates()
    for r in missing.itertuples(index=False):
        warnings.append(f"Нет норматива DOS для {r.platform} · {r.channel} · {r.abc}: цель и пороги = 0")
    rows = allocate_cs(rows, cs_resource(stock, settings))  # 9
    calc_row = rows.sort_values(["platform", "channel", "location", "article"], kind="stable")
    calc_row = calc_row[CALC_ROW_COLUMNS].reset_index(drop=True)
    balance = cs_balance(calc_row, stock, sku, settings)  # 10
    fbs = fbs_queue(calc_row, stock, plan_pp, sku, refs, settings, warnings)  # 10
    return CalcResult(stock=stock, calc_row=calc_row, cs_balance=balance, fbs_row=fbs, warnings=warnings)
