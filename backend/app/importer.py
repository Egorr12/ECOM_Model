"""`cli import-excel ECOM_Монитор.xlsx`: первичное наполнение параметров, справочников и плана из книги.

Читаются таблицы tblПараметры, tblНормативы, tblДолиКаналов, tblДолиЛокаций, tblСклады, tblКлиенты,
tblКластеры, tblСтатусы и tblСпрос. Справочники заменяются целиком, параметры — обновляются,
план — новой активной версией. Всё пишется в audit_log.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd
from openpyxl.utils import range_boundaries
from sqlalchemy import Connection, insert, update

from app.calc.normalize import norm_article, norm_platform
from app.calc.snapshot_io import plan_long, refs_from_book, setting_values_from_params
from app.db import models as m
from app.db.store import REF_TABLES, replace_ref, upsert_settings
from app.settings_schema import PARAMS, PARAMS_BY_KEY

BOOK_TABLES = {
    "ref_norm": "tblНормативы",
    "ref_channel_share": "tblДолиКаналов",
    "ref_location_share": "tblДолиЛокаций",
    "ref_warehouse": "tblСклады",
    "ref_client": "tblКлиенты",
    "ref_cluster_alias": "tblКластеры",
    "ref_supply_status": "tblСтатусы",
}


@dataclass
class ImportSummary:
    settings: dict[str, Any] = field(default_factory=dict)
    refs: dict[str, int] = field(default_factory=dict)
    plan_version_id: int | None = None
    plan_rows: int = 0
    plan_months: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def read_workbook_tables(path: Path) -> dict[str, pd.DataFrame]:
    """Все «умные таблицы» книги: имя → DataFrame с шапкой как в книге (пустые строки-заглушки убраны)."""
    if not path.is_file():
        raise FileNotFoundError(f"Нет файла {path}")
    wb = openpyxl.load_workbook(path, data_only=True)
    out: dict[str, pd.DataFrame] = {}
    for ws in wb.worksheets:
        for name in ws.tables:
            c1, r1, c2, r2 = range_boundaries(ws.tables[name].ref)
            rows = [[ws.cell(r, c).value for c in range(c1, c2 + 1)] for r in range(r1, r2 + 1)]
            body = [r for r in rows[1:] if any(v is not None for v in r)]
            out[name] = pd.DataFrame(body, columns=[str(h) for h in rows[0]], dtype="object")
    return out


def plan_lines(plan_wide: pd.DataFrame) -> tuple[pd.DataFrame, list[str], int]:
    """Лист «Спрос» → строки plan_line (площадка и артикул нормализованы), месяцы, число отброшенных строк."""
    long = plan_long(plan_wide)
    platform, article = norm_platform(long["platform_raw"]), norm_article(long["article_raw"])
    ok = platform.notna() & article.notna()
    months = sorted(long["month"].dropna().unique().tolist())
    lines = pd.DataFrame(
        {
            "platform": platform[ok],
            "article": article[ok],
            "month": pd.to_datetime(long.loc[ok, "month"] + "-01").dt.date,
            "qty": long.loc[ok, "qty"],
        }
    )
    dropped_rows = int((~ok).sum() // max(len(months), 1))
    return lines, months, dropped_rows


def save_plan(
    conn: Connection,
    lines: pd.DataFrame,
    months: list[str],
    name: str,
    file_name: str | None,
    user: str | None,
    activate: bool = True,
) -> int:
    if activate:
        conn.execute(update(m.PlanVersion).values(is_active=False))
    vid = conn.execute(
        insert(m.PlanVersion)
        .values(name=name, file_name=file_name, uploaded_by=user, is_active=activate, months=months)
        .returning(m.PlanVersion.id)
    ).scalar_one()
    records = [{"version_id": vid, **{str(k): v for k, v in r.items()}} for r in lines.to_dict("records")]
    if records:
        conn.execute(insert(m.PlanLine), records)
    return int(vid)


def audit(
    conn: Connection,
    user: str | None,
    action: str,
    entity: str,
    entity_id: str | None = None,
    before: Any = None,
    after: Any = None,
) -> None:
    conn.execute(
        insert(m.AuditLog).values(
            user=user, action=action, entity=entity, entity_id=entity_id, before=before, after=after
        )
    )


def import_excel(conn: Connection, path: Path, user: str | None = None) -> ImportSummary:
    tables = read_workbook_tables(path)
    summary = ImportSummary()
    missing = [t for t in ["tblПараметры", "tblСпрос", *BOOK_TABLES.values()] if t not in tables]
    if missing:
        raise ValueError(f"В книге нет таблиц: {', '.join(missing)}")

    # параметры: из книги + начальные значения тех, которых в книге нет
    p = tables["tblПараметры"]
    from_book = setting_values_from_params(dict(zip(p["Параметр"].astype(str), p["Значение"], strict=True)))
    values = {q.key: q.initial for q in PARAMS if not q.in_workbook} | from_book
    upsert_settings(conn, values, {k: PARAMS_BY_KEY[k].comment for k in values}, user)
    summary.settings = values

    # справочники
    def read(stem: str) -> pd.DataFrame:
        if stem == "channel_orders_db":
            return pd.DataFrame(columns=["Площадка", "Артикул", "Склад", "Шт"])
        return tables[BOOK_TABLES[stem]]

    refs = refs_from_book(read)
    for name in REF_TABLES:
        df = getattr(refs, name)
        replace_ref(conn, name, df)
        summary.refs[name] = len(df)

    # план
    lines, months, dropped = plan_lines(tables["tblСпрос"])
    if dropped:
        summary.warnings.append(f"План: пропущено строк без площадки/артикула — {dropped}")
    stamp = dt.datetime.now().strftime("%d.%m.%Y %H:%M")
    summary.plan_version_id = save_plan(conn, lines, months, f"Из книги {path.name} ({stamp})", path.name, user)
    summary.plan_rows, summary.plan_months = len(lines), months

    audit(
        conn,
        user,
        "import_excel",
        "workbook",
        path.name,
        after={"refs": summary.refs, "plan_version_id": summary.plan_version_id, "settings": list(values)},
    )
    return summary
