"""Unit-тесты ядра на маленьких ручных примерах (ТЗ, «Тестирование и приёмка», уровень 1)."""

from __future__ import annotations

import datetime as dt
from typing import Any

import numpy as np
import pandas as pd
import pytest

from app.calc import CalcSettings, PlanMonthMissingError, Refs, calc
from app.calc import rules as R
from app.calc.cs_alloc import allocate_cs
from app.calc.demand import channel_shares, plan_by_platform
from app.calc.dos import compute_metrics
from app.calc.need import need_units, round_to_pack
from app.calc.normalize import best_abc, norm_article, norm_platform, to_number
from app.calc.snapshot_io import load_excel_snapshot
from app.calc.supplies import normalize_supplies
from tests.conftest import FIXTURES

S = pd.Series


def settings(**kw: Any) -> CalcSettings:
    base: dict[str, Any] = dict(
        plan_month=dt.date(2026, 12, 1), min_demand_per_day=0.2, pack_round_threshold=0.5,
        soh_in_cs_resource=False, channel_shares_from_db=False, min_orders_for_sku_share=30,
        fbs_default_risk_dos=14, fbs_cover_first=False, clip_negative_stock=False,
    )  # fmt: skip
    return CalcSettings(**(base | kw))


def df(rows: list[dict[str, Any]], cols: list[str]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=cols)


def refs(**kw: pd.DataFrame) -> Refs:
    empty = {
        "norm": df([], ["platform", "channel", "abc", "dos_target", "dos_risk", "dos_over"]),
        "channel_share": df([], ["platform", "channel", "share"]),
        "location_share": df([], ["platform", "channel", "location", "share", "served"]),
        "warehouse": df([], ["platform", "channel", "warehouse_src", "location", "counted"]),
        "client": df([], ["client_1c", "platform", "channel", "location"]),
        "cluster_alias": df([], ["platform", "cluster_src", "location"]),
        "supply_status": df([], ["platform", "status_src", "stage"]),
        "channel_orders_db": df([], ["platform", "article", "warehouse", "qty"]),
    }
    return Refs(**(empty | kw))


# ---------- нормализация ----------


def test_article_normalization() -> None:
    raw = S(["  m511115 ", "М511115", "M512302-DEF", "Общий итог", None, "мM1"], dtype="object")
    out = norm_article(raw).tolist()
    assert out[:3] == ["M511115", "M511115", "M512302-DEF"]  # кириллица → латиница, -DEF не склеивается
    assert pd.isna(out[3]) and pd.isna(out[4])  # итоги и пустые отсекаются
    assert out[5] == "MM1"


def test_platform_normalization() -> None:
    out = norm_platform(S(["Ozon", "OZON", "Wb", "ВБ", "YM", "ЯМ", "Яндекс Маркет", "Lamoda"])).tolist()
    assert out[:7] == ["Ozon", "Ozon", "WB", "WB", "ЯМ", "ЯМ", "ЯМ"]
    assert pd.isna(out[7])


def test_to_number_ru_and_en() -> None:
    assert to_number(S(["1 234,5", "0,85", "12.5", "1,234.5", "", None, "abc"], dtype="object")).tolist() == [
        1234.5, 0.85, 12.5, 1234.5, 0.0, 0.0, 0.0,
    ]  # fmt: skip


def test_best_abc() -> None:
    a, b = S(["A", None, "C", None, "B"]), S(["B", "C", None, None, "Без ABC"])
    assert best_abc(a, b).tolist() == ["A", "C", "C", R.NO_ABC, "B"]


# ---------- потребность и короб ----------


@pytest.mark.parametrize(
    ("need", "pack", "expected"),
    [(5, 10, 10), (4, 10, 0), (4.99, 10, 0), (15, 10, 20), (14, 10, 10), (0, 10, 0), (7, 1, 7)],
)
def test_round_to_pack_boundary(need: float, pack: float, expected: float) -> None:
    # p = 0,5: с половины короба — вверх до целого короба
    assert round_to_pack(S([float(need)]), S([float(pack)]), 0.5).iloc[0] == expected


def test_need_ceil_with_epsilon_and_blocking() -> None:
    target, stock = S([10.0, 10.0000001, 3.0, 50.0]), S([0.0, 0.0, 5.0, 0.0])
    blocked = S([False, False, False, True])
    assert need_units(target, stock, blocked).tolist() == [10.0, 10.0, 0.0, 0.0]


# ---------- статусы и DOS ----------


def _metric_rows(**cols: list[Any]) -> pd.DataFrame:
    n = len(cols["available"])
    base: dict[str, Any] = dict(
        in_transit=[0.0] * n, requested=[0.0] * n, to_ship=[0.0] * n, fact_day=[0.0] * n,
        dos_target=[35.0] * n, dos_risk=[14.0] * n, dos_over=[90.0] * n, stop=[False] * n, pack_qty=[1.0] * n,
    )  # fmt: skip
    return pd.DataFrame(base | cols)


def test_statuses_at_boundaries() -> None:
    # 31 день: спрос/мес 31 → спрос/день 1
    r = _metric_rows(
        demand_month=[0, 31 * 0.1, 31, 31, 31, 31, 31, 31],
        available=[5, 5, 0, 13.9, 14, 34.99, 35, 90.01],
    )
    out = compute_metrics(r, settings())
    assert out["status"].tolist() == [
        R.ST_NO_DEMAND, R.ST_LOW_DEMAND, R.ST_OUT, R.ST_RISK, R.ST_BELOW, R.ST_BELOW, R.ST_NORM, R.ST_OVER,
    ]  # fmt: skip
    # 34,99 показывается как 35,0, но статус — по точному DOS («Ниже цели»)
    assert out["dos_now"].iloc[5] == 35.0


def test_zero_demand_gives_empty_dos_not_zero_or_inf() -> None:
    out = compute_metrics(_metric_rows(demand_month=[0.0], available=[100.0]), settings())
    assert pd.isna(out["dos_now"].iloc[0]) and pd.isna(out["dos_inbound"].iloc[0])
    assert out["need"].iloc[0] == 0


def test_stop_list_and_low_demand_have_no_need() -> None:
    r = _metric_rows(demand_month=[310.0, 3.1], available=[0.0, 0.0], stop=[True, False])
    out = compute_metrics(r, settings())
    assert out["need"].tolist() == [0.0, 0.0]
    assert out["status"].tolist() == [R.ST_OUT, R.ST_LOW_DEMAND]
    assert out["action"].tolist() == [R.ACT_STOP, R.ACT_NONE]


# ---------- распределение ЦС ----------


def test_cs_allocation_never_exceeds_resource() -> None:
    rows = pd.DataFrame(
        {
            "article": ["M1", "M1", "M1", "M2"],
            "need_rounded": [100.0, 60.0, 40.0, 30.0],
            "pack_qty": [10.0] * 4,
        }
    )
    out = allocate_cs(rows, S({"M1": 95.0, "M2": 500.0}))
    m1 = out[out["article"] == "M1"]
    assert m1["can_from_cs"].sum() <= 95
    assert (m1["can_from_cs"] % 10 == 0).all()  # пол до короба
    assert m1["cs_limited"].all()
    m2 = out[out["article"] == "M2"].iloc[0]
    assert m2["can_from_cs"] == 30 and not m2["cs_limited"]


def test_cs_allocation_without_resource() -> None:
    rows = pd.DataFrame({"article": ["M9"], "need_rounded": [20.0], "pack_qty": [5.0]})
    out = allocate_cs(rows, S(dtype="float64"))
    assert out["can_from_cs"].iloc[0] == 0 and bool(out["cs_limited"].iloc[0])


# ---------- план и доли ----------


def _plan(rows: list[tuple[str, str, str, float]]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["platform_raw", "article_raw", "month", "qty"])


def test_plan_month_missing_is_an_error() -> None:
    with pytest.raises(PlanMonthMissingError, match="2026-12"):
        plan_by_platform(_plan([("Ozon", "M1", "2027-01", 10)]), settings())


def test_plan_normalizes_platforms_and_sums() -> None:
    p = plan_by_platform(
        _plan([("Ozon", "M1", "2026-12", 10), ("OZON", "м1", "2026-12", 5), ("Wb", "M1", "2026-12", 7),
               ("Lamoda", "M1", "2026-12", 99)]),
        settings(),
    )  # fmt: skip
    assert dict(zip(p["platform"], p["plan"], strict=True)) == {"Ozon": 15.0, "WB": 7.0}


def test_channel_shares_priority_sku_then_platform_then_table() -> None:
    base = df([{"platform": "Ozon", "channel": "FBO", "share": 0.85}, {"platform": "Ozon", "channel": "ФФ", "share": 0.15},
               {"platform": "WB", "channel": "FBO", "share": 1.0}], ["platform", "channel", "share"])  # fmt: skip
    wh = df([{"platform": "Ozon", "channel": "FBS", "warehouse_src": "ФФ Склад", "location": "ФФ Казань", "counted": True}],
            ["platform", "channel", "warehouse_src", "location", "counted"])  # fmt: skip
    orders = df(
        [{"platform": "Ozon", "article": "M1", "warehouse": "FBO", "qty": 30},
         {"platform": "Ozon", "article": "M1", "warehouse": "ФФ Склад", "qty": 10},
         {"platform": "Ozon", "article": "M2", "warehouse": "FBO", "qty": 5},  # < 30 шт → доли площадки
         {"platform": "Ozon", "article": "M2", "warehouse": "Домодедово FBS", "qty": 5}],  # FBS с ЦС → FBO
        ["platform", "article", "warehouse", "qty"],
    )  # fmt: skip
    plan = pd.DataFrame({"platform": ["Ozon", "Ozon", "WB"], "article": ["M1", "M2", "M3"], "plan": [100.0] * 3})
    out = channel_shares(plan, refs(channel_share=base, warehouse=wh, channel_orders_db=orders),
                         settings(channel_shares_from_db=True))  # fmt: skip
    got = {
        (a, c): round(v, 4) for a, c, v in zip(out["article"], out["channel"], out["share"].astype(float), strict=True)
    }
    assert got[("M1", "FBO")] == 0.75 and got[("M1", "ФФ")] == 0.25  # по SKU
    assert got[("M2", "FBO")] == round(40 / 50, 4) and got[("M2", "ФФ")] == round(10 / 50, 4)  # по площадке
    assert got[("M3", "FBO")] == 1.0  # из таблицы (по WB нет заказов)


# ---------- сток ----------


def _raw_stock(rows: list[dict[str, Any]]) -> pd.DataFrame:
    cols = ["platform", "channel", "location_src", "warehouse_src", "article", "indicator", "qty", "physical",
            "source", "loaded_at"]  # fmt: skip
    t = dt.datetime(2026, 11, 26, 16, 17)
    return pd.DataFrame([{"physical": True, "source": "тест", "loaded_at": t} | r for r in rows], columns=cols)


def _empty_supply() -> pd.DataFrame:
    return pd.DataFrame(columns=["platform", "supply_no", "status_src", "stage", "location", "warehouse",
                                 "planned_date", "article", "qty", "remaining", "loaded_at"])  # fmt: skip


def _sku(articles: list[str]) -> pd.DataFrame:
    return pd.DataFrame({
        "article": articles, "name": [f"Товар {a}" for a in articles], "brand": None, "series": None,
        "product_category": None, "type": None, "barcode": "460", "cat_ozon": "Базовый", "cat_wb": "Базовый",
        "cat_ym": "Базовый", "abc_ozon": "A", "abc_wb": "B", "abc_ym": "C", "status_1c": "Основной ассортимент",
        "pack_qty": 1.0, "fact_ozon": 0.0, "fact_wb": 0.0, "fact_ym": 0.0, "in_production": 0.0,
    })  # fmt: skip


def test_unbooked_clients_and_warehouse_exclusion() -> None:
    from app.calc.stock import normalize_stock

    raw = _raw_stock([
        {"platform": "1С", "channel": "Не забронировано", "location_src": "Дальний", "warehouse_src": "Озон ООО ",
         "article": "M1", "indicator": "К отгрузке", "qty": 5},
        {"platform": "1С", "channel": "Не забронировано", "location_src": None, "warehouse_src": "Чужой клиент",
         "article": "M1", "indicator": "К отгрузке", "qty": 3},
        {"platform": "ЯМ", "channel": "FBY", "location_src": "Возвратный", "warehouse_src": "Возвратный",
         "article": "M1", "indicator": "Доступно", "qty": 7},
        {"platform": "Ozon", "channel": "FBS", "location_src": None, "warehouse_src": "Неизвестный склад",
         "article": "M1", "indicator": "Опубликовано FBS", "qty": 2, "physical": False},
    ])  # fmt: skip
    r = refs(
        client=df([{"client_1c": "Озон ООО", "platform": "Ozon", "channel": "FBO", "location": None}],
                  ["client_1c", "platform", "channel", "location"]),
        cluster_alias=df([{"platform": "Ozon", "cluster_src": "Дальний", "location": "Дальний Восток"}],
                         ["platform", "cluster_src", "location"]),
        warehouse=df([{"platform": "ЯМ", "channel": "FBY", "warehouse_src": "Возвратный", "location": "Москва",
                       "counted": False}], ["platform", "channel", "warehouse_src", "location", "counted"]),
    )  # fmt: skip
    out = normalize_stock(raw, _empty_supply(), _sku(["M1"]), r).set_index("source").sort_values("qty")
    by_qty = {int(q): row for q, row in zip(out["qty"], out.to_dict("records"), strict=True)}
    assert (by_qty[5]["platform"], by_qty[5]["channel"], by_qty[5]["location"]) == (
        "Ozon",
        "FBO",
        "Дальний Восток",
    )
    assert by_qty[5]["warehouse"] == R.WAREHOUSE_UNBOOKED and by_qty[5]["abc"] == "A"
    assert (by_qty[3]["platform"], by_qty[3]["channel"]) == ("1С", R.CH_CLIENT_UNMAPPED)
    assert (by_qty[7]["location"], by_qty[7]["indicator"]) == ("Москва", R.EXCLUDED)
    assert by_qty[2]["location"] == R.LOC_UNMAPPED and not by_qty[2]["physical"]


def test_fbs_published_is_never_added_to_physical_stock() -> None:
    raw = _raw_stock([
        {"platform": "Ozon", "channel": "FBO", "location_src": "Казань", "warehouse_src": "КАЗ", "article": "M1",
         "indicator": "Доступно", "qty": 10},
        {"platform": "Ozon", "channel": "FBS", "location_src": None, "warehouse_src": "Домодедово FBS",
         "article": "M1", "indicator": "Опубликовано FBS", "qty": 50, "physical": False},
        {"platform": "ЦС", "channel": "ЦС", "location_src": "ДМД", "warehouse_src": "Домодедово", "article": "M1",
         "indicator": "Доступно", "qty": 100},
    ])  # fmt: skip
    r = refs(
        channel_share=df([{"platform": "Ozon", "channel": "FBO", "share": 1.0}], ["platform", "channel", "share"]),
        norm=df([{"platform": "Ozon", "channel": "FBO", "abc": "A", "dos_target": 35, "dos_risk": 14, "dos_over": 90}],
                ["platform", "channel", "abc", "dos_target", "dos_risk", "dos_over"]),
        warehouse=df([{"platform": "Ozon", "channel": "FBS", "warehouse_src": "Домодедово FBS", "location": "ЦС ДМД",
                       "counted": True}], ["platform", "channel", "warehouse_src", "location", "counted"]),
    )  # fmt: skip
    res = calc(raw, _empty_supply(), _sku(["M1"]), _plan([("Ozon", "M1", "2026-12", 31)]), settings(), r)
    row = res.calc_row.iloc[0]
    assert (row["platform"], row["location"], row["available"]) == ("Ozon", "Всего", 10.0)
    assert row["need_rounded"] == 25 and row["can_from_cs"] == 25
    fbs = res.fbs_row.iloc[0]
    assert fbs["fbs_dmd"] == 50 and fbs["signal"] == R.SIG_PUBLISHED and fbs["cs_free"] == 100
    cs = res.cs_balance.iloc[0]
    assert cs["fbs_dmd_ozon"] == 50 and cs["cs_free"] == 100 and cs["need_total"] == 25


def test_fbs_default_risk_threshold_is_a_setting_and_warned() -> None:
    raw = _raw_stock([
        {"platform": "ЯМ", "channel": "FBY", "location_src": "Москва", "warehouse_src": "Склад", "article": "M1",
         "indicator": "Доступно", "qty": 10},
    ])  # fmt: skip
    r = refs(channel_share=df([{"platform": "ЯМ", "channel": "FBY", "share": 1.0}], ["platform", "channel", "share"]))
    plan = _plan([("YM", "M1", "2026-12", 31)])  # 1 шт/день, DOS = 10
    hi = calc(raw, _empty_supply(), _sku(["M1"]), plan, settings(fbs_default_risk_dos=14), r)
    lo = calc(raw, _empty_supply(), _sku(["M1"]), plan, settings(fbs_default_risk_dos=5), r)
    assert bool(hi.fbs_row["needs_cover"].iloc[0]) and not bool(lo.fbs_row["needs_cover"].iloc[0])
    assert any("порог риска по умолчанию" in w for w in hi.warnings)
    assert any("Нет норматива DOS" in w for w in hi.warnings)


# ---------- поставки ----------


def test_supply_normalization_reproduces_fixture() -> None:
    inp = load_excel_snapshot(FIXTURES)
    sup = inp.supply_raw
    raw = sup.assign(
        location=sup["location"].where(sup["platform"] == R.OZON),  # у WB и ЯМ локация из источника пустая
        stage=pd.Series(pd.NA, index=sup.index, dtype="string"),
    )
    out = normalize_supplies(raw, inp.refs)
    assert out["stage"].tolist() == sup["stage"].tolist()
    # Э1-6: у 203 поставок Ozon в книге локация пустая; по M-коду — «Не сопоставлено»
    known = sup["location"].notna()
    assert out.loc[known, "location"].tolist() == sup.loc[known, "location"].tolist()
    assert (out.loc[~known, "location"] == R.LOC_UNMAPPED).all()


def test_unknown_supply_status_is_not_counted() -> None:
    from app.calc.stock import supplies_to_stock

    sup = pd.DataFrame({
        "platform": ["WB", "WB", "Ozon"], "stage": ["Заявка", R.STAGE_UNKNOWN, "Заявка"],
        "location": ["РФ"] * 3, "warehouse": ["Коледино"] * 3, "article": ["M1"] * 3,
        "remaining": [5.0, 7.0, 9.0], "loaded_at": [dt.datetime(2026, 11, 26)] * 3,
    })  # fmt: skip
    out = supplies_to_stock(sup)
    assert out["qty"].tolist() == [5.0]  # «Неизвестно» и Ozon (двойной счёт) не учитываются
    assert out["indicator"].tolist() == [R.REQUESTED]


def test_calc_is_pure_and_deterministic() -> None:
    inp = load_excel_snapshot(FIXTURES)
    a = calc(inp.stock_raw, inp.supply_raw, inp.sku, inp.plan, inp.settings, inp.refs)
    b = calc(inp.stock_raw, inp.supply_raw, inp.sku, inp.plan, inp.settings, inp.refs)
    pd.testing.assert_frame_equal(a.calc_row, b.calc_row)
    assert np.isfinite(a.calc_row["dos_now"].dropna()).all()


def test_fbs_cover_first_switch() -> None:
    from app.calc.fbs import sort_fbs_queue

    q = pd.DataFrame({"signal": ["1"] * 3, "needs_cover": [False, True, False], "abc": ["A", "B", "C"],
                      "platform": ["Ozon"] * 3, "article": ["M1", "M2", "M3"]})  # fmt: skip
    assert sort_fbs_queue(q)["article"].tolist() == ["M1", "M3", "M2"]  # как в книге: «Нет» раньше «Да»
    assert sort_fbs_queue(q, cover_first=True)["article"].tolist() == ["M2", "M1", "M3"]


def test_clip_negative_stock_switch() -> None:
    from app.calc.stock import normalize_stock

    raw = _raw_stock([{"platform": "ЦС", "channel": "ЦС", "location_src": "ДМД", "warehouse_src": "Домодедово",
                       "article": "M1", "indicator": "Доступно", "qty": -5}])  # fmt: skip
    assert normalize_stock(raw, _empty_supply(), _sku(["M1"]), refs())["qty"].tolist() == [-5.0]
    assert normalize_stock(raw, _empty_supply(), _sku(["M1"]), refs(), clip_negative=True)["qty"].tolist() == [0.0]
