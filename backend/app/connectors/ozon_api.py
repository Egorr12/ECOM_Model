"""Ozon Seller API (только чтение). Методы и поля — по рабочему M-коду книги («ист Ozon FBO / FBS»).

Сверить с docs.ozon.ru из среды разработки не удалось (сайт закрыт от автоматических запросов) —
см. docs/open_questions.md, Э3-1. Живой прогон — `cli check-connections` и тесты с маркером live на сервере.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pandas as pd

from app.connectors.http import ApiClient, ApiError

BASE_URL = "https://api-seller.ozon.ru"
PRODUCT_PAGE = 1000
STOCKS_BATCH = 100
FBS_BATCH = 1000
BATCH_PAUSE_S = 3.0  # пауза между пачками /v1/analytics/stocks


def client(client_id: str, api_key: str, **kw: Any) -> ApiClient:
    return ApiClient("Ozon API", BASE_URL, {"Client-Id": client_id, "Api-Key": api_key}, **kw)


def product_skus(c: ApiClient) -> list[str]:
    """POST /v3/product/list: все товары (пагинация last_id), уникальные sku."""
    skus: list[str] = []
    last_id = ""
    while True:
        res = c.post("/v3/product/list", {"filter": {}, "last_id": last_id, "limit": PRODUCT_PAGE}).get("result") or {}
        items = res.get("items") or []
        if not items:
            break
        skus += [str(i["sku"]) for i in items if i.get("sku") is not None]
        last_id = res.get("last_id") or ""
        if not last_id:
            break
    return list(dict.fromkeys(skus))


FBO_FIELDS = ["offer_id", "warehouse_name", "cluster_name", "available_stock_count", "requested_stock_count",
              "transit_stock_count"]  # fmt: skip


def fbo_stocks(c: ApiClient, skus: list[str], sleep: Callable[[float], None] | None = None) -> pd.DataFrame:
    """POST /v1/analytics/stocks пачками по 100 SKU с паузой 3 с между пачками."""
    pause = sleep or c.sleep
    rows: list[dict[str, Any]] = []
    for n, start in enumerate(range(0, len(skus), STOCKS_BATCH)):
        if n:
            pause(BATCH_PAUSE_S)
        body = {"skus": skus[start : start + STOCKS_BATCH], "unmarked_stocks_only": False}
        rows += c.post("/v1/analytics/stocks", body).get("items") or []
    return pd.DataFrame([{f: r.get(f) for f in FBO_FIELDS} for r in rows], columns=FBO_FIELDS)


FBS_FIELDS = ["offer_id", "warehouse_name", "free_stock"]


def fbs_stocks(c: ApiClient, skus: list[str]) -> pd.DataFrame:
    """POST /v2/product/info/stocks-by-warehouse/fbs: пачки по 1000 SKU, внутри — пагинация cursor."""
    rows: list[dict[str, Any]] = []
    for start in range(0, len(skus), FBS_BATCH):
        part, cursor = skus[start : start + FBS_BATCH], ""
        while True:
            res = c.post(
                "/v2/product/info/stocks-by-warehouse/fbs", {"cursor": cursor, "limit": FBS_BATCH, "sku": part}
            )
            rows += res.get("products") or []
            cursor = res.get("cursor") or ""
            if not (res.get("has_next") is True and cursor):
                break
    return pd.DataFrame([{f: r.get(f) for f in FBS_FIELDS} for r in rows], columns=FBS_FIELDS)


def ping(c: ApiClient) -> str:
    res = c.post("/v3/product/list", {"filter": {}, "last_id": "", "limit": 1}).get("result")
    if res is None:
        raise ApiError(c.name, "/v3/product/list", 200, "в ответе нет result")
    return f"товаров в кабинете: {res.get('total', '?')}"
