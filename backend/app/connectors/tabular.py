"""Чтение xlsx и CSV-выгрузок с поиском строки шапки по именам колонок.

Шапку ищем по обязательным колонкам, а не по фиксированному сдвигу: так одинаково читаются и
выгрузки со служебными строками сверху (1С, кабинеты), и файлы без них.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd

from app.connectors.base import SourceError

HEADER_SCAN_ROWS = 30
Required = Sequence[str | Sequence[str]]  # колонка или список допустимых имён


def _norm(v: Any) -> str:
    return "" if v is None else str(v).strip()


def _matches(header: list[str], req: str | Sequence[str]) -> str | None:
    """Имя найденной колонки (по точному имени после trim или по префиксу «имя…»)."""
    options = [req] if isinstance(req, str) else list(req)
    for opt in options:
        if opt.endswith("…"):
            hit = next((h for h in header if h.startswith(opt[:-1])), None)
        else:
            hit = opt if opt in header else None
        if hit:
            return hit
    return None


def _frame_from_rows(rows: list[list[Any]], required: Required, where: str) -> tuple[pd.DataFrame, list[str]]:
    best: list[str | None] = [None] * len(required)
    for i, row in enumerate(rows[:HEADER_SCAN_ROWS]):
        header = [_norm(v) for v in row]
        found = [_matches(header, r) for r in required]
        if sum(map(bool, found)) > sum(map(bool, best)):
            best = found
        if all(found):
            seen: dict[str, int] = {}
            cols = []
            for j, h in enumerate(header):
                name = h or f"Column{j + 1}"
                if name in seen:
                    seen[name] += 1
                    name = f"{name}.{seen[name]}"
                else:
                    seen[name] = 0
                cols.append(name)
            body = [list(r) + [None] * (len(cols) - len(r)) for r in rows[i + 1 :]]
            df = pd.DataFrame([r[: len(cols)] for r in body], columns=cols, dtype="object")
            return df, [str(f) for f in found]
    missing = [r if isinstance(r, str) else " / ".join(r) for r, hit in zip(required, best, strict=True) if not hit]
    raise SourceError(f"{where}: не найдены колонки {', '.join(missing)} в первых {HEADER_SCAN_ROWS} строках")


def read_xlsx(path: Path, sheet: str | None, required: Required) -> tuple[pd.DataFrame, list[str]]:
    """Лист `sheet` (если нет — первый лист, как в fnФайлExcel). Возвращает таблицу и имена найденных колонок."""
    if not path.is_file():
        raise SourceError(f"Файл не найден: {path.name}")
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as e:  # повреждённый файл, не xlsx
        raise SourceError(f"{path.name}: не удалось открыть как Excel ({e.__class__.__name__})") from e
    try:
        ws = wb[sheet] if sheet and sheet in wb.sheetnames else wb.worksheets[0]
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()
    return _frame_from_rows(rows, required, path.name)


def read_csv_1c(path: Path, required: Required) -> tuple[pd.DataFrame, list[str]]:
    """CSV 1С: «;», UTF-8 (с BOM или без), кавычки не обрабатываются (QuoteStyle.None)."""
    if not path.is_file():
        raise SourceError(f"Файл не найден: {path.name}")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as e:
        raise SourceError(f"{path.name}: файл не в кодировке UTF-8") from e
    rows: list[list[Any]] = [[c if c != "" else None for c in line.split(";")] for line in text.splitlines()]
    return _frame_from_rows(rows, required, path.name)
