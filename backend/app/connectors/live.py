"""Живые источники API и КХД (CONNECTORS_MODE=live): загрузка и приведение к строкам снапшота."""

from __future__ import annotations

import datetime as dt
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx
import pandas as pd

from app.calc import rules
from app.calc.normalize import norm_article, norm_text, to_number
from app.connectors import marketplace as mp
from app.connectors import ozon_api, ym_api
from app.connectors.base import SUPPLY_RAW_COLUMNS, SourceError, to_stock_rows
from app.connectors.dwh import Dwh
from app.connectors.files import group_statuses
from app.connectors.http import ApiClient


@dataclass(frozen=True)
class LiveContext:
    """Ключи и параметры живых источников (из .env и таблицы `setting`). Ключи в логи не пишутся."""

    ozon_client_id: str | None = None
    ozon_api_key: str | None = field(default=None, repr=False)
    ym_api_key: str | None = field(default=None, repr=False)
    ym_business_id: str | None = None
    ym_campaign_id: str | None = None
    ym_fbs_warehouse_id: int | None = None
    dwh_url: str | None = field(default=None, repr=False)
    dwh_timeout_s: int = 120
    fact_window_days: int = 30
    sleep: Callable[[float], None] = time.sleep
    transport: httpx.BaseTransport | None = None  # для тестов (httpx.MockTransport)

    def ozon(self) -> ApiClient:
        if not (self.ozon_client_id and self.ozon_api_key):
            raise SourceError("Не заданы OZON_CLIENT_ID / OZON_API_KEY")
        return ozon_api.client(self.ozon_client_id, self.ozon_api_key, sleep=self.sleep, transport=self.transport)

    def ym(self) -> ApiClient:
        if not self.ym_api_key:
            raise SourceError("Не задан YM_API_KEY")
        return ym_api.client(self.ym_api_key, sleep=self.sleep, transport=self.transport)

    def campaign(self) -> str:
        if not self.ym_campaign_id:
            raise SourceError("Не задан YM_CAMPAIGN_ID")
        return self.ym_campaign_id

    def dwh(self) -> Dwh:
        if not self.dwh_url:
            raise SourceError("Не задан DWH_URL")
        return Dwh(self.dwh_url, self.dwh_timeout_s)


def _oz_fbo(ctx: LiveContext, now: dt.datetime) -> pd.DataFrame:
    with ctx.ozon() as c:
        return mp.ozon_fbo_rows(ozon_api.fbo_stocks(c, ozon_api.product_skus(c)), now)


def _oz_fbs(ctx: LiveContext, now: dt.datetime) -> pd.DataFrame:
    with ctx.ozon() as c:
        return mp.ozon_fbs_rows(ozon_api.fbs_stocks(c, ozon_api.product_skus(c)), now)


def _ym_fby(ctx: LiveContext, now: dt.datetime) -> pd.DataFrame:
    with ctx.ym() as c:
        return mp.ym_fby_rows(ym_api.fby_stocks(c, ctx.campaign()), now)


def _ym_fbs(ctx: LiveContext, now: dt.datetime) -> pd.DataFrame:
    if not ctx.ym_business_id or ctx.ym_fbs_warehouse_id is None:
        raise SourceError("Не заданы YM_BUSINESS_ID / YM_FBS_WAREHOUSE_ID")
    with ctx.ym() as c:
        return mp.ym_fbs_rows(ym_api.fbs_stocks(c, ctx.ym_business_id, ctx.ym_fbs_warehouse_id), now)


def _ym_sup(ctx: LiveContext, now: dt.datetime) -> pd.DataFrame:
    with ctx.ym() as c:
        return mp.ym_supply_rows(ym_api.supplies(c, ctx.campaign()), now)


def _wb_fbo(ctx: LiveContext, now: dt.datetime) -> pd.DataFrame:
    return mp.wb_fbo_rows(ctx.dwh().query("Б1"), now)


def _wb_fbs_db(ctx: LiveContext, now: dt.datetime) -> pd.DataFrame:
    return to_stock_rows(
        ctx.dwh().query("Б2"), platform=rules.WB, channel=rules.FBS, source="БД: wb.stock_fbs", physical=False,
        article="article_seller", warehouse="warehouse_name", indicators=[(rules.PUBLISHED_FBS, "amount")],
        loaded_at=now,
    )  # fmt: skip


def _wb_sup_db(ctx: LiveContext, now: dt.datetime) -> pd.DataFrame:
    d = ctx.dwh().query("Б3")
    qty = to_number(d["quantity"])
    df = pd.DataFrame({
        "platform": rules.WB, "supply_no": norm_text(d["supply_id"]), "status_src": norm_text(d["status"]),
        "location": pd.Series(pd.NA, index=d.index, dtype="string"), "warehouse": norm_text(d["warehouse_name"]),
        "planned_date": pd.to_datetime(d["supply_date"], errors="coerce").dt.normalize(),
        "article": norm_article(d["article_seller"]), "qty": qty,
        "remaining": (qty - to_number(d["ready_for_sale_quantity"])).clip(lower=0), "loaded_at": pd.Timestamp(now),
    })  # fmt: skip
    return df[SUPPLY_RAW_COLUMNS].reset_index(drop=True)


def _sku_status_db(ctx: LiveContext, now: dt.datetime) -> pd.DataFrame:
    d = ctx.dwh().query("Б4")
    out = pd.DataFrame({"article": norm_article(d["article"]), "value": norm_text(d["value_text"])})
    return group_statuses(out[out["article"].notna()])


def _shares(ctx: LiveContext, now: dt.datetime) -> pd.DataFrame:
    d = ctx.dwh().query("Б5", days=int(ctx.fact_window_days))
    out = pd.DataFrame({"platform": d["mp"].astype("string"), "article": norm_article(d["article_seller"]),
                        "warehouse": d["wh"].astype("string"), "qty": to_number(d["pcs"])})  # fmt: skip
    return out[out["article"].notna()].reset_index(drop=True)


LIVE: dict[str, Callable[[LiveContext, dt.datetime], pd.DataFrame]] = {
    "OZ_FBO": _oz_fbo,
    "OZ_FBS": _oz_fbs,
    "YM_FBY": _ym_fby,
    "YM_FBS": _ym_fbs,
    "YM_SUP": _ym_sup,
    "WB_FBO": _wb_fbo,
    "SHARES": _shares,
    # файловые источники с вариантом «БД» (параметры «Источник WB FBS / поставок / статусов 1С»)
    "WB_FBS": _wb_fbs_db,
    "WB_SUP": _wb_sup_db,
    "SKU_STATUS": _sku_status_db,
}


def load_live(code: str, ctx: LiveContext, now: dt.datetime) -> pd.DataFrame:
    fn = LIVE.get(code)
    if fn is None:
        raise SourceError(f"Для источника {code} нет живого коннектора")
    return fn(ctx, now)
