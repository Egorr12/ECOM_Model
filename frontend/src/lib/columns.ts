import type { Col } from "../components/DataTable";

// Колонки как в книге (д_Расчёт, д_Сток, д_FBS, д_ЦС, д_Поставки); фильтры — ровно те, что принимает сервер.

export const CALC_FILTERS = ["platform", "channel", "location", "article", "status", "action", "abc", "product_category", "cat_mp", "status_1c", "cs_limited"] as const;
export const STOCK_FILTERS = ["platform", "channel", "location", "warehouse", "article", "indicator", "physical", "source", "abc", "status_1c"] as const;
export const FBS_FILTERS = ["platform", "article", "signal", "needs_cover", "abc", "status_1c", "cat_mp"] as const;
export const CS_FILTERS = ["article", "cs_status", "status_1c"] as const;
export const SUPPLY_FILTERS = ["platform", "stage", "status_src", "location", "warehouse", "supply_no", "article"] as const;

export const CALC_COLUMNS: Col[] = [
  { key: "platform", title: "Площадка", width: 80 },
  { key: "channel", title: "Канал", width: 64 },
  { key: "location", title: "Локация", width: 170 },
  { key: "article", title: "Артикул", width: 100 },
  { key: "name", title: "Наименование", width: 260 },
  { key: "abc", title: "ABC", width: 70 },
  { key: "status_1c", title: "Статус 1С", width: 150, hidden: true },
  { key: "cat_mp", title: "Категория МП", width: 120, hidden: true },
  { key: "product_category", title: "Категория товара", width: 140, hidden: true },
  { key: "available", title: "Доступно", kind: "int", agg: true, width: 90 },
  { key: "in_transit", title: "В пути", kind: "int", agg: true, width: 80 },
  { key: "requested", title: "Заявки", kind: "int", agg: true, width: 80 },
  { key: "to_ship", title: "К отгрузке", kind: "int", agg: true, width: 90 },
  { key: "stock_with_inbound", title: "Запас с поступл.", kind: "int", agg: true, width: 100 },
  { key: "demand_day", title: "Спрос/день", kind: "num", agg: true, width: 90 },
  { key: "fact_day", title: "Факт/день", kind: "num", agg: true, width: 85 },
  { key: "dos_now", title: "DOS тек", kind: "dos", agg: true, width: 75 },
  { key: "dos_inbound", title: "DOS с пост.", kind: "dos", agg: true, width: 85 },
  { key: "dos_target", title: "Цель DOS", kind: "dos", agg: true, width: 75 },
  { key: "status", title: "Статус", kind: "status", width: 130 },
  { key: "action", title: "Действие", width: 150 },
  { key: "need_rounded", title: "Потребность", kind: "int", agg: true, width: 100 },
  { key: "can_from_cs", title: "Можно с ЦС", kind: "int", agg: true, width: 95 },
  { key: "boxes_need", title: "Коробов (потребность)", kind: "int", agg: true, width: 100, hidden: true },
  { key: "boxes_can", title: "Коробов (можно с ЦС)", kind: "int", agg: true, width: 100, hidden: true },
  { key: "cs_limited", title: "Огр. ЦС", kind: "bool", agg: false, width: 70 },
  { key: "pack_qty", title: "Кратность", kind: "int", width: 80, hidden: true },
];

export const CALC_GROUPS = [
  { value: "article", label: "Артикул (сквозно по сети)" },
  { value: "platform", label: "Площадка" },
  { value: "channel", label: "Канал" },
  { value: "location", label: "Локация" },
  { value: "status", label: "Статус" },
  { value: "action", label: "Действие" },
  { value: "abc", label: "ABC" },
  { value: "product_category", label: "Категория товара" },
  { value: "cat_mp", label: "Категория МП" },
  { value: "status_1c", label: "Статус 1С" },
];

export const STOCK_COLUMNS: Col[] = [
  { key: "platform", title: "Площадка", width: 80 },
  { key: "channel", title: "Канал", width: 110 },
  { key: "location", title: "Локация", width: 170 },
  { key: "warehouse", title: "Склад", width: 200 },
  { key: "article", title: "Артикул", width: 100 },
  { key: "name", title: "Наименование", width: 240 },
  { key: "indicator", title: "Показатель", width: 130 },
  { key: "qty", title: "Количество", kind: "int", agg: true, width: 100 },
  { key: "source", title: "Источник", width: 220 },
];

export const FBS_COLUMNS: Col[] = [
  { key: "platform", title: "Площадка", width: 80 },
  { key: "article", title: "Артикул", width: 100 },
  { key: "name", title: "Наименование", width: 240 },
  { key: "abc", title: "ABC", width: 60 },
  { key: "status_1c", title: "Статус 1С", width: 140 },
  { key: "fbs_dmd", title: "FBS с ЦС", kind: "int", agg: true, width: 80 },
  { key: "fbs_ff", title: "FBS с ФФ", kind: "int", agg: true, width: 80 },
  { key: "cs_free", title: "ЦС свободно", kind: "int", width: 90 },
  { key: "demand_day", title: "Спрос/день", kind: "num", agg: true, width: 85 },
  { key: "fact_day", title: "Факт/день", kind: "num", agg: true, width: 80 },
  { key: "dos_main", title: "DOS FBO", kind: "dos", agg: true, width: 75 },
  { key: "dos_ff", title: "DOS ФФ", kind: "dos", agg: true, width: 75 },
  { key: "needs_cover", title: "Подстраховка", kind: "bool", width: 95 },
  { key: "ref_7d", title: "Справочно 7 дн", kind: "int", agg: true, width: 90 },
  { key: "signal", title: "Сигнал", kind: "signal", width: 200 },
];

export const CS_COLUMNS: Col[] = [
  { key: "article", title: "Артикул", width: 100 },
  { key: "name", title: "Наименование", width: 240 },
  { key: "status_1c", title: "Статус 1С", width: 140 },
  { key: "cs_free", title: "ЦС свободно", kind: "int", agg: true, width: 90 },
  { key: "soh", title: "СОХ", kind: "int", agg: true, width: 70 },
  { key: "in_production", title: "В производстве", kind: "int", agg: true, width: 100 },
  { key: "fbs_dmd_ozon", title: "FBS Ozon", kind: "int", agg: true, width: 80 },
  { key: "fbs_dmd_wb", title: "FBS WB", kind: "int", agg: true, width: 75 },
  { key: "fbs_dmd_ym", title: "FBS ЯМ", kind: "int", agg: true, width: 75 },
  { key: "need_ozon", title: "Потр. Ozon", kind: "int", agg: true, width: 85 },
  { key: "need_wb", title: "Потр. WB", kind: "int", agg: true, width: 80 },
  { key: "need_ym", title: "Потр. ЯМ", kind: "int", agg: true, width: 80 },
  { key: "need_ff", title: "Потр. ФФ", kind: "int", agg: true, width: 80 },
  { key: "need_total", title: "Потребность", kind: "int", agg: true, width: 95 },
  { key: "cs_deficit", title: "Дефицит ЦС", kind: "int", agg: true, width: 90 },
  { key: "cs_after", title: "Остаток после", kind: "int", agg: true, width: 95 },
  { key: "demand_day_total", title: "Спрос сети/день", kind: "num", agg: true, width: 100 },
  { key: "stock_total", title: "Запас сети + ЦС", kind: "int", agg: true, width: 100 },
  { key: "cs_status", title: "Статус ЦС", kind: "cs_status", width: 150 },
];

export const SUPPLY_COLUMNS: Col[] = [
  { key: "platform", title: "Площадка", width: 80 },
  { key: "supply_no", title: "Номер", width: 130 },
  { key: "status_src", title: "Статус источника", width: 160 },
  { key: "stage", title: "Этап", width: 90 },
  { key: "location", title: "Локация", width: 170 },
  { key: "warehouse", title: "Склад", width: 180 },
  { key: "planned_date", title: "Дата", kind: "date", width: 90 },
  { key: "age_days", title: "Возраст, дн", kind: "int", width: 85 },
  { key: "article", title: "Артикул", width: 100 },
  { key: "name", title: "Наименование", width: 220 },
  { key: "qty", title: "Количество", kind: "int", agg: true, width: 90 },
  { key: "remaining", title: "Осталось принять", kind: "int", agg: true, width: 110 },
];
