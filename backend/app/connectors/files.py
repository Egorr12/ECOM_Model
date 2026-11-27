"""Файловые источники (только чтение). Логика — по запросам «ист …» M-кода."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from app.calc import rules
from app.calc.normalize import norm_article, norm_text, to_number
from app.connectors.base import SUPPLY_RAW_COLUMNS, to_stock_rows
from app.connectors.tabular import read_csv_1c, read_xlsx

Parser = Callable[[Path, dt.datetime], pd.DataFrame]


@dataclass(frozen=True)
class FileSpec:
    file_name: str
    parse: Parser


# ---------------- остатки ----------------


def _ff(
    sheet: str, qty_col: str, location: str, title: str, article_col: str = "Артикул", last7: bool = False
) -> Parser:
    def parse(path: Path, loaded_at: dt.datetime) -> pd.DataFrame:
        df, _ = read_xlsx(path, sheet, [article_col, qty_col])
        if last7:
            # в WMS24 артикул хранится с префиксом владельца: берём последние 7 символов
            df[article_col] = df[article_col].map(lambda v: None if v is None else str(v)[-7:])
        return to_stock_rows(
            df,
            platform=rules.FF,
            channel=rules.CH_FF,
            source=f"Файл: {title}",
            physical=True,
            article=article_col,
            indicators=[(rules.AVAILABLE, qty_col)],
            loaded_at=loaded_at,
            location_fixed=location,
            warehouse_fixed=location,
        )

    return parse


def parse_wb_rb(path: Path, loaded_at: dt.datetime) -> pd.DataFrame:
    art_opts = ["Артикул продавца", "Артикул поставщика", "Артикул"]
    qty_opts = ["Текущий остаток, шт.", "Текущий остаток", "Остаток", "Количество"]
    df, (art, qty) = read_xlsx(path, "Sheet1", [art_opts, qty_opts])
    return to_stock_rows(
        df,
        platform=rules.WB,
        channel=rules.FBO,
        source="Файл: ВБ_сток_FBO (РБ)",
        physical=True,
        article=art,
        indicators=[(rules.AVAILABLE, qty)],
        loaded_at=loaded_at,
        warehouse_fixed="WB РБ",
    )


def parse_wb_fbs(path: Path, loaded_at: dt.datetime) -> pd.DataFrame:
    df, _ = read_xlsx(path, "Sheet1", ["Артикул продавца", "Количество"])
    return to_stock_rows(
        df,
        platform=rules.WB,
        channel=rules.FBS,
        source="Файл: WB_stock_FBS",
        physical=False,
        article="Артикул продавца",
        indicators=[(rules.PUBLISHED_FBS, "Количество")],
        loaded_at=loaded_at,
        warehouse_fixed="Мой склад",
    )


def parse_soh(path: Path, loaded_at: dt.datetime) -> pd.DataFrame:
    # отчёт 1С «Товары на складах»: шапка ниже служебных строк, строки групп «Склад…» исключаются
    df, (art, _) = read_xlsx(path, "Лист1", ["Номенклатура.Артикул…", "Конечный остаток"])
    df = df[~df[art].astype("string").str.contains("Склад", regex=False).fillna(False)]
    return to_stock_rows(
        df,
        platform=rules.CS,
        channel=rules.CH_SOH,
        source="Файл 1С: Склад_Отв_хранение",
        physical=True,
        article=art,
        indicators=[(rules.AVAILABLE, "Конечный остаток")],
        loaded_at=loaded_at,
        location_fixed="СОХ",
        warehouse_fixed="Ответственное хранение",
    )


def parse_cs(path: Path, loaded_at: dt.datetime) -> pd.DataFrame:
    df, _ = read_csv_1c(path, ["Артикул", "Свободно", "Остатки по заказам"])
    return to_stock_rows(
        df,
        platform=rules.CS,
        channel=rules.CH_CS,
        source="Файл 1С: Отчет по обеспечению",
        physical=True,
        article="Артикул",
        indicators=[(rules.AVAILABLE, "Свободно"), (rules.RESERVE, "Остатки по заказам")],
        loaded_at=loaded_at,
        location_fixed="ДМД",
        warehouse_fixed="Домодедово",
    )


def parse_unbooked(path: Path, loaded_at: dt.datetime) -> pd.DataFrame:
    # площадка определяется при нормализации по справочнику клиентов: здесь клиент пишется в «Склад»
    df, _ = read_csv_1c(path, ["Артикул", "Количество", "Клиент"])
    return to_stock_rows(
        df,
        platform=rules.ONEC,
        channel=rules.CH_UNBOOKED,
        source="Файл 1С: Отчет по сборке",
        physical=True,
        article="Артикул",
        indicators=[(rules.TO_SHIP, "Количество")],
        loaded_at=loaded_at,
        location="Кластер источник" if "Кластер источник" in df.columns else None,
        warehouse="Клиент",
    )


# ---------------- поставки ----------------


def _supply_frame(**cols: pd.Series | object) -> pd.DataFrame:
    df = pd.DataFrame(cols)
    df = df[df["article"].notna()] if "article" in df else df
    return df[SUPPLY_RAW_COLUMNS].reset_index(drop=True)


def _date(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, errors="coerce", dayfirst=True).dt.normalize()


def parse_ozon_supplies(path: Path, loaded_at: dt.datetime) -> pd.DataFrame:
    req = [
        "Номер поставки",
        "Статус поставки",
        "Макролокальный кластер размещения",
        "Дата таймслота",
        "Артикул",
        "Кол-во (из отчёта Поставки)",
    ]
    df, _ = read_xlsx(path, "Chart data", req)

    def opt(c: str) -> pd.Series:
        return to_number(df[c]) if c in df.columns else pd.Series(0.0, index=df.index)

    return _supply_frame(
        platform=rules.OZON,
        supply_no=norm_text(df["Номер поставки"]),
        status_src=norm_text(df["Статус поставки"]),
        location=norm_text(df["Макролокальный кластер размещения"]),
        warehouse=pd.Series(pd.NA, index=df.index, dtype="string"),
        planned_date=_date(df["Дата таймслота"]),
        article=norm_article(df["Артикул"]),
        qty=to_number(df["Кол-во (из отчёта Поставки)"]),
        remaining=opt("Кол-во в заявках на поставку (из отчёта Остатки)")
        + opt("Кол-во в поставках в пути (из отчёта Остатки)"),
        loaded_at=pd.Timestamp(loaded_at),
    )


def parse_wb_supplies(path: Path, loaded_at: dt.datetime) -> pd.DataFrame:
    req = [
        "Номер поставки",
        "Статус",
        "Склад",
        "Плановая дата поставки",
        "Артикул",
        "Добавлено в поставку, шт",
        "Поступило в продажу, шт",
    ]
    df, _ = read_xlsx(path, "Chart data", req)
    qty = to_number(df["Добавлено в поставку, шт"])
    return _supply_frame(
        platform=rules.WB,
        supply_no=norm_text(df["Номер поставки"]),
        status_src=norm_text(df["Статус"]),
        location=pd.Series(pd.NA, index=df.index, dtype="string"),
        warehouse=norm_text(df["Склад"]),
        planned_date=_date(df["Плановая дата поставки"]),
        article=norm_article(df["Артикул"]),
        qty=qty,
        remaining=(qty - to_number(df["Поступило в продажу, шт"])).clip(lower=0),
        loaded_at=pd.Timestamp(loaded_at),
    )


# ---------------- справочник SKU ----------------


def _barcode(v: object) -> str | None:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if isinstance(v, int | float):
        return f"{v:.0f}"
    t = str(v).strip()
    return t or None


def parse_sku_ref(path: Path, loaded_at: dt.datetime) -> pd.DataFrame:
    df, _ = read_xlsx(path, "Артикулы МП", ["Артикул МП", "Номенклатура"])

    def col(c: str) -> pd.Series:
        return norm_text(df[c]) if c in df.columns else pd.Series(pd.NA, index=df.index, dtype="string")

    out = pd.DataFrame(
        {
            "article": norm_article(df["Артикул МП"]),
            "name": col("Номенклатура"),
            "brand": col("Бренд"),
            "series": col("Серия"),
            "product_category": col("Категория для сезонности"),
            "type": col("Заведено"),
            "barcode": df["Штрихкод МП правильный"].map(_barcode).astype("string")
            if "Штрихкод МП правильный" in df
            else pd.NA,
            "cat_ozon": col("Категория Озон"),
            "cat_wb": col("Категория ВБ"),
            "cat_ym": col("Категория ЯМ"),
            "abc_ozon": col("ABC Озон").fillna(rules.NO_ABC),
            "abc_wb": col("ABC ВБ").fillna(rules.NO_ABC),
            "abc_ym": col("ABC ЯМ").fillna(rules.NO_ABC),
        }
    )
    return out[out["article"].notna()].drop_duplicates("article").reset_index(drop=True)


def parse_sku_status(path: Path, loaded_at: dt.datetime) -> pd.DataFrame:
    df, _ = read_xlsx(path, "Лист1", ["Артикул", "Свойство", "Значение"])
    d = pd.DataFrame(
        {"article": norm_article(df["Артикул"]), "prop": norm_text(df["Свойство"]), "value": norm_text(df["Значение"])}
    )
    d = d[d["article"].notna() & (d["prop"] == "МК_Статус").fillna(False)]
    return group_statuses(d)


def group_statuses(d: pd.DataFrame) -> pd.DataFrame:
    """Несколько значений МК_Статус по артикулу — через « / » (без повторов, по алфавиту)."""
    g = d.dropna(subset=["value"]).groupby("article")["value"].agg(lambda v: " / ".join(sorted(set(v))))
    out = pd.DataFrame({"article": d["article"].drop_duplicates()}).merge(
        g.rename("status_1c").reset_index(), how="left"
    )
    return out.assign(status_1c=out["status_1c"].astype("string"))


def parse_sku_logistics(path: Path, loaded_at: dt.datetime) -> pd.DataFrame:
    df, (art, _) = read_xlsx(path, "Лист1", ["Артикул", "Количество штук в коробке"])
    box = norm_text(df["Коробка для заказа"]) if "Коробка для заказа" in df.columns else pd.NA
    d = pd.DataFrame(
        {"article": norm_article(df[art]), "box": box, "pack_qty": to_number(df["Количество штук в коробке"])}
    )
    d = d[d["article"].notna()].sort_values(["article", "box"], ascending=[True, False], kind="stable")
    return d.drop_duplicates("article")[["article", "pack_qty"]].reset_index(drop=True)


def parse_sku_fact(path: Path, loaded_at: dt.datetime) -> pd.DataFrame:
    df, _ = read_xlsx(path, "среднедневные продажи", ["Артикул"])

    def opt(c: str) -> pd.Series:
        return to_number(df[c]) if c in df.columns else pd.Series(0.0, index=df.index)

    d = pd.DataFrame(
        {
            "article": norm_article(df["Артикул"]),
            "fact_ozon": opt("Ozon усеченное 10%"),
            "fact_wb": opt("WB усеченное 10%"),
            "fact_ym": opt("YM усеченное 10%"),
        }
    )
    return d[d["article"].notna()].groupby("article", as_index=False, sort=False).sum()


def parse_sku_production(path: Path, loaded_at: dt.datetime) -> pd.DataFrame:
    df, _ = read_csv_1c(path, ["Артикул", "КоличествоОстаток"])
    d = pd.DataFrame({"article": norm_article(df["Артикул"]), "in_production": to_number(df["КоличествоОстаток"])})
    return d[d["article"].notna()].groupby("article", as_index=False, sort=False).sum()
