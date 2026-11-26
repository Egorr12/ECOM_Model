"""Эталон: полный calc() на снапшоте 26.11.2026 против д_Сток, д_Расчёт, д_ЦС, д_FBS.

Правило 6: этот тест не правится под код — правится код.
"""

from __future__ import annotations

from collections.abc import Callable

import pandas as pd
import pytest

from app.calc import CalcResult, calc
from app.calc.labels import CALC_ROW_RU, CS_BALANCE_RU, FBS_ROW_RU, STOCK_RU, to_ru
from app.calc.snapshot_io import load_excel_snapshot
from tests.calc.golden import compare_frames
from tests.conftest import FIXTURES

pytestmark = pytest.mark.golden
Frame = Callable[[str], pd.DataFrame]

DEMAND_TOL = 0.01
DOS_TOL = 0.1


@pytest.fixture(scope="module")
def result() -> CalcResult:
    inp = load_excel_snapshot(FIXTURES)
    return calc(inp.stock_raw, inp.supply_raw, inp.sku, inp.plan, inp.settings, inp.refs)


def _check(problems: list[str]) -> None:
    assert not problems, "\n".join(problems)


STOCK_KEY = ["Площадка", "Канал", "Локация", "Склад", "Артикул", "Наименование", "ABC", "Статус 1С",
             "Показатель", "Физический", "Источник"]  # fmt: skip


def test_stock_nonzero_rows(result: CalcResult, expected_frame: Frame) -> None:
    exp = expected_frame("stock")
    exp = exp[exp["Количество"] != 0]
    act = to_ru(result.stock, STOCK_RU)
    _check(compare_frames(act, exp, STOCK_KEY))


@pytest.mark.xfail(
    strict=True,
    reason="Вопрос Э1-1: в д_Сток 266 строк с количеством 0 (WB FBO 95, ЦС 171), которых нет во входе "
    "и_Остатки; по M-коду (fnСток: Количество <> 0) их получить нельзя",
)
def test_stock_row_count(result: CalcResult, expected_frame: Frame) -> None:
    assert len(result.stock) == len(expected_frame("stock")) == 15_381


def test_calc_rows(result: CalcResult, expected_frame: Frame) -> None:
    exp = expected_frame("calc_row")
    act = to_ru(result.calc_row, CALC_ROW_RU)
    assert len(act) == len(exp) == 13_909
    tol = {c: DEMAND_TOL for c in ["Спрос_мес", "Спрос_день", "Факт_день", "Целевой_запас"]}
    tol |= {"DOS_тек": DOS_TOL, "DOS_с_пост": DOS_TOL}
    _check(compare_frames(act, exp, ["Ключ"], tol))


def test_cs_balance(result: CalcResult, expected_frame: Frame) -> None:
    exp = expected_frame("cs_balance")
    act = to_ru(result.cs_balance, CS_BALANCE_RU)
    assert len(act) == len(exp) == 515
    _check(compare_frames(act, exp, ["Артикул"], {"Спрос_день_всего": DEMAND_TOL}))


def test_fbs_rows(result: CalcResult, expected_frame: Frame) -> None:
    exp = expected_frame("fbs_row")
    act = to_ru(result.fbs_row, FBS_ROW_RU)
    assert len(act) == len(exp) == 1182
    tol = {c: DEMAND_TOL for c in ["Спрос_день", "Факт_день", "Спрос_основной", "Спрос_ФФ"]}
    tol |= {"DOS_основной": DOS_TOL, "DOS_ФФ": DOS_TOL}
    _check(compare_frames(act, exp, ["Ключ"], tol))


def test_fbs_order_matches_excel(result: CalcResult, expected_frame: Frame) -> None:
    # Сортировка очереди — как в M-коде (решение владельца по вопросу Э0-3)
    exp = expected_frame("fbs_row")["Ключ"].tolist()
    assert to_ru(result.fbs_row, FBS_ROW_RU)["Ключ"].tolist() == exp


def test_control_figures(result: CalcResult) -> None:
    c = result.calc_row
    g = c.groupby(["platform", "channel"])[["available", "demand_day", "need_rounded", "can_from_cs"]].sum()
    assert g.loc[("Ozon", "FBO"), "available"] == 326_574
    assert g.loc[("Ozon", "FBO"), "need_rounded"] == 61_806
    assert g.loc[("Ozon", "FBO"), "can_from_cs"] == 40_608
    assert g.loc[("ЯМ", "FBY"), "demand_day"] == pytest.approx(504.25, abs=0.01)
    assert int(c["cs_limited"].sum()) == 346
    cs = result.cs_balance
    assert cs["cs_deficit"].sum() == 23_292
    assert int((cs["cs_deficit"] > 0).sum()) == 24
    assert result.stock["qty"].sum() == 1_514_248
