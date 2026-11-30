"""Входы и выходы расчётного ядра."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import pandas as pd


class CalcError(Exception):
    """Ошибка, при которой расчёт невозможен (снапшот = failed)."""


class PlanMonthMissingError(CalcError):
    pass


@dataclass(frozen=True)
class CalcSettings:
    """Параметры расчёта (лист «Параметры» / таблица `setting`). Значений по умолчанию нет — правило 10."""

    plan_month: dt.date  # «Месяц плана»
    min_demand_per_day: float  # «Мин. спрос в локации, шт/день»
    pack_round_threshold: float  # «Порог округления до короба»
    soh_in_cs_resource: bool  # «Учитывать СОХ в ресурсе ЦС»
    channel_shares_from_db: bool  # «Доли каналов из БД»
    min_orders_for_sku_share: float  # «Мин. заказов для доли SKU, шт» (≥ 30)
    fbs_default_risk_dos: float  # «Порог риска FBS по умолчанию, DOS» (если норматив не найден)
    fbs_cover_first: bool  # «Очередь FBS: сначала строки с подстраховкой» (Э1-5)
    clip_negative_stock: bool  # «Обрезать отрицательные остатки до нуля» (Э1-7)


@dataclass(frozen=True)
class Refs:
    """Справочники. Колонки:

    norm: platform, channel, abc, dos_target, dos_risk, dos_over
    channel_share: platform, channel, share
    location_share: platform, channel, location, share, served(bool)
    warehouse: platform, channel, warehouse_src, location, counted(bool)
    client: client_1c, platform, channel, location
    cluster_alias: platform, cluster_src, location
    supply_status: platform, status_src, stage
    channel_orders_db: platform, article, warehouse, qty   (заказы из БД для долей каналов)
    """

    norm: pd.DataFrame
    channel_share: pd.DataFrame
    location_share: pd.DataFrame
    warehouse: pd.DataFrame
    client: pd.DataFrame
    cluster_alias: pd.DataFrame
    supply_status: pd.DataFrame
    channel_orders_db: pd.DataFrame


@dataclass(frozen=True)
class CalcInput:
    """Сырые данные снапшота.

    stock_raw: platform, channel, location_src, warehouse_src, article, indicator, qty, physical(bool),
               source, loaded_at
    supply_raw: platform, supply_no, status_src, stage, location, warehouse, planned_date, article,
                qty, remaining, loaded_at
    sku: article, name, brand, series, product_category, type, barcode, cat_ozon, cat_wb, cat_ym,
         abc_ozon, abc_wb, abc_ym, status_1c, pack_qty, fact_ozon, fact_wb, fact_ym, in_production
    plan: platform_raw, article_raw, month ('ГГГГ-ММ'), qty  — как загружено, до нормализации
    """

    stock_raw: pd.DataFrame
    supply_raw: pd.DataFrame
    sku: pd.DataFrame
    plan: pd.DataFrame
    settings: CalcSettings
    refs: Refs


@dataclass
class CalcResult:
    stock: pd.DataFrame
    calc_row: pd.DataFrame
    cs_balance: pd.DataFrame
    fbs_row: pd.DataFrame
    warnings: list[str] = field(default_factory=list)
