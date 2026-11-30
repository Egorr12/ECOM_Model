"""Источники API (Ozon, ЯМ) и БД (wb.stock): общее преобразование в стандартные строки.

Сами клиенты API и КХД — этап 3. Здесь — функции, превращающие их «сырые» таблицы (поля как в
ответах API / запросах реестра) в строки остатка и поставок, и чтение записанных ответов для
режима CONNECTORS_MODE=fixtures.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd

from app.calc import rules
from app.calc.normalize import norm_article, norm_text, to_number
from app.connectors.base import SUPPLY_RAW_COLUMNS, SourceError, to_stock_rows


def ozon_fbo_rows(raw: pd.DataFrame, loaded_at: dt.datetime) -> pd.DataFrame:
    """/v1/analytics/stocks: offer_id, warehouse_name, cluster_name, available/requested/transit_stock_count."""
    return to_stock_rows(
        raw,
        platform=rules.OZON,
        channel=rules.FBO,
        source="Ozon API: остатки FBO",
        physical=True,
        article="offer_id",
        location="cluster_name",
        warehouse="warehouse_name",
        loaded_at=loaded_at,
        indicators=[
            (rules.AVAILABLE, "available_stock_count"),
            (rules.REQUESTED, "requested_stock_count"),
            (rules.IN_TRANSIT, "transit_stock_count"),
        ],
    )


def ozon_fbs_rows(raw: pd.DataFrame, loaded_at: dt.datetime) -> pd.DataFrame:
    """/v2/product/info/stocks-by-warehouse/fbs: offer_id, warehouse_name, free_stock."""
    return to_stock_rows(
        raw,
        platform=rules.OZON,
        channel=rules.FBS,
        source="Ozon API: остатки FBS",
        physical=False,
        article="offer_id",
        warehouse="warehouse_name",
        indicators=[(rules.PUBLISHED_FBS, "free_stock")],
        loaded_at=loaded_at,
    )


def ym_fby_rows(raw: pd.DataFrame, loaded_at: dt.datetime) -> pd.DataFrame:
    """offers/stocks (тип AVAILABLE) + имена складов: offerId, warehouse, count."""
    return to_stock_rows(
        raw,
        platform=rules.YM,
        channel=rules.FBY,
        source="ЯМ API: остатки FBY",
        physical=True,
        article="offerId",
        location="warehouse",
        warehouse="warehouse",
        indicators=[(rules.AVAILABLE, "count")],
        loaded_at=loaded_at,
    )


def ym_fbs_rows(raw: pd.DataFrame, loaded_at: dt.datetime) -> pd.DataFrame:
    """v3 offers/stocks склада ЦС (тип FIT): offerId, count."""
    return to_stock_rows(
        raw,
        platform=rules.YM,
        channel=rules.FBS,
        source="ЯМ API: остатки FBS",
        physical=False,
        article="offerId",
        indicators=[(rules.PUBLISHED_FBS, "count")],
        loaded_at=loaded_at,
        warehouse_fixed="Склад FBS",
    )


def wb_fbo_rows(raw: pd.DataFrame, loaded_at: dt.datetime) -> pd.DataFrame:
    """Запрос Б1: article_seller, warehouse_name, quantity."""
    return to_stock_rows(
        raw,
        platform=rules.WB,
        channel=rules.FBO,
        source="БД: wb.stock",
        physical=True,
        article="article_seller",
        warehouse="warehouse_name",
        indicators=[(rules.AVAILABLE, "quantity")],
        loaded_at=loaded_at,
    )


def ym_supply_rows(raw: pd.DataFrame, loaded_at: dt.datetime) -> pd.DataFrame:
    """supply-requests + items: marketplaceRequestId, status_group, warehouse, requested_date, offerId, plan/fact."""
    plan, fact = to_number(raw["planCount"]), to_number(raw["factCount"])
    df = pd.DataFrame(
        {
            "platform": rules.YM,
            "supply_no": norm_text(raw["marketplaceRequestId"]),
            "status_src": norm_text(raw["status_group"]),
            "location": pd.Series(pd.NA, index=raw.index, dtype="string"),
            "warehouse": norm_text(raw["warehouse"]),
            "planned_date": pd.to_datetime(raw["requested_date"], errors="coerce").dt.normalize(),
            "article": norm_article(raw["offerId"]),
            "qty": plan,
            "remaining": (plan - fact).clip(lower=0),
            "loaded_at": pd.Timestamp(loaded_at),
        }
    )
    return df[SUPPLY_RAW_COLUMNS].reset_index(drop=True)


# ---------- режим fixtures: записанные ответы ----------

RECORDED = {
    "OZ_FBO": ("ozon_fbo.parquet", ozon_fbo_rows),
    "OZ_FBS": ("ozon_fbs.parquet", ozon_fbs_rows),
    "YM_FBY": ("ym_fby.parquet", ym_fby_rows),
    "YM_FBS": ("ym_fbs.parquet", ym_fbs_rows),
    "WB_FBO": ("wb_fbo.parquet", wb_fbo_rows),
    "YM_SUP": ("ym_supplies.parquet", ym_supply_rows),
}


def load_recorded(code: str, folder: Path, loaded_at: dt.datetime) -> pd.DataFrame:
    if code not in RECORDED:
        raise SourceError(f"Для источника {code} нет записанного ответа (режим fixtures)")
    file_name, transform = RECORDED[code]
    path = folder / file_name
    if not path.is_file():
        raise SourceError(f"Нет записанного ответа {file_name} в {folder}")
    return transform(pd.read_parquet(path), loaded_at)
