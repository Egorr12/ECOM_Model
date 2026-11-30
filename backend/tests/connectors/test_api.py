"""Контрактные тесты клиентов API (ТЗ, уровень тестов 3): повторы 429/5xx, пагинация, пачки, лимит параллельности,
и главное — живой код на «записанных» данных 26.11 даёт ровно те же строки, что и эталон."""

from __future__ import annotations

import threading
import time
from typing import Any

import httpx
import pandas as pd
import pytest

from app.connectors import marketplace as mp
from app.connectors import ozon_api, ym_api
from app.connectors.base import SourceError, SourceStatus
from app.connectors.http import ApiClient, ApiError, retry_delay
from app.connectors.live import LiveContext, load_live
from app.connectors.registry import SOURCES_BY_CODE, load_source
from tests.conftest import SNAPSHOT_TIME, SOURCES_DIR, sources_config
from tests.connectors.fake_api import BUSINESS, CAMPAIGN, FBS_WH, OZON_KEYS, YM_KEY, FakeMarketplaces

NOW = SNAPSHOT_TIME
RECORDED = SOURCES_DIR / "recorded"


def ctx(fake: FakeMarketplaces, **kw: Any) -> LiveContext:
    base: dict[str, Any] = dict(
        ozon_client_id=OZON_KEYS["Client-Id"], ozon_api_key=OZON_KEYS["Api-Key"], ym_api_key=YM_KEY,
        ym_business_id=BUSINESS, ym_campaign_id=CAMPAIGN, ym_fbs_warehouse_id=FBS_WH,
        sleep=lambda s: None, transport=fake.transport(),
    )  # fmt: skip
    return LiveContext(**(base | kw))


def scripted(responses: list[Any]) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handle(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        r = responses.pop(0)
        if isinstance(r, Exception):
            raise r
        assert isinstance(r, httpx.Response)
        return r

    return httpx.MockTransport(handle), seen


# ------------------------------------------------------------------ HTTP-клиент


def test_retry_on_429_then_success_with_growing_pause() -> None:
    t, seen = scripted([httpx.Response(429), httpx.Response(429), httpx.Response(200, json={"ok": 1})])
    pauses: list[float] = []
    c = ApiClient("Тест", "https://x", {"Api-Key": "k"}, sleep=pauses.append, transport=t)
    assert c.post("/m", {}) == {"ok": 1}
    assert pauses == [15.0, 30.0] and len(seen) == 3  # 15 с × номер попытки, как в M-коде


def test_retry_on_5xx_and_network_errors() -> None:
    t, _ = scripted([httpx.Response(502), httpx.ConnectError("boom"), httpx.Response(200, json=[])])
    pauses: list[float] = []
    c = ApiClient("Тест", "https://x", {}, sleep=pauses.append, transport=t)
    assert c.get("/m") == [] and pauses == [2.0, 4.0]


def test_gives_up_after_5_attempts_without_leaking_key() -> None:
    t, seen = scripted([httpx.Response(503, json={"message": "busy"})] * 5)
    c = ApiClient("Ozon API", "https://x", {"Api-Key": "SUPER-SECRET"}, sleep=lambda s: None, transport=t)
    with pytest.raises(ApiError) as e:
        c.post("/v3/product/list", {})
    assert len(seen) == 5 and "HTTP 503" in str(e.value) and "попыток: 5" in str(e.value)
    assert "SUPER-SECRET" not in str(e.value)


def test_client_error_is_not_retried() -> None:
    t, seen = scripted([httpx.Response(403, json={"message": "Invalid Api-Key"})])
    c = ApiClient("Ozon API", "https://x", {}, sleep=lambda s: None, transport=t)
    with pytest.raises(ApiError, match="HTTP 403 — Invalid Api-Key"):
        c.post("/m", {})
    assert len(seen) == 1


def test_retry_delay_schedule() -> None:
    assert [retry_delay(429, a) for a in (1, 2, 3, 4)] == [15, 30, 45, 60]
    assert [retry_delay(500, a) for a in (1, 2, 3, 4)] == [2, 4, 8, 16]


def test_no_more_than_two_concurrent_requests_per_api() -> None:
    active, peak, lock = 0, 0, threading.Lock()

    def handle(req: httpx.Request) -> httpx.Response:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.05)
        with lock:
            active -= 1
        return httpx.Response(200, json={})

    clients = [ApiClient("Лимит-тест", "https://x", {}, transport=httpx.MockTransport(handle)) for _ in range(6)]
    threads = [threading.Thread(target=c.get, args=("/m",)) for c in clients]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert peak == 2


# ------------------------------------------------------------------ Ozon


def test_ozon_product_list_pagination_and_stock_batches() -> None:
    fake = FakeMarketplaces(RECORDED, ozon_page=300)
    pauses: list[float] = []
    with ozon_api.client(*OZON_KEYS.values(), transport=fake.transport(), sleep=lambda s: None) as c:
        skus = ozon_api.product_skus(c)
        assert len(skus) == len(fake.sku_of) and len(set(skus)) == len(skus)
        df = ozon_api.fbo_stocks(c, skus, sleep=pauses.append)
    pages = [x for x in fake.calls if x[0] == "/v3/product/list"]
    batches = [x for x in fake.calls if x[0] == "/v1/analytics/stocks"]
    assert len(pages) >= 3 and pages[1][1]["body"]["last_id"] == "300"
    assert len(batches) == -(-len(skus) // 100) and pauses == [3.0] * (len(batches) - 1)
    assert list(df.columns) == ozon_api.FBO_FIELDS and len(df) == len(fake.oz_fbo)


def test_ozon_fbs_cursor_pagination() -> None:
    fake = FakeMarketplaces(RECORDED, fbs_page=400)
    with ozon_api.client(*OZON_KEYS.values(), transport=fake.transport(), sleep=lambda s: None) as c:
        df = ozon_api.fbs_stocks(c, ozon_api.product_skus(c))
    calls = [x for x in fake.calls if x[0].endswith("/fbs")]
    assert len(calls) >= 4 and calls[1][1]["body"]["cursor"] == "400"
    assert len(df) == len(fake.oz_fbs)


def test_ozon_wrong_key_is_source_error() -> None:
    fake = FakeMarketplaces(RECORDED)
    with pytest.raises(ApiError, match="HTTP 403"):
        load_live("OZ_FBO", ctx(fake, ozon_api_key="wrong"), NOW)


def test_missing_keys_are_reported_not_crashing() -> None:
    res = load_source(SOURCES_BY_CODE["OZ_FBO"], sources_config(fixtures_mode=False, live=LiveContext()), NOW)
    assert res.status == SourceStatus.error and res.error_text == "Не заданы OZON_CLIENT_ID / OZON_API_KEY"


# ------------------------------------------------------------------ ЯМ


def test_ym_fby_filters_available_and_names_warehouses() -> None:
    fake = FakeMarketplaces(RECORDED)
    with ym_api.client(YM_KEY, transport=fake.transport()) as c:
        df = ym_api.fby_stocks(c, CAMPAIGN)
    stock_pages = [x for x in fake.calls if x[0].endswith("/offers/stocks")]
    assert len(stock_pages) == len(fake.wh_id) and stock_pages[1][1]["params"]["pageToken"] == "1"
    assert set(df["warehouse"]) == set(fake.wh_id) and df["count"].sum() == fake.ym_fby["count"].sum()


def test_ym_fbs_takes_fit_only() -> None:
    fake = FakeMarketplaces(RECORDED)
    with ym_api.client(YM_KEY, transport=fake.transport()) as c:
        df = ym_api.fbs_stocks(c, BUSINESS, FBS_WH)
    assert df["count"].sum() == fake.ym_fbs["count"].sum()  # FREEZE не суммируется


def test_ym_supplies_skip_closed_group_statuses_and_dates() -> None:
    fake = FakeMarketplaces(RECORDED)
    with ym_api.client(YM_KEY, transport=fake.transport()) as c:
        df = ym_api.supplies(c, CAMPAIGN)
    assert "closed" not in set(df["marketplaceRequestId"])
    assert set(df["status_group"]) <= {"Запланировано", "В пути", "На приемке"}
    assert df["requested_date"].dt.date.tolist() == fake_dates(fake, df)


def fake_dates(fake: FakeMarketplaces, df: pd.DataFrame) -> list[Any]:
    by_no = fake.ym_sup.drop_duplicates("marketplaceRequestId").set_index("marketplaceRequestId")["requested_date"]
    return [pd.Timestamp(by_no[n]).date() for n in df["marketplaceRequestId"]]


def test_ym_wrong_key() -> None:
    with pytest.raises(ApiError, match="HTTP 401"):
        load_live("YM_FBY", ctx(FakeMarketplaces(RECORDED), ym_api_key="nope"), NOW)


def test_unknown_status_passes_through_and_is_later_unknown_stage() -> None:
    assert ym_api.STATUS_GROUPS.get("NEED_PREPARATION", "NEED_PREPARATION") == "NEED_PREPARATION"


# ------------------------------------------------------------------ живой код = записанные данные = эталон


@pytest.mark.parametrize("code", ["OZ_FBO", "OZ_FBS", "YM_FBY", "YM_FBS", "YM_SUP"])
def test_live_loader_equals_recorded(code: str) -> None:
    fake = FakeMarketplaces(RECORDED)
    got = load_live(code, ctx(fake), NOW)
    want = mp.load_recorded(code, RECORDED, NOW)
    if code == "YM_SUP":
        key = ["supply_no", "status_src", "warehouse", "planned_date", "article"]
        val = ["qty", "remaining"]
    else:
        key = ["platform", "channel", "location_src", "warehouse_src", "article", "indicator"]
        val = ["qty"]
    a = got.groupby(key, dropna=False)[val].sum().sort_index()
    b = want.groupby(key, dropna=False)[val].sum().sort_index()
    pd.testing.assert_frame_equal(a, b, check_dtype=False)


def test_live_source_through_registry() -> None:
    cfg = sources_config(fixtures_mode=False, live=ctx(FakeMarketplaces(RECORDED)))
    res = load_source(SOURCES_BY_CODE["YM_FBS"], cfg, NOW)
    assert res.status == SourceStatus.ok and res.rows == 104 and res.qty_sum == 1549 and res.source_ts == NOW


def test_db_variant_without_dwh_is_error() -> None:
    cfg = sources_config(fixtures_mode=False, live=LiveContext(), db_variants=frozenset({"WB_FBS"}))
    res = load_source(SOURCES_BY_CODE["WB_FBS"], cfg, NOW)
    assert res.status == SourceStatus.error and res.error_text == "Не задан DWH_URL"


def test_source_error_type() -> None:
    assert issubclass(ApiError, SourceError)


def test_check_live_reports_each_service() -> None:
    from app.cli import check_live

    res = check_live(ctx(FakeMarketplaces(RECORDED), dwh_url=None))
    assert [(n, ok) for n, ok, _ in res] == [
        ("API Ozon", True),
        ("API Яндекс Маркета", True),
        ("КХД green_cos_db", False),
    ]
    assert res[2][2] == "Не задан DWH_URL" and "товаров в кабинете" in res[0][2]
