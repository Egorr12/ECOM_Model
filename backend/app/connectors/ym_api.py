"""Яндекс Маркет Partner API (только чтение).

Методы и поля сверены с документацией yandex.ru/dev/market/partner-api (30.11.2026) и рабочим M-кодом:
- POST /v2/campaigns/{campaignId}/offers/stocks (limit ≤ 100, pageToken) → result.warehouses[].offers[].stocks[]
- GET  /v2/warehouses?campaignId=… (≤ 100 запросов в час) → result.warehouses[].id, name
- POST /v3/businesses/{businessId}/offers/stocks (partnerWarehouseId) → result.offers[].stocks[]
- POST /v2/campaigns/{campaignId}/supply-requests (requestTypes) → result.requests[]
- POST /v2/campaigns/{campaignId}/supply-requests/items (requestId, limit ≤ 500) → result.items[].counters
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from typing import Any

import pandas as pd

from app.connectors.http import ApiClient

BASE_URL = "https://api.partner.market.yandex.ru"
STOCKS_PAGE = 100
ITEMS_PAGE = 500

# группировка статусов заявок — как в M-коде («ист YM поставки»); остальные статусы — как есть
STATUS_GROUPS = {
    **dict.fromkeys(["CREATED", "VALIDATED", "PUBLISHED", "ACCEPTED_BY_WAREHOUSE_SYSTEM",
                     "REGISTERED_IN_ELECTRONIC_QUEUE", "CANCELLATION_REJECTED"], "Запланировано"),
    **dict.fromkeys(["ARRIVED_TO_SERVICE", "ARRIVED_TO_XDOC_SERVICE", "SHIPPED_TO_SERVICE"], "В пути"),
    **dict.fromkeys(["WAREHOUSE_HANDLING", "WAREHOUSE_SIGNED_ACT"], "На приемке"),
}  # fmt: skip
CLOSED_STATUSES = {"FINISHED", "CANCELLED", "INVALID"}


def client(api_key: str, **kw: Any) -> ApiClient:
    return ApiClient("ЯМ API", BASE_URL, {"Api-Key": api_key}, **kw)


def _pages(c: ApiClient, path: str, body: dict[str, Any], limit: int, key: str) -> Iterator[Any]:
    token: str | None = None
    while True:
        params: dict[str, Any] = {"limit": limit}
        if token:
            params["pageToken"] = token
        res = c.post(path, body, params).get("result") or {}
        yield from res.get(key) or []
        token = (res.get("paging") or {}).get("nextPageToken")
        if not token:
            break


def warehouse_names(c: ApiClient, campaign_id: str) -> dict[str, str]:
    res = c.get("/v2/warehouses", {"campaignId": campaign_id}).get("result") or {}
    return {str(w["id"]): str(w["name"]) for w in res.get("warehouses") or [] if "id" in w}


def fby_stocks(c: ApiClient, campaign_id: str) -> pd.DataFrame:
    """Остатки на складах Маркета, тип AVAILABLE: offerId, warehouse (имя склада), count."""
    names = warehouse_names(c, campaign_id)
    rows = []
    body = {"archived": False, "withTurnover": False}
    for w in _pages(c, f"/v2/campaigns/{campaign_id}/offers/stocks", body, STOCKS_PAGE, "warehouses"):
        wid = str(w.get("warehouseId"))
        for o in w.get("offers") or []:
            for s in o.get("stocks") or []:
                if s.get("type") == "AVAILABLE":
                    rows.append(
                        {"offerId": o.get("offerId"), "warehouse": names.get(wid, wid), "count": s.get("count")}
                    )
    return pd.DataFrame(rows, columns=["offerId", "warehouse", "count"])


def fbs_stocks(c: ApiClient, business_id: str, partner_warehouse_id: int) -> pd.DataFrame:
    """Остатки на складе продавца (ЦС ДМД), тип FIT: offerId, count."""
    body = {"partnerWarehouseId": partner_warehouse_id, "archived": False}
    rows = [
        {"offerId": o.get("offerId"), "count": s.get("count")}
        for o in _pages(c, f"/v3/businesses/{business_id}/offers/stocks", body, STOCKS_PAGE, "offers")
        for s in o.get("stocks") or []
        if s.get("type") == "FIT"
    ]
    return pd.DataFrame(rows, columns=["offerId", "count"])


def _date(v: Any) -> dt.date | None:
    """Дата из ISO 8601 со смещением — в том часовом поясе, в котором пришла (Date.From(DateTimeZone.From(…)))."""
    if not v:
        return None
    try:
        return dt.datetime.fromisoformat(str(v).replace("Z", "+00:00")).date()
    except ValueError:
        return None


SUPPLY_COLUMNS = [
    "marketplaceRequestId",
    "status_group",
    "warehouse",
    "requested_date",
    "offerId",
    "planCount",
    "factCount",
]


def supplies(c: ApiClient, campaign_id: str) -> pd.DataFrame:
    """Активные заявки SUPPLY (кроме FINISHED / CANCELLED / INVALID) и их товары."""
    rows = []
    path = f"/v2/campaigns/{campaign_id}/supply-requests"
    for r in _pages(c, path, {"requestTypes": ["SUPPLY"]}, STOCKS_PAGE, "requests"):
        status = r.get("status")
        if r.get("type") != "SUPPLY" or status in CLOSED_STATUSES:
            continue
        rid = r.get("id") or {}
        loc = r.get("targetLocation") or {}
        head = {
            "marketplaceRequestId": str(rid.get("marketplaceRequestId")),
            "status_group": STATUS_GROUPS.get(status, status),
            "warehouse": loc.get("name"),
            "requested_date": _date(loc.get("requestedDate")),
        }
        for it in _pages(c, f"{path}/items", {"requestId": rid.get("id")}, ITEMS_PAGE, "items"):
            cnt = it.get("counters") or {}
            rows.append({**head, "offerId": it.get("offerId"), "planCount": cnt.get("planCount") or 0,
                         "factCount": cnt.get("factCount") or 0})  # fmt: skip
    df = pd.DataFrame(rows, columns=SUPPLY_COLUMNS)
    df["requested_date"] = pd.to_datetime(df["requested_date"])
    return df


def ping(c: ApiClient, campaign_id: str) -> str:
    return f"складов Маркета у кампании: {len(warehouse_names(c, campaign_id))}"
