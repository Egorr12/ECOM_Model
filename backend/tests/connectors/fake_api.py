"""Поддельные Ozon Seller API и ЯМ Partner API для контрактных тестов (httpx.MockTransport).

Формат ответов — по документации ЯМ (сверено 30.11.2026) и рабочему M-коду (Ozon). Данные — настоящие,
из записанных ответов среза 26.11 (tests/fixtures/sources_2026-11-26/recorded), поэтому живой код,
пройдя через пагинацию и пачки, обязан дать ровно эталонные строки.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pandas as pd

OZON_KEYS = {"Client-Id": "test-client", "Api-Key": "secret-ozon-key"}
YM_KEY = "secret-ym-key"
CAMPAIGN, BUSINESS, FBS_WH = "81155268", "101859467", 2135576
# обратное отображение групп статусов из записанных данных в статусы API
RAW_STATUS = {"Запланировано": "CREATED", "В пути": "SHIPPED_TO_SERVICE", "На приемке": "WAREHOUSE_HANDLING"}


def _nan_to_none(v: Any) -> Any:
    return None if isinstance(v, float) and pd.isna(v) else v


@dataclass
class FakeMarketplaces:
    recorded: Path
    ozon_page: int = 1000  # размер страницы /v3/product/list (уменьшается в тестах пагинации)
    fbs_page: int = 500
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.oz_fbo = pd.read_parquet(self.recorded / "ozon_fbo.parquet")
        self.oz_fbs = pd.read_parquet(self.recorded / "ozon_fbs.parquet")
        offers = pd.concat([self.oz_fbo["offer_id"], self.oz_fbs["offer_id"]]).dropna().drop_duplicates().tolist()
        self.sku_of = {o: 1_000_000 + i for i, o in enumerate(offers)}
        self.offer_of = {v: k for k, v in self.sku_of.items()}
        self.ym_fby = pd.read_parquet(self.recorded / "ym_fby.parquet")
        self.ym_fbs = pd.read_parquet(self.recorded / "ym_fbs.parquet")
        self.ym_sup = pd.read_parquet(self.recorded / "ym_supplies.parquet")
        names = sorted(self.ym_fby["warehouse"].dropna().unique())
        self.wh_id = {n: 100 + i for i, n in enumerate(names)}

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    # ------------------------------------------------------------------ маршрутизация

    def handle(self, req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content) if req.content else {}
        path = req.url.path
        self.calls.append((path, {"body": body, "params": dict(req.url.params)}))
        if req.url.host == "api-seller.ozon.ru":
            if (
                req.headers.get("Client-Id") != OZON_KEYS["Client-Id"]
                or req.headers.get("Api-Key") != OZON_KEYS["Api-Key"]
            ):
                return httpx.Response(403, json={"code": 7, "message": "Invalid Api-Key"})
            return self._ozon(path, body)
        if req.url.host == "api.partner.market.yandex.ru":
            if req.headers.get("Api-Key") != YM_KEY:
                return httpx.Response(401, json={"status": "ERROR", "errors": [{"code": "UNAUTHORIZED"}]})
            return self._ym(req.method, path, body, dict(req.url.params))
        return httpx.Response(404)

    # ------------------------------------------------------------------ Ozon

    def _ozon(self, path: str, body: dict[str, Any]) -> httpx.Response:
        if path == "/v3/product/list":
            offers = list(self.sku_of)
            start = int(body.get("last_id") or 0)
            page = offers[start : start + min(int(body["limit"]), self.ozon_page)]
            items = [{"product_id": i, "offer_id": o, "sku": self.sku_of[o]} for i, o in enumerate(page, start)]
            nxt = str(start + len(page)) if page else ""
            return httpx.Response(200, json={"result": {"items": items, "total": len(offers), "last_id": nxt}})
        if path == "/v1/analytics/stocks":
            skus = body["skus"]
            assert len(skus) <= 100, "в /v1/analytics/stocks не более 100 SKU"
            wanted = {self.offer_of[int(s)] for s in skus}
            sel = self.oz_fbo[self.oz_fbo["offer_id"].isin(wanted)]
            items = [{**{str(k): _nan_to_none(v) for k, v in r.items()}, "sku": self.sku_of[r["offer_id"]]}
                     for r in sel.to_dict("records")]  # fmt: skip
            return httpx.Response(200, json={"items": items})
        if path == "/v2/product/info/stocks-by-warehouse/fbs":
            wanted_fbs = {self.offer_of[int(s)] for s in body["sku"]}
            recs = self.oz_fbs[self.oz_fbs["offer_id"].isin(wanted_fbs)].to_dict("records")
            start = int(body.get("cursor") or 0)
            chunk = recs[start : start + min(int(body["limit"]), self.fbs_page)]
            more = start + len(chunk) < len(recs)
            products = [{str(k): _nan_to_none(v) for k, v in r.items()} for r in chunk]
            return httpx.Response(200, json={"products": products, "has_next": more,
                                              "cursor": str(start + len(chunk)) if more else ""})  # fmt: skip
        return httpx.Response(404, json={"message": "not found"})

    # ------------------------------------------------------------------ ЯМ

    @staticmethod
    def _page(items: list[Any], params: dict[str, str], key: str) -> httpx.Response:
        start = int(params.get("pageToken") or 0)
        limit = int(params.get("limit") or 50)
        chunk = items[start : start + limit]
        nxt = start + len(chunk)
        paging = {"nextPageToken": str(nxt)} if nxt < len(items) else {}
        return httpx.Response(200, json={"status": "OK", "result": {key: chunk, "paging": paging}})

    def _ym(self, method: str, path: str, body: dict[str, Any], params: dict[str, str]) -> httpx.Response:
        if method == "GET" and path == "/v2/warehouses":
            assert params.get("campaignId") == CAMPAIGN
            whs = [{"id": i, "name": n, "address": {}} for n, i in self.wh_id.items()]
            return httpx.Response(200, json={"status": "OK", "result": {"warehouses": whs}})
        if path == f"/v2/campaigns/{CAMPAIGN}/offers/stocks":
            assert int(params["limit"]) <= 100
            # по одному складу на «страницу»: у склада — его товары; плюс брак (DEFECT), который не учитывается
            whs = []
            for name, g in self.ym_fby.groupby("warehouse", sort=True):
                offers = [{"offerId": r["offerId"], "stocks": [{"type": "AVAILABLE", "count": int(r["count"])},
                                                               {"type": "DEFECT", "count": 1}]}
                          for r in g.to_dict("records")]  # fmt: skip
                whs.append({"warehouseId": self.wh_id[str(name)], "offers": offers})
            return self._page(whs, {**params, "limit": "1"}, "warehouses")
        if path == f"/v3/businesses/{BUSINESS}/offers/stocks":
            assert body.get("partnerWarehouseId") == FBS_WH and int(params["limit"]) <= 100
            offers = [{"offerId": r["offerId"], "stocks": [{"type": "FIT", "count": int(r["count"])},
                                                           {"type": "FREEZE", "count": 2}]}
                      for r in self.ym_fbs.to_dict("records")]  # fmt: skip
            return self._page(offers, params, "offers")
        if path == f"/v2/campaigns/{CAMPAIGN}/supply-requests":
            assert body.get("requestTypes") == ["SUPPLY"]
            reqs = []
            for i, (no, g) in enumerate(self.ym_sup.groupby("marketplaceRequestId", sort=True)):
                first = g.iloc[0]
                reqs.append({
                    "id": {"id": 1000 + i, "marketplaceRequestId": str(no)}, "type": "SUPPLY",
                    "status": RAW_STATUS[str(first["status_group"])],
                    "targetLocation": {"name": first["warehouse"], "type": "FULFILLMENT",
                                       "requestedDate": f"{pd.Timestamp(first['requested_date']):%Y-%m-%d}T00:00:00+03:00"},
                })  # fmt: skip
            reqs.append({"id": {"id": 9999, "marketplaceRequestId": "closed"}, "type": "SUPPLY", "status": "FINISHED",
                         "targetLocation": {"name": "Склад", "requestedDate": "2026-10-01T00:00:00+03:00"}})  # fmt: skip
            return self._page(reqs, params, "requests")
        if path == f"/v2/campaigns/{CAMPAIGN}/supply-requests/items":
            assert int(params["limit"]) <= 500
            rid = int(body["requestId"])
            assert rid != 9999, "товары закрытой заявки не запрашиваются"
            no = sorted(self.ym_sup["marketplaceRequestId"].unique())[rid - 1000]
            g = self.ym_sup[self.ym_sup["marketplaceRequestId"] == no]
            items = [{"offerId": r["offerId"], "name": "x", "counters": {"planCount": int(r["planCount"]),
                                                                       "factCount": int(r["factCount"])}}
                     for r in g.to_dict("records")]  # fmt: skip
            return self._page(items, {**params, "limit": "7"}, "items")
        return httpx.Response(404, json={"status": "ERROR"})
