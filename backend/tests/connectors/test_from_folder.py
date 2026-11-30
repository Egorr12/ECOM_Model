"""Снапшот из папки с образцами = эталон (проверка этапа 2 по ТЗ).

Папка tests/fixtures/sources_2026-11-26 собрана из копий источников среза 26.11 16:17.
"""

from __future__ import annotations

import datetime as dt

import pandas as pd
import pytest

from app.calc import calc
from app.calc.labels import CALC_ROW_RU, CS_BALANCE_RU, FBS_ROW_RU, to_ru
from app.calc.snapshot_io import load_excel_snapshot
from app.connectors.base import SourceResult, SourceStatus
from app.connectors.registry import load_source
from app.pipeline.normalize import build_sku, build_stock_raw, build_supply_raw
from tests.calc.golden import compare_frames
from tests.conftest import EXPECTED, FIXTURES, SNAPSHOT_TIME, sources_config

pytestmark = pytest.mark.golden


@pytest.fixture(scope="module")
def results() -> list[SourceResult]:
    cfg = sources_config()
    return [load_source(s, cfg, SNAPSHOT_TIME) for s in cfg.enabled()]


def test_all_sources_ok(results: list[SourceResult]) -> None:
    bad = [(r.code, r.status, r.error_text) for r in results if r.status != SourceStatus.ok]
    assert not bad


def test_control_sheet_rows_and_sums(results: list[SourceResult]) -> None:
    # лист «Контроль» книги: строк и сумма по каждому источнику остатков
    control = pd.read_parquet(EXPECTED / "control.parquet").set_index("Проверка")
    stock = build_stock_raw(results)
    expected = control[["Строк", "Сумма"]].to_dict("index")
    for source, g in stock.groupby("source"):
        assert len(g) == expected[str(source)]["Строк"], source
        assert g["qty"].sum() == expected[str(source)]["Сумма"], source


def test_stock_raw_equals_golden_input(results: list[SourceResult]) -> None:
    exp = load_excel_snapshot(FIXTURES).stock_raw
    key = ["platform", "channel", "location_src", "warehouse_src", "article", "indicator", "source"]
    got = build_stock_raw(results).groupby(key, dropna=False)["qty"].agg(["sum", "size"])
    want = exp.groupby(key, dropna=False)["qty"].agg(["sum", "size"])
    pd.testing.assert_frame_equal(got.sort_index(), want.sort_index(), check_dtype=False)


def test_sku_equals_golden_input(results: list[SourceResult]) -> None:
    exp = load_excel_snapshot(FIXTURES).sku.set_index("article").sort_index()
    got = build_sku(results).set_index("article").sort_index()
    assert list(got.index) == list(exp.index)
    for col in exp.columns:
        a, b = got[col].astype(object), exp[col].astype(object)
        diff = [(i, x, y) for i, x, y in zip(a.index, a, b, strict=True) if not (pd.isna(x) and pd.isna(y)) and x != y]
        assert not diff, (col, diff[:3])


def test_supplies_equal_golden_input(results: list[SourceResult]) -> None:
    inp = load_excel_snapshot(FIXTURES)
    got = build_supply_raw(results, inp.refs, dt.date(2026, 11, 26))
    exp = inp.supply_raw
    assert len(got) == len(exp) and got["remaining"].sum() == exp["remaining"].sum()
    cols = ["platform", "supply_no", "status_src", "stage", "warehouse", "article", "qty", "remaining"]
    a = got[cols].astype(str).sort_values(cols).reset_index(drop=True)
    b = exp[cols].astype(str).sort_values(cols).reset_index(drop=True)
    pd.testing.assert_frame_equal(a, b)
    # локации: совпадают все, кроме 203 поставок Ozon без кластера (Э1-6)
    known = exp["location"].notna().sum()
    assert got["location"].isin(exp["location"].dropna()).sum() == known


def test_calc_from_folder_equals_golden(results: list[SourceResult], expected_frame) -> None:  # type: ignore[no-untyped-def]
    inp = load_excel_snapshot(FIXTURES)  # справочники, параметры и план — из книги (в приложении — из БД)
    sku = build_sku(results)
    res = calc(build_stock_raw(results), build_supply_raw(results, inp.refs, dt.date(2026, 11, 26)), sku,
               inp.plan, inp.settings, inp.refs)  # fmt: skip
    tol_calc = {c: 0.01 for c in ["Спрос_мес", "Спрос_день", "Факт_день", "Целевой_запас"]} | {
        "DOS_тек": 0.1, "DOS_с_пост": 0.1}  # fmt: skip
    problems = compare_frames(to_ru(res.calc_row, CALC_ROW_RU), expected_frame("calc_row"), ["Ключ"], tol_calc)
    problems += compare_frames(to_ru(res.cs_balance, CS_BALANCE_RU), expected_frame("cs_balance"), ["Артикул"],
                               {"Спрос_день_всего": 0.01})  # fmt: skip
    tol_fbs = {c: 0.01 for c in ["Спрос_день", "Факт_день", "Спрос_основной", "Спрос_ФФ"]} | {
        "DOS_основной": 0.1, "DOS_ФФ": 0.1}  # fmt: skip
    problems += compare_frames(to_ru(res.fbs_row, FBS_ROW_RU), expected_frame("fbs_row"), ["Ключ"], tol_fbs)
    assert not problems, "\n".join(problems)
