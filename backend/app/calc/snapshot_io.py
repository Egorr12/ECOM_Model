"""Чтение снапшота в формате книги ECOM_Монитор.xlsx (parquet-фикстуры с русскими колонками).

Используется эталонным тестом и режимом CONNECTORS_MODE=fixtures.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Any

import pandas as pd

from app.calc.model import CalcInput, CalcSettings, Refs
from app.calc.normalize import not_no, to_number, yes

# Параметры, которых нет в книге, но которые M-код задаёт числом прямо в коде.
# По правилу 10 они вынесены в настройки; при импорте из книги берётся значение из M-кода.
EXCEL_IMPLICIT_PARAMS: dict[str, Any] = {
    "Мин. заказов для доли SKU, шт": 30,  # «3 Расчёт»: [Итого] >= 30
    "Порог риска FBS по умолчанию, DOS": 14,  # «4 FBS»: if Table.IsEmpty(нр) then 14
}

_MONTH_COL = re.compile(r"^\s*(\d{4}-\d{2})")


def _read(folder: Path, stem: str) -> pd.DataFrame:
    return pd.read_parquet(folder / f"{stem}.parquet")


def _rename(df: pd.DataFrame, mapping: dict[str, str]) -> pd.DataFrame:
    return df.rename(columns=mapping)[list(mapping.values())]


def settings_from_params(params: dict[str, Any]) -> CalcSettings:
    values = {**EXCEL_IMPLICIT_PARAMS, **{k: v["value"] for k, v in params.items()}}
    month = values["Месяц плана"]
    month = dt.date.fromisoformat(str(month)[:10]) if not isinstance(month, dt.date) else month
    return CalcSettings(
        plan_month=month.replace(day=1),
        min_demand_per_day=float(values["Мин. спрос в локации, шт/день"]),
        pack_round_threshold=float(values["Порог округления до короба"]),
        soh_in_cs_resource=str(values["Учитывать СОХ в ресурсе ЦС"]) == "Да",
        channel_shares_from_db=str(values["Доли каналов из БД"]) == "Да",
        min_orders_for_sku_share=float(values["Мин. заказов для доли SKU, шт"]),
        fbs_default_risk_dos=float(values["Порог риска FBS по умолчанию, DOS"]),
    )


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

    norm = _rename(
        _read(folder, "ref_norm"),
        {"Площадка": "platform", "Канал": "channel", "ABC": "abc", "Цель DOS": "dos_target",
         "Порог риска DOS": "dos_risk", "Порог оверстока DOS": "dos_over"},
    )  # fmt: skip
    channel_share = _rename(
        _read(folder, "ref_channel_share"), {"Площадка": "platform", "Канал": "channel", "Доля": "share"}
    )
    channel_share["share"] = to_number(channel_share["share"])
    location_share = _rename(
        _read(folder, "ref_location_share"),
        {"Площадка": "platform", "Канал": "channel", "Локация": "location", "Доля": "share",
         "Обслуживается": "served"},
    )  # fmt: skip
    location_share["share"] = to_number(location_share["share"])
    location_share["served"] = yes(location_share["served"])
    warehouse = _rename(
        _read(folder, "ref_warehouse"),
        {"Площадка": "platform", "Канал": "channel", "Склад источника": "warehouse_src", "Локация": "location",
         "Учитывать": "counted"},
    )  # fmt: skip
    warehouse["counted"] = not_no(warehouse["counted"])
    client = _rename(
        _read(folder, "ref_client"),
        {"Клиент 1С": "client_1c", "Площадка": "platform", "Канал": "channel", "Локация": "location"},
    )
    cluster_alias = _rename(
        _read(folder, "ref_cluster_alias"),
        {"Площадка": "platform", "Кластер источника": "cluster_src", "Локация": "location"},
    )
    supply_status = _rename(
        _read(folder, "ref_supply_status"),
        {"Площадка": "platform", "Статус источника": "status_src", "Этап": "stage"},
    )
    orders = _rename(
        _read(folder, "channel_orders_db"),
        {"Площадка": "platform", "Артикул": "article", "Склад": "warehouse", "Шт": "qty"},
    )
    orders["qty"] = to_number(orders["qty"])

    params = json.loads((folder / "params.json").read_text())
    return CalcInput(
        stock_raw=stock_raw,
        supply_raw=supply_raw,
        sku=sku,
        plan=plan_long(_read(folder, "plan")),
        settings=settings_from_params(params),
        refs=Refs(
            norm=norm,
            channel_share=channel_share,
            location_share=location_share,
            warehouse=warehouse,
            client=client,
            cluster_alias=cluster_alias,
            supply_status=supply_status,
            channel_orders_db=orders,
        ),
    )
