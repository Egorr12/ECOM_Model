"""Парсеры файлов-источников: граничные случаи выгрузок (ТЗ, уровень тестов 3)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import openpyxl
import pandas as pd
import pytest

from app.calc import rules as R
from app.connectors import files as f
from app.connectors.base import SourceError, SourceStatus
from app.connectors.registry import SOURCES_BY_CODE, load_source
from app.connectors.tabular import read_csv_1c, read_xlsx
from tests.conftest import SNAPSHOT_TIME, sources_config

NOW = SNAPSHOT_TIME


def xlsx(path: Path, sheet: str, rows: list[list[object]]) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    for r in rows:
        ws.append(r)
    wb.save(path)
    return path


def test_header_found_below_service_rows(tmp_path: Path) -> None:
    p = xlsx(tmp_path / "a.xlsx", "Лист1", [["Отчёт"], [], ["Артикул ", "Кол-во"], ["M1", 5]])
    df, found = read_xlsx(p, "Лист1", ["Артикул", "Кол-во"])
    assert found == ["Артикул", "Кол-во"] and df.to_dict("records") == [{"Артикул": "M1", "Кол-во": 5}]


def test_missing_columns_is_readable_error(tmp_path: Path) -> None:
    p = xlsx(tmp_path / "a.xlsx", "Sheet1", [["Артикул", "Остаток"], ["M1", 1]])
    with pytest.raises(SourceError, match="не найдены колонки Кол-во"):
        read_xlsx(p, "Sheet1", ["Артикул", "Кол-во"])


def test_falls_back_to_first_sheet(tmp_path: Path) -> None:
    p = xlsx(tmp_path / "a.xlsx", "Другое имя", [["Артикул продавца", "Количество"], ["m1 ", 3]])
    out = f.parse_wb_fbs(p, NOW)
    assert out[["article", "qty", "warehouse_src", "physical"]].to_dict("records") == [
        {"article": "M1", "qty": 3.0, "warehouse_src": "Мой склад", "physical": False}
    ]


def test_wb_rb_drops_total_row_and_finds_columns_by_alias(tmp_path: Path) -> None:
    p = xlsx(tmp_path / "rb.xlsx", "Sheet1", [["Заголовок"], ["Артикул", "Текущий остаток"], ["M1", 10], ["M2", 0],
                                              ["Общий итог", 10]])  # fmt: skip
    out = f.parse_wb_rb(p, NOW)
    assert out["article"].tolist() == ["M1"] and out["warehouse_src"].tolist() == ["WB РБ"]


def test_ekb_uses_last_7_chars_and_keeps_duplicates(tmp_path: Path) -> None:
    p = xlsx(tmp_path / "ekb.xlsx", "Sheet1", [["Артикул", "Доступный остаток"], ["OWN-M863301", 5], ["X M863301", 2],
                                               ["M512302-DEF", 9]])  # fmt: skip
    parse = SOURCES_BY_CODE["FF_EKB"].file.parse  # type: ignore[union-attr]
    out = parse(p, NOW)
    assert out["article"].tolist() == ["M863301", "M863301"]  # «302-DEF» не начинается с M — отсекается, как в M-коде
    assert out["qty"].sum() == 7 and set(out["location_src"]) == {"ФФ Екатеринбург"}


def test_soh_skips_group_rows(tmp_path: Path) -> None:
    p = xlsx(tmp_path / "soh.xlsx", "Лист1", [["Товары на складах"], [], ["Номенклатура.Артикул ", "Конечный остаток"],
                                              ["Склад ответственного хранения", 999], ['АО "Денвью"', 999],
                                              ["M411001", None], ["M512114", 720]])  # fmt: skip
    out = f.parse_soh(p, NOW)
    assert out[["article", "qty"]].to_dict("records") == [{"article": "M512114", "qty": 720.0}]
    assert (out["channel"] == R.CH_SOH).all()


def test_csv_1c_ru_numbers_bom_and_quotes(tmp_path: Path) -> None:
    p = tmp_path / "cs.csv"
    p.write_text('﻿Артикул;Номенклатура;Свободно;Остатки по заказам\r\nM1;Гель "MANGO";1 234,000;5,500\r\nИтого;;1 234;\r\n',
                 encoding="utf-8")  # fmt: skip
    out = f.parse_cs(p, NOW)
    got = {(r.indicator, r.qty) for r in out.itertuples()}
    assert got == {(R.AVAILABLE, 1234.0), (R.RESERVE, 5.5)}


def test_csv_not_utf8_is_error(tmp_path: Path) -> None:
    p = tmp_path / "x.csv"
    p.write_bytes("Артикул;Количество\r\n".encode("cp1251"))
    with pytest.raises(SourceError, match="UTF-8"):
        read_csv_1c(p, ["Артикул"])


def test_unbooked_keeps_client_and_cluster(tmp_path: Path) -> None:
    p = tmp_path / "u.csv"
    p.write_text("Счет;Артикул;Количество;Клиент;Кластер источник\r\nГР1;M1;156,000;Интернет Решения ООО;Дальний\r\n",
                 encoding="utf-8")  # fmt: skip
    r = f.parse_unbooked(p, NOW).iloc[0]
    assert (r["platform"], r["channel"], r["warehouse_src"], r["location_src"], r["qty"]) == (
        R.ONEC, R.CH_UNBOOKED, "Интернет Решения ООО", "Дальний", 156.0,
    )  # fmt: skip


def test_sku_status_joins_multiple_values() -> None:
    d = pd.DataFrame({"article": ["M1", "M1", "M1", "M2"], "value": ["Новинка", "Вывод", "Новинка", None]})
    out = f.group_statuses(d).set_index("article")["status_1c"]
    assert out["M1"] == "Вывод / Новинка" and pd.isna(out["M2"])


def test_logistics_prefers_named_box(tmp_path: Path) -> None:
    p = xlsx(tmp_path / "l.xlsx", "Лист1", [[], [], [], [], ["Артикул ", "Коробка для заказа", "Количество штук в коробке"],
                                            ["M1", None, 6], ["M1", "ГК400", 12], ["M2", "ГК", 0]])  # fmt: skip
    out = f.parse_sku_logistics(p, NOW).set_index("article")["pack_qty"]
    assert out["M1"] == 12 and out["M2"] == 0  # 0 → 1 при сборке справочника SKU


# ---------- статусы источника ----------


def test_missing_file_is_no_data_not_zero(tmp_path: Path) -> None:
    cfg = sources_config(tmp_path)
    res = load_source(SOURCES_BY_CODE["FF_KZN"], cfg, NOW)
    assert res.status == SourceStatus.no_data and res.frame is None and "Файл не найден" in (res.error_text or "")
    assert not res.usable


def test_broken_file_is_error(tmp_path: Path) -> None:
    (tmp_path / "ff_exports").mkdir()
    (tmp_path / "ff_exports" / "Остатки_ФФ_Казань.xlsx").write_text("не excel")
    res = load_source(SOURCES_BY_CODE["FF_KZN"], sources_config(tmp_path), NOW)
    assert res.status == SourceStatus.error and "не удалось открыть" in (res.error_text or "")


def test_empty_file_is_no_data(tmp_path: Path) -> None:
    (tmp_path / "ff_exports").mkdir()
    xlsx(
        tmp_path / "ff_exports" / "Остатки_ФФ_Казань.xlsx",
        "Остатки",
        [["Название", "Артикул", "Кол-во"], ["x", "M1", 0]],
    )
    res = load_source(SOURCES_BY_CODE["FF_KZN"], sources_config(tmp_path), NOW)
    assert res.status == SourceStatus.no_data and res.rows == 0


def test_stale_file_is_marked_but_still_used() -> None:
    cfg = sources_config(stale_hours={"FF_KZN": 1})
    from app.pipeline.refresh import moscow_now

    res = load_source(SOURCES_BY_CODE["FF_KZN"], cfg, moscow_now() + dt.timedelta(hours=3))
    assert res.status == SourceStatus.stale and res.usable and res.rows == 256


def test_unchanged_file_is_reused_by_sha256() -> None:
    calls: list[tuple[str, str]] = []
    cached = pd.DataFrame({"x": [1]})

    def reuse(code: str, sha: str) -> pd.DataFrame:
        calls.append((code, sha))
        return cached

    res = load_source(SOURCES_BY_CODE["FF_KZN"], sources_config(), NOW, reuse=reuse)
    assert res.frame is cached and calls and len(calls[0][1]) == 64
    assert res.files[0].name == "Остатки_ФФ_Казань.xlsx"


def test_file_time_is_in_app_timezone(tmp_path: Path) -> None:
    from zoneinfo import ZoneInfo

    from app.connectors.base import FileInfo

    p = tmp_path / "a.txt"
    p.write_text("x")
    msk = FileInfo.of(p, "Europe/Moscow").mtime
    utc = FileInfo.of(p, "UTC").mtime
    assert msk - utc == dt.timedelta(hours=3)
    now_msk = dt.datetime.now(ZoneInfo("Europe/Moscow")).replace(tzinfo=None)
    assert abs((now_msk - msk).total_seconds()) < 60
