"""Соответствие английских колонок модели русским названиям книги (сверка, выгрузки в Excel)."""

from __future__ import annotations

import pandas as pd

STOCK_RU = {
    "platform": "Площадка", "channel": "Канал", "location": "Локация", "warehouse": "Склад",
    "article": "Артикул", "name": "Наименование", "abc": "ABC", "status_1c": "Статус 1С",
    "indicator": "Показатель", "physical": "Физический", "source": "Источник", "qty": "Количество",
    "loaded_at": "Загружено",
}  # fmt: skip

CALC_ROW_RU = {
    "key": "Ключ", "platform": "Площадка", "channel": "Канал", "location": "Локация", "article": "Артикул",
    "name": "Наименование", "product_category": "Категория товара", "abc": "ABC", "status_1c": "Статус 1С",
    "cat_mp": "Категория МП", "available": "Доступно", "in_transit": "В пути", "requested": "Заявки",
    "to_ship": "К отгрузке", "stock_with_inbound": "Запас_с_поступлениями", "demand_month": "Спрос_мес",
    "demand_day": "Спрос_день", "fact_day": "Факт_день", "dos_target": "Цель_DOS", "dos_risk": "Порог_риска",
    "dos_over": "Порог_оверстока", "target_stock": "Целевой_запас", "dos_now": "DOS_тек",
    "dos_inbound": "DOS_с_пост", "status": "Статус", "action": "Действие", "need": "Потребность",
    "pack_qty": "Кратность", "need_rounded": "Потребность_окр", "can_from_cs": "Можно_с_ЦС",
    "cs_limited": "Ограничено_ЦС",
}  # fmt: skip

CS_BALANCE_RU = {
    "article": "Артикул", "name": "Наименование", "status_1c": "Статус 1С", "abc_ozon": "ABC Ozon",
    "abc_wb": "ABC WB", "abc_ym": "ABC ЯМ", "cs_free": "ЦС_свободно", "cs_reserved": "ЦС_резерв", "soh": "СОХ",
    "in_production": "В производстве", "cs_resource": "Ресурс_ЦС", "fbs_dmd_ozon": "FBS_ДМД_Ozon",
    "fbs_dmd_wb": "FBS_ДМД_WB", "fbs_dmd_ym": "FBS_ДМД_ЯМ", "need_ozon": "Потребность_Ozon",
    "need_wb": "Потребность_WB", "need_ym": "Потребность_ЯМ", "need_ff": "Потребность_ФФ",
    "need_total": "Потребность_всего", "cs_deficit": "Дефицит_ЦС", "cs_after": "Остаток_ЦС_после",
    "network_available": "Сеть_доступно", "network_inbound": "Сеть_с_поступлениями",
    "demand_day_total": "Спрос_день_всего", "stock_total": "Запас_всего", "cs_status": "Статус_ЦС",
}  # fmt: skip

FBS_ROW_RU = {
    "key": "Ключ", "platform": "Площадка", "article": "Артикул", "name": "Наименование", "abc": "ABC",
    "status_1c": "Статус 1С", "cat_mp": "Категория МП", "fbs_dmd": "FBS_ДМД", "fbs_ff": "FBS_ФФ",
    "cs_free": "ЦС_свободно", "demand_day": "Спрос_день", "fact_day": "Факт_день",
    "main_available": "Доступно_основной", "main_demand": "Спрос_основной", "dos_main": "DOS_основной",
    "ff_available": "Доступно_ФФ", "ff_demand": "Спрос_ФФ", "dos_ff": "DOS_ФФ", "signal": "Сигнал",
    "needs_cover": "Нужна_подстраховка", "ref_7d": "Справочно_7дн", "barcode": "Штрихкод",
}  # fmt: skip


def to_ru(df: pd.DataFrame, mapping: dict[str, str]) -> pd.DataFrame:
    """Переименовать колонки в русские (в порядке mapping); bool → «Да»/«Нет»."""
    out = df[list(mapping)].rename(columns=mapping)
    for col in out.columns:
        if pd.api.types.is_bool_dtype(out[col].dtype):
            out[col] = out[col].map({True: "Да", False: "Нет"}).astype("string")
    return out
