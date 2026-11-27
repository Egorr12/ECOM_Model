"""Собрать папку-образец источников среза 26.11.2026 из книги с копиями источников (PQ-книга).

Данные — настоящие (лист за листом из книги, где они лежат после загрузки в Excel).
Раскладка файлов (имена, листы, служебные строки над шапкой, разделитель и формат чисел CSV)
восстановлена по M-коду `docs/ECOM_Monitor_PowerQuery.m` и листу «Инструкция»; её нужно сверить
с настоящими файлами на сервере (см. docs/open_questions.md, Э2-1).

Результат — tests/fixtures/sources_2026-11-26/:
  mp_exports/   ≈ L:\\выгрузки_запасы и поставки
  exports_1c/   ≈ L:\\выгрузки 1с
  ff_exports/   ≈ P:\\…\\выгрузки_запасы и поставки
  ref/          ≈ папка справочника
  recorded/     записанные ответы API и БД (Ozon, ЯМ, wb.stock) в виде таблиц

Запуск: uv run python scripts/build_source_samples.py tests/fixtures/source/ECOM_sources_PQ_2026-11-26.xlsx
"""

from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd
from openpyxl.utils import range_boundaries

BACKEND = Path(__file__).resolve().parent.parent
OUT = BACKEND / "tests" / "fixtures" / "sources_2026-11-26"


def read_tables(path: Path) -> dict[str, list[list[Any]]]:
    wb = openpyxl.load_workbook(path, data_only=True)
    out: dict[str, list[list[Any]]] = {}
    for ws in wb.worksheets:
        for name in ws.tables:
            c1, r1, c2, r2 = range_boundaries(ws.tables[name].ref)
            out[name] = [[ws.cell(r, c).value for c in range(c1, c2 + 1)] for r in range(r1, r2 + 1)]
    return out


def write_xlsx(path: Path, sheet: str, rows: list[list[Any]], above: list[list[Any]] | None = None) -> None:
    """Файл с одним листом; `above` — служебные строки над шапкой (как в выгрузках 1С и кабинетов)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    for r in [*(above or []), *rows]:
        ws.append(r)
    wb.save(path)


def _ru(v: Any) -> str:
    """Число в формате выгрузок 1С: «1 234,000»; пусто → пустая строка."""
    if v is None or v == "":
        return ""
    if isinstance(v, int | float):
        s = f"{float(v):,.3f}".replace(",", " ").replace(".", ",")
        return s
    return str(v)


def write_csv_1c(path: Path, rows: list[list[Any]], numeric: set[str]) -> None:
    """CSV 1С: разделитель «;», UTF-8 с BOM, без кавычек (QuoteStyle.None в M-коде), числа «1 234,000»."""
    path.parent.mkdir(parents=True, exist_ok=True)
    header = [str(h) for h in rows[0]]

    def cell(h: str, v: Any) -> str:
        return _ru(v) if h in numeric else ("" if v is None else str(v).replace(";", ","))

    with path.open("w", encoding="utf-8-sig", newline="") as f:
        f.write(";".join(header) + "\r\n")
        for r in rows[1:]:
            f.write(";".join(cell(h, v) for h, v in zip(header, r, strict=True)) + "\r\n")


def frame(rows: list[list[Any]]) -> pd.DataFrame:
    return pd.DataFrame(rows[1:], columns=[str(h) for h in rows[0]])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("workbook", type=Path)
    args = ap.parse_args()
    t = read_tables(args.workbook)
    stamp = dt.datetime(2026, 11, 26, 16, 17)

    mp, c1, ff, ref, rec = (OUT / d for d in ["mp_exports", "exports_1c", "ff_exports", "ref", "recorded"])

    # ---------- ФФ (P:) ----------
    write_xlsx(ff / "Остатки_ФФ_Казань.xlsx", "Остатки", t["Остатки_ФФ_Казань"])
    write_xlsx(ff / "Остатки_ФФ_Питер.xlsx", "Worksheet", t["Остатки_ФФ_Питер"])
    write_xlsx(ff / "Остатки_ФФ_Краснодар.xlsx", "Остатки", t["Остатки_ФФ_Краснодар"])
    ekb = t["Остатки_ФФ_Екатеринбург"]  # в WMS24 артикул в колонке «Артикул» (берутся последние 7 символов)
    write_xlsx(ff / "Остатки_ФФ_Екатеринбург.xlsx", "Sheet1", [["Артикул", *ekb[0][1:]], *ekb[1:]])

    # ---------- выгрузки МП (L:) ----------
    write_xlsx(mp / "WB_stock_FBS.xlsx", "Sheet1", t["WB_FBS"])
    rb = t["tblWBRBStock"]
    rb_rows = [r for r in rb if any(v is not None for v in r)]
    total = sum(r[1] or 0 for r in rb_rows[1:])
    write_xlsx(mp / "ВБ_сток_FBO.xlsx", "Sheet1", [*rb_rows, ["Общий итог", total]], above=[["Остатки WB РБ"]])
    soh = t["Склад_Отв_хранение"]
    soh_total = sum(r[1] or 0 for r in soh[1:] if str(r[0]).startswith("M"))
    write_xlsx(
        mp / "Склад_Отв_хранение.xlsx",
        "Лист1",
        [soh[0], ["Склад ответственного хранения", soh_total], *soh[1:]],
        above=[["Товары на складах"], ["Период: 01.11.2026 - 26.11.2026"], []],
    )
    write_xlsx(mp / "Статусы_1С.xlsx", "Лист1", t["Статусы_1С"])
    write_xlsx(
        mp / "Логистические параметры_1С.xlsx",
        "Лист1",
        t["Логистические_параметры_2"],
        above=[["Отчет менеджера по логистике V2"], [], ["Отбор: Готовая продукция"], []],
    )
    write_xlsx(mp / "Среднедневные продажи_МП.xlsx", "среднедневные продажи", t["среднедневные_продажи_МП"])
    write_xlsx(mp / "Оз_ Товары в поставках.xlsx", "Chart data", t["Ozon_поставки"])
    write_xlsx(mp / "ВБ_ Товары в поставках.xlsx", "Chart data", t["Wb_поставки"])

    # ---------- выгрузки 1С (L:) ----------
    dmd = t["Сток_ДМД"]
    write_csv_1c(c1 / "Отчет по обеспечению.csv", dmd, numeric={str(h) for h in dmd[0][2:]})
    write_csv_1c(c1 / "Отчет по сборке.csv", t["Отчет_по_сборке"], numeric={"Количество"})
    write_csv_1c(c1 / "Остатки по заказам на производство.csv", t["Заказы_на_производство"], {"КоличествоОстаток"})

    # ---------- справочник ----------
    write_xlsx(
        ref / "Справочник Артикулы МП.xlsx", "Артикулы МП", t["Артикулы_МП"], above=[["Справочник артикулов МП"]]
    )

    # ---------- записанные ответы API и БД ----------
    rec.mkdir(parents=True, exist_ok=True)
    oz = frame(t["Ozon_FBO_stock"])
    pd.DataFrame(
        {
            "offer_id": oz["Артикул"],
            "warehouse_name": oz["Склад Ozon"],
            "cluster_name": oz["Кластер"],
            "available_stock_count": oz["Доступный остаток"],
            "requested_stock_count": oz["В заявках на поставку"],
            "transit_stock_count": oz["В поставках в пути"],
        }
    ).to_parquet(rec / "ozon_fbo.parquet", index=False)
    ofbs = frame(t["Ozon_FBS"])
    pd.DataFrame(
        {"offer_id": ofbs["Артикул"], "warehouse_name": ofbs["Склад"], "free_stock": ofbs["Свободный остаток"]}
    ).to_parquet(rec / "ozon_fbs.parquet", index=False)
    yfby = frame(t["YM_FBY_stock"])
    pd.DataFrame(
        {"offerId": yfby["Артикул"], "warehouse": yfby["Название склада"], "count": yfby["Доступный остаток"]}
    ).to_parquet(rec / "ym_fby.parquet", index=False)
    yfbs = frame(t["YM_FBS"])
    pd.DataFrame({"offerId": yfbs["Артикул"], "count": yfbs["Доступный остаток"]}).to_parquet(
        rec / "ym_fbs.parquet", index=False
    )
    wb = frame(t["WB_stock_FBO"])
    agg = wb.groupby(["article_seller", "warehouse_name"], as_index=False, dropna=False)["quantity"].sum()
    agg[agg["quantity"] != 0].to_parquet(rec / "wb_fbo.parquet", index=False)  # как HAVING SUM(quantity) <> 0 в Б1
    ys = frame(t["YM_поставки"])
    pd.DataFrame(
        {
            "marketplaceRequestId": ys["marketplaceRequestId"].astype(str),
            "status_group": ys["Статус поставки"],
            "warehouse": ys["Конечный склад"],
            "requested_date": pd.to_datetime(ys["Плановая дата поставки"]),
            "offerId": ys["Артикул"],
            "planCount": pd.to_numeric(ys["Количество план"]).fillna(0),
            "factCount": pd.to_numeric(ys["Количество принято"]).fillna(0),
        }
    ).to_parquet(rec / "ym_supplies.parquet", index=False)
    (rec / "loaded_at.txt").write_text(stamp.isoformat() + "\n")
    print(f"Готово: {OUT}")


if __name__ == "__main__":
    main()
