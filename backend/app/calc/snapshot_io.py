"""Чтение снапшота в формате книги ECOM_Монитор.xlsx (parquet-фикстуры с русскими колонками).

Используется эталонным тестом и режимом CONNECTORS_MODE=fixtures.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd

from app.calc.model import CalcInput, CalcSettings, Refs
from app.calc.normalize import not_no, to_number, yes

_MONTH_COL = re.compile(r"^\s*(\d{4}-\d{2})")
Reader = Callable[[str], pd.DataFrame]


def _read(folder: Path, stem: str) -> pd.DataFrame:
    return pd.read_parquet(folder / f"{stem}.parquet")


def _rename(df: pd.DataFrame, mapping: dict[str, str]) -> pd.DataFrame:
    return df.rename(columns=mapping)[list(mapping.values())]


def setting_values_from_params(params: dict[str, Any]) -> dict[str, Any]:
    """Строки tblПараметры (название → значение) → значения таблицы `setting` по ключам.

    Параметров, которых в книге нет (порог FBS по умолчанию, мин. заказов для доли SKU), берутся
    начальные значения из app/settings_schema.py — это числа из M-кода (Э0-4, Э1-8).
    """
    from app.settings_schema import PARAMS_BY_LABEL, coerce

    out: dict[str, Any] = {}
    for label, value in params.items():
        p = PARAMS_BY_LABEL.get(label.strip())
        if p is not None and value is not None:
            out[p.key] = coerce(p, value)
    return out


def settings_from_params(params: dict[str, Any]) -> CalcSettings:
    from app.settings_schema import calc_settings

    return calc_settings(setting_values_from_params({k: v["value"] for k, v in params.items()}))


def plan_long(plan_wide: pd.DataFrame) -> pd.DataFrame:
    """Лист «Спрос» (Маркетплейс, Артикул, Наименование, ГГГГ-ММ…) → длинный формат plan_line."""
    month_cols = {c: m.group(1) for c in plan_wide.columns if (m := _MONTH_COL.match(str(c)))}
    long = plan_wide.melt(
        id_vars=["Маркетплейс", "Артикул"], value_vars=list(month_cols), var_name="col", value_name="qty"
    )
    return pd.DataFrame(
        {
            "platform_raw": long["Маркетплейс"].astype("string"),
            "article_raw": long["Артикул"].astype("string"),
            "month": long["col"].map(month_cols).astype("string"),
            "qty": to_number(long["qty"]),
        }
    )


def load_excel_snapshot(folder: Path) -> CalcInput:
    stock_raw = _rename(
        _read(folder, "stock_raw"),
        {"Площадка": "platform", "Канал": "channel", "Локация": "location_src", "Склад": "warehouse_src",
         "Артикул": "article", "Показатель": "indicator", "Количество": "qty", "Физический": "physical",
         "Источник": "source", "Загружено": "loaded_at"},
    )  # fmt: skip
    stock_raw["physical"] = yes(stock_raw["physical"])
    supply_raw = _rename(
        _read(folder, "supply_raw"),
        {"Площадка": "platform", "Номер": "supply_no", "Статус источника": "status_src", "Этап": "stage",
         "Локация": "location", "Склад": "warehouse", "Дата": "planned_date", "Артикул": "article",
         "Количество": "qty", "Осталось": "remaining", "Загружено": "loaded_at"},
    )  # fmt: skip
    sku = _rename(
        _read(folder, "sku"),
        {"Артикул": "article", "Наименование": "name", "Бренд": "brand", "Серия": "series",
         "Категория товара": "product_category", "Тип": "type", "Штрихкод": "barcode",
         "Категория Ozon": "cat_ozon", "Категория WB": "cat_wb", "Категория ЯМ": "cat_ym",
         "ABC Ozon": "abc_ozon", "ABC WB": "abc_wb", "ABC ЯМ": "abc_ym", "Статус 1С": "status_1c",
         "Кратность": "pack_qty", "Факт Ozon": "fact_ozon", "Факт WB": "fact_wb", "Факт ЯМ": "fact_ym",
         "В производстве": "in_production"},
    )  # fmt: skip

    params = json.loads((folder / "params.json").read_text())
    return CalcInput(
        stock_raw=stock_raw,
        supply_raw=supply_raw,
        sku=sku,
        plan=plan_long(_read(folder, "plan")),
        settings=settings_from_params(params),
        refs=refs_from_book(lambda stem: _read(folder, stem)),
    )


def refs_from_book(read: Reader) -> Refs:
    """Справочники листа «Параметры» (русские колонки книги) → Refs. `read(stem)` — таблица по имени фикстуры."""
    norm = _rename(
        read("ref_norm"),
        {"Площадка": "platform", "Канал": "channel", "ABC": "abc", "Цель DOS": "dos_target",
         "Порог риска DOS": "dos_risk", "Порог оверстока DOS": "dos_over"},
    )  # fmt: skip
    channel_share = _rename(read("ref_channel_share"), {"Площадка": "platform", "Канал": "channel", "Доля": "share"})
    channel_share["share"] = to_number(channel_share["share"])
    location_share = _rename(
        read("ref_location_share"),
        {"Площадка": "platform", "Канал": "channel", "Локация": "location", "Доля": "share",
         "Обслуживается": "served"},
    )  # fmt: skip
    location_share["share"] = to_number(location_share["share"])
    location_share["served"] = yes(location_share["served"])
    warehouse = _rename(
        read("ref_warehouse"),
        {"Площадка": "platform", "Канал": "channel", "Склад источника": "warehouse_src", "Локация": "location",
         "Учитывать": "counted"},
    )  # fmt: skip
    warehouse["counted"] = not_no(warehouse["counted"])
    client = _rename(
        read("ref_client"),
        {"Клиент 1С": "client_1c", "Площадка": "platform", "Канал": "channel", "Локация": "location"},
    )
    cluster_alias = _rename(
        read("ref_cluster_alias"),
        {"Площадка": "platform", "Кластер источника": "cluster_src", "Локация": "location"},
    )
    supply_status = _rename(
        read("ref_supply_status"),
        {"Площадка": "platform", "Статус источника": "status_src", "Этап": "stage"},
    )
    orders = _rename(
        read("channel_orders_db"),
        {"Площадка": "platform", "Артикул": "article", "Склад": "warehouse", "Шт": "qty"},
    )
    orders["qty"] = to_number(orders["qty"])

    return Refs(
        norm=norm,
        channel_share=channel_share,
        location_share=location_share,
        warehouse=warehouse,
        client=client,
        cluster_alias=cluster_alias,
        supply_status=supply_status,
        channel_orders_db=orders,
    )
