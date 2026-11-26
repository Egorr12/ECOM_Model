"""Целостность эталонного снапшота 26.11.2026 (16:17).

Проверяем, что parquet-фикстуры извлечены из той самой книги и что в ожидаемых выходах
сходятся контрольные цифры ТЗ («Тестирование и приёмка»). Это не тест расчёта —
это проверка эталона, с которым будет сверяться ядро на этапе 1.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any

import pandas as pd
import pytest

from tests.conftest import EXPECTED, FIXTURES, SOURCE_XLSX

Frame = Callable[[str], pd.DataFrame]


@pytest.mark.parametrize("folder", [FIXTURES, EXPECTED])
def test_manifest_matches_source_workbook(folder) -> None:  # type: ignore[no-untyped-def]
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["source_sha256"] == hashlib.sha256(SOURCE_XLSX.read_bytes()).hexdigest()
    for name, meta in manifest["files"].items():
        assert (folder / name).is_file(), name
        if name.endswith(".parquet"):
            assert len(pd.read_parquet(folder / name)) == meta["rows"], name


def test_input_row_counts(fixture_frame: Frame) -> None:
    assert len(fixture_frame("stock_raw")) == 15702
    assert len(fixture_frame("supply_raw")) == 2579
    assert len(fixture_frame("sku")) == 665
    assert len(fixture_frame("plan")) == 1842
    assert fixture_frame("channel_orders_db").empty  # «Доли каналов из БД» = Нет


def test_params_present(params: dict[str, Any]) -> None:
    assert params["Месяц плана"]["value"] == "2026-12-01"
    assert params["Мин. спрос в локации, шт/день"]["value"] == 0.2
    assert params["Порог округления до короба"]["value"] == 0.5
    assert params["Учитывать СОХ в ресурсе ЦС"]["value"] == "Нет"
    assert params["Доли каналов из БД"]["value"] == "Нет"


CHANNEL_TOTALS = {
    # площадка, канал: доступно, спрос/день, потребность (окр.), можно с ЦС
    ("Ozon", "FBO"): (326_574, 7177.01, 61_806, 40_608),
    ("WB", "FBO"): (129_528, 1689.51, 1_425, 1_150),
    ("ФФ", "ФФ"): (107_637, 3331.97, 23_833, 17_784),
    ("ЯМ", "FBY"): (34_136, 504.25, 3_033, 2_622),
}


def test_calc_control_figures(expected_frame: Frame) -> None:
    c = expected_frame("calc_row")
    assert len(c) == 13_909
    cols = ["Доступно", "Спрос_день", "Потребность_окр", "Можно_с_ЦС"]
    g = c.groupby(["Площадка", "Канал"])[cols].sum().reset_index()
    totals = {(r["Площадка"], r["Канал"]): r for r in g.to_dict("records")}
    assert set(totals) == set(CHANNEL_TOTALS)
    for key, (avail, demand, need, from_cs) in CHANNEL_TOTALS.items():
        row = totals[key]
        assert row["Доступно"] == avail
        assert row["Спрос_день"] == pytest.approx(demand, abs=0.01)
        assert row["Потребность_окр"] == need
        assert row["Можно_с_ЦС"] == from_cs
    assert c["Статус"].value_counts().to_dict() == {
        "0. Мало спроса": 7017,
        "0. Нет спроса": 63,
        "1. Нет в наличии": 1916,
        "2. Риск": 711,
        "3. Ниже цели": 804,
        "4. Норма": 1905,
        "5. Оверсток": 1493,
    }
    assert (c["Ограничено_ЦС"] == "Да").sum() == 346
    assert c["Ключ"].is_unique


def test_cs_control_figures(expected_frame: Frame) -> None:
    cs = expected_frame("cs_balance")
    assert len(cs) == 515
    assert cs["ЦС_свободно"].sum() == 552_222
    assert cs["Потребность_всего"].sum() == 90_097
    assert cs["Дефицит_ЦС"].sum() == 23_292
    assert (cs["Дефицит_ЦС"] > 0).sum() == 24


def test_fbs_control_figures(expected_frame: Frame) -> None:
    f = expected_frame("fbs_row")
    assert len(f) == 1182
    counts = f.groupby(["Сигнал", "Площадка"]).size().to_dict()
    for platform, has_cs, no_cs in [("Ozon", 173, 3), ("WB", 278, 5), ("ЯМ", 236, 4)]:
        assert counts[("1. Закончился, есть на ЦС", platform)] == has_cs
        assert counts[("2. Закончился, нет на ЦС", platform)] == no_cs


def test_stock_control_figures(expected_frame: Frame) -> None:
    s = expected_frame("stock")
    assert len(s) == 15_381
    assert s["Количество"].sum() == 1_514_248
