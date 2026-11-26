"""Извлечь эталонный снапшот из ECOM_Монитор.xlsx в parquet (`make fixtures`).

Входы расчёта  → tests/fixtures/snapshot_<дата>/
Ожидаемые выходы → tests/expected/snapshot_<дата>/

Имена колонок сохраняются как в книге (по-русски): сверка с Excel идёт 1:1.
Типы колонок: числовая (все непустые значения — числа) → float64; дата-время → datetime64;
иначе → строка. Приведённые к строке колонки со смешанными типами перечисляются в manifest.json.

Запуск: uv run python scripts/extract_fixtures.py <книга.xlsx> [--date 2026-11-26]
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import numbers
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd
from openpyxl.utils import range_boundaries

BACKEND = Path(__file__).resolve().parent.parent

# имя таблицы Excel → (каталог, имя файла, назначение)
INPUTS: dict[str, tuple[str, str]] = {
    "и_Остатки": ("stock_raw", "Стандартные строки остатка (лист и_Остатки)"),
    "и_Поставки": ("supply_raw", "Реестр поставок (лист д_Поставки, таблица и_Поставки)"),
    "и_SKU": ("sku", "Справочник SKU (лист и_SKU)"),
    "и_ДолиКаналов": ("channel_orders_db", "Заказы по каналам из БД (пусто: «Доли каналов из БД» = Нет)"),
    "tblСпрос": ("plan", "План продаж (лист Спрос)"),
    "tblНормативы": ("ref_norm", "Нормативы DOS"),
    "tblДолиКаналов": ("ref_channel_share", "Доли каналов"),
    "tblДолиЛокаций": ("ref_location_share", "Доли локаций"),
    "tblСклады": ("ref_warehouse", "Склад источника → локация"),
    "tblКлиенты": ("ref_client", "Клиенты 1С"),
    "tblКластеры": ("ref_cluster_alias", "Алиасы кластеров"),
    "tblСтатусы": ("ref_supply_status", "Статусы поставок → этап"),
    "tblРешения_FBS": ("decisions_fbs", "Решения FBS (лист Решения) — вход для этапа 6"),
    "tblРешения_Пополнение": ("decisions_replenishment", "Решения по пополнению — вход для этапа 6"),
}
EXPECTED: dict[str, tuple[str, str]] = {
    "Сток": ("stock", "д_Сток (запрос «2 Сток»)"),
    "Расчёт": ("calc_row", "д_Расчёт (запрос «3 Расчёт»)"),
    "ЦС_баланс": ("cs_balance", "д_ЦС (запрос «4 ЦС баланс»)"),
    "FBS": ("fbs_row", "д_FBS (запрос «4 FBS»)"),
    "Контроль": ("control", "Контроль (запрос «5 Контроль»)"),
    "Проверка_решений": ("decisions_check", "Проверка решений (запрос «5 Проверка решений»)"),
    "Выгр_WB_FBS": ("export_wb_fbs", "Выгрузка WB FBS"),
    "Выгр_Ozon_FBS": ("export_ozon_fbs", "Выгрузка Ozon FBS"),
    "Выгр_YM_FBS": ("export_ym_fbs", "Выгрузка ЯМ FBS"),
    "Выгр_Заявка": ("export_replenishment", "Заявка на пополнение"),
}
PARAMS_TABLE = "tblПараметры"


def read_tables(path: Path) -> dict[str, list[list[Any]]]:
    wb = openpyxl.load_workbook(path, data_only=True)
    out: dict[str, list[list[Any]]] = {}
    for ws in wb.worksheets:
        for name in ws.tables:
            c1, r1, c2, r2 = range_boundaries(ws.tables[name].ref)
            out[name] = [[ws.cell(r, c).value for c in range(c1, c2 + 1)] for r in range(r1, r2 + 1)]
    return out


def _is_num(v: Any) -> bool:
    return isinstance(v, numbers.Number) and not isinstance(v, bool)


def _to_text(v: Any) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, dt.datetime):
        return v.isoformat()
    return str(v)


def to_frame(rows: list[list[Any]]) -> tuple[pd.DataFrame, dict[str, str]]:
    header = [str(h) for h in rows[0]]
    body = [r for r in rows[1:] if any(v is not None for v in r)]  # пустая строка-заглушка таблицы
    cols: dict[str, pd.Series] = {}
    coerced: dict[str, str] = {}
    for i, name in enumerate(header):
        values = [r[i] for r in body]
        present = [v for v in values if v is not None]
        if present and all(_is_num(v) for v in present):
            cols[name] = pd.Series(values, dtype="float64")
        elif present and all(isinstance(v, dt.datetime) for v in present):
            cols[name] = pd.to_datetime(pd.Series(values, dtype="object"))
        else:
            kinds = sorted({type(v).__name__ for v in present})
            if len(kinds) > 1:
                coerced[name] = "+".join(kinds)
            cols[name] = pd.Series([None if v is None else _to_text(v) for v in values], dtype="string")
    return pd.DataFrame(cols, columns=header), coerced


def params_json(rows: list[list[Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for name, value, comment in rows[1:]:
        if name is None:
            continue
        if isinstance(value, dt.datetime):
            value = value.date().isoformat() if value.time() == dt.time() else value.isoformat()
        out[str(name).strip()] = {"value": value, "comment": comment}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("workbook", type=Path)
    ap.add_argument("--date", default="2026-11-26")
    args = ap.parse_args()

    tables = read_tables(args.workbook)
    snap = f"snapshot_{args.date}"
    targets = {
        "inputs": (BACKEND / "tests" / "fixtures" / snap, INPUTS),
        "expected": (BACKEND / "tests" / "expected" / snap, EXPECTED),
    }
    for kind, (folder, mapping) in targets.items():
        folder.mkdir(parents=True, exist_ok=True)
        manifest: dict[str, Any] = {
            "source_workbook": args.workbook.name,
            "source_sha256": hashlib.sha256(args.workbook.read_bytes()).hexdigest(),
            "snapshot_date": args.date,
            "files": {},
        }
        for table, (stem, purpose) in mapping.items():
            if table not in tables:
                raise SystemExit(f"В книге нет таблицы {table}")
            df, coerced = to_frame(tables[table])
            df.to_parquet(folder / f"{stem}.parquet", index=False)
            manifest["files"][f"{stem}.parquet"] = {
                "excel_table": table,
                "purpose": purpose,
                "rows": len(df),
                "columns": list(df.columns),
                "coerced_to_text": coerced,
            }
            print(f"{kind:8} {table:24} → {stem}.parquet  rows={len(df)}")
        if kind == "inputs":
            params = params_json(tables[PARAMS_TABLE])
            (folder / "params.json").write_text(json.dumps(params, ensure_ascii=False, indent=2) + "\n")
            manifest["files"]["params.json"] = {"excel_table": PARAMS_TABLE, "rows": len(params)}
        (folder / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
