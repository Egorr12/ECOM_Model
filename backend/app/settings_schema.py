"""Описание параметров таблицы `setting` (аналог листа «Параметры»).

`initial` — значение при первом заполнении. Для параметров из книги оно перезаписывается
командой `cli import-excel`; остальные — предложения, которые владелец подтверждает (Э2-3).
В коде пороги не хардкодятся (правило 10): расчёт получает их только отсюда, через БД.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any, Literal

from app.calc.model import CalcSettings

Kind = Literal["date", "float", "int", "bool", "text", "dict"]


@dataclass(frozen=True)
class Param:
    key: str
    label: str  # как на листе «Параметры» (или новое имя, если в книге параметра нет)
    kind: Kind
    initial: Any
    comment: str
    in_workbook: bool = True


PARAMS: list[Param] = [
    Param("plan_month", "Месяц плана", "date", "2026-12-01", "Какой месяц плана брать в расчёт"),
    Param("fact_window_days", "Окно факта, дней", "int", 30, "Для долей каналов из БД"),
    Param("wb_fbs_source", "Источник WB FBS", "text", "Файл", "Файл = WB_stock_FBS.xlsx; БД = wb.stock_fbs"),
    Param("wb_supply_source", "Источник WB поставок", "text", "Файл", "Файл = ВБ_ Товары в поставках.xlsx; БД"),
    Param("sku_status_source", "Источник статусов 1С", "text", "Файл", "Файл = Статусы_1С.xlsx; БД = onec.*"),
    Param("channel_shares_from_db", "Доли каналов из БД", "bool", False, "Да = доли FBO/ФФ по SKU из заказов БД"),
    Param("soh_in_cs_resource", "Учитывать СОХ в ресурсе ЦС", "bool", False, "Да = СОХ добавляется к свободному ДМД"),
    Param("ozon_fbs_warehouse", "Ozon: склад FBS ЦС", "text", "Домодедово FBS", "Склад Ozon FBS для выгрузки"),
    Param("min_demand_per_day", "Мин. спрос в локации, шт/день", "float", 0.2, "Ниже — «Мало спроса»"),
    Param("pack_round_threshold", "Порог округления до короба", "float", 0.5, "С какой доли короба округлять вверх"),
    Param("dos_red_below", "Подсветка: DOS красный, если меньше", "float", 7, "Цвет DOS в интерфейсе"),
    Param("dos_yellow_below", "Подсветка: DOS жёлтый, если меньше", "float", 20, "Цвет DOS в интерфейсе"),
    Param("dos_blue_above", "Подсветка: DOS синий (излишек), если больше", "float", 90, "Цвет DOS в интерфейсе"),
    # нет в книге: числа, которые M-код задаёт прямо в коде (Э0-4, Э1-8)
    Param(
        "min_orders_for_sku_share",
        "Мин. заказов для доли SKU, шт",
        "float",
        30,
        "Доля каналов по SKU — при стольких заказах за окно",
        in_workbook=False,
    ),
    Param(
        "fbs_default_risk_dos",
        "Порог риска FBS по умолчанию, DOS",
        "float",
        14,
        "Если для площадки × ABC нет норматива",
        in_workbook=False,
    ),
    # решения владельца, ждущие ответа: по умолчанию — поведение книги (Р1, Р2 в docs/ECOM_запросы_владельцу)
    Param(
        "fbs_cover_first",
        "Очередь FBS: сначала строки с подстраховкой",
        "bool",
        False,
        "Нет = как в книге («Нет» раньше «Да», Э1-5); Да = сначала «Нужна подстраховка = Да»",
        in_workbook=False,
    ),
    Param(
        "clip_negative_stock",
        "Обрезать отрицательные остатки до нуля",
        "bool",
        False,
        "Нет = как в M-коде; Да = как в ТЗ: в расчёте отрицательные остатки ограничиваются нулём (Э1-7)",
        in_workbook=False,
    ),
    # нет в книге: источники и контроль качества (ТЗ, «Источники данных», «Контроль качества»)
    Param(
        "source_stale_hours",
        "Порог «Устарел» по источникам, ч",
        "dict",
        {
            "OZ_FBO": 3,
            "OZ_FBS": 3,
            "YM_FBY": 3,
            "YM_FBS": 3,
            "YM_SUP": 3,
            "WB_FBO": 30,
            "WB_FBS": 30,
            "WB_RB": 30,
            "SOH": 30,
            "WB_SUP": 30,
            "OZ_SUP": 30,
            "CS": 30,
            "UNBOOKED": 30,
            "PROD": 30,
            "FF_KZN": 30,
            "FF_SPB": 30,
            "FF_KRD": 30,
            "FF_EKB": 30,
            "FACT": 30,
            "SKU_REF": 192,
            "SKU_STATUS": 192,
            "SKU_LOGISTICS": 192,
        },
        "Источник старше порога помечается «Устарел»",
        in_workbook=False,
    ),
    Param(
        "source_file_names",
        "Имена файлов источников",
        "dict",
        {},
        "Переопределение имени файла: {код источника: имя}",
        in_workbook=False,
    ),
    Param(
        "schedule",
        "Расписание",
        "dict",
        {
            "api": "5 8-20 * * *",
            "db": "40 7 * * *",
            "shares": "0 8 * * 1",
            "file_poll_minutes": 5,
            "cleanup": "30 3 * * *",
        },
        "Cron по Москве: API ежечасно 08:05–20:05, БД 07:40, доли — пн; опрос папок; чистка",
        in_workbook=False,
    ),
    Param(
        "retention",
        "Хранение снапшотов",
        "dict",
        {"keep_days": 90, "keep_daily": True},
        "90 дней все снапшоты, один в сутки — бессрочно",
        in_workbook=False,
    ),
    Param(
        "jump_threshold",
        "Резкий скачок источника, доля",
        "float",
        0.4,
        "Изменение суммы к прошлому снапшоту, после которого — предупреждение",
        in_workbook=False,
    ),
    Param(
        "stuck_request_days",
        "Зависшие заявки, дней",
        "int",
        14,
        "Этап «Заявка» старше — предупреждение",
        in_workbook=False,
    ),
    Param(
        "export_templates",
        "Шаблоны выгрузок",
        "dict",
        {
            # колонки — список пар [поле, заголовок]: jsonb не хранит порядок ключей словаря
            "wb_fbs": {"sheet": "Остатки", "columns": [["barcode", "Баркод"], ["qty", "Количество"]]},
            "ozon_fbs": {
                "sheet": "Остатки",
                "columns": [["warehouse", "Склад"], ["article", "Артикул"], ["qty", "Количество"]],
            },
            "ym_fbs": {"sheet": "Остатки", "columns": [["article", "Ваш SKU"], ["qty", "Доступное количество"]]},
            "replenishment": {
                "columns": [
                    ["platform", "Площадка"],
                    ["channel", "Канал"],
                    ["location", "Локация"],
                    ["article", "Артикул"],
                    ["name", "Наименование"],
                    ["qty", "Кол-во, шт"],
                    ["pack_qty", "Кратность"],
                    ["boxes", "Коробов"],
                    ["comment", "Комментарий"],
                ]
            },
        },
        "Листы и заголовки файлов для кабинетов и заявок: поля фиксированы, заголовки и порядок — любые (Ф5)",
        in_workbook=False,
    ),
]
PARAMS_BY_KEY = {p.key: p for p in PARAMS}
PARAMS_BY_LABEL = {p.label: p for p in PARAMS}


def coerce(p: Param, value: Any) -> Any:
    """Значение из книги / API → хранимый вид (jsonb)."""
    if value is None:
        return None
    match p.kind:
        case "date":
            if isinstance(value, dt.datetime | dt.date):
                return value.strftime("%Y-%m-01")
            return dt.date.fromisoformat(str(value)[:10]).replace(day=1).isoformat()
        case "float":
            return float(str(value).replace(",", ".")) if isinstance(value, str) else float(value)
        case "int":
            return int(float(str(value).replace(",", ".")))
        case "bool":
            return value if isinstance(value, bool) else str(value).strip() == "Да"
        case "dict":
            return dict(value)
        case _:
            return str(value)


def defaults() -> dict[str, Any]:
    return {p.key: p.initial for p in PARAMS}


def calc_settings(values: dict[str, Any]) -> CalcSettings:
    v = defaults() | {k: x for k, x in values.items() if x is not None}
    return CalcSettings(
        plan_month=dt.date.fromisoformat(str(v["plan_month"])[:10]).replace(day=1),
        min_demand_per_day=float(v["min_demand_per_day"]),
        pack_round_threshold=float(v["pack_round_threshold"]),
        soh_in_cs_resource=bool(v["soh_in_cs_resource"]),
        channel_shares_from_db=bool(v["channel_shares_from_db"]),
        min_orders_for_sku_share=float(v["min_orders_for_sku_share"]),
        fbs_default_risk_dos=float(v["fbs_default_risk_dos"]),
        fbs_cover_first=bool(v["fbs_cover_first"]),
        clip_negative_stock=bool(v["clip_negative_stock"]),
    )
