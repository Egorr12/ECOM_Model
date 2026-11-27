"""Общие типы коннекторов: результат загрузки источника и приведение к стандартной строке остатка."""

from __future__ import annotations

import datetime as dt
import hashlib
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import pandas as pd

from app.calc.normalize import norm_article, norm_text, to_number

STOCK_RAW_COLUMNS = [
    "platform",
    "channel",
    "location_src",
    "warehouse_src",
    "article",
    "indicator",
    "qty",
    "physical",
    "source",
    "loaded_at",
]
SUPPLY_RAW_COLUMNS = [
    "platform",
    "supply_no",
    "status_src",
    "location",
    "warehouse",
    "planned_date",
    "article",
    "qty",
    "remaining",
    "loaded_at",
]

SourceKind = Literal[
    "stock", "supply", "sku_ref", "sku_status", "sku_logistics", "sku_fact", "sku_production", "orders_share"
]


class SourceStatus(StrEnum):
    ok = "ok"
    no_data = "no_data"
    stale = "stale"
    error = "error"


class SourceError(Exception):
    """Источник не прочитан: файла нет, нет нужных колонок, ошибка API. Текст — для «Контроля»."""


class SourceNoData(SourceError):
    """Источник прочитан, но строк нет (пусто ≠ 0: показываем как «Нет данных»)."""


@dataclass(frozen=True)
class FileInfo:
    name: str
    size: int
    mtime: dt.datetime
    sha256: str

    @classmethod
    def of(cls, path: Path, tz: str = "Europe/Moscow") -> FileInfo:
        """Время изменения — в часовом поясе приложения (APP_TZ), как и время снапшота."""
        st = path.stat()
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        mtime = dt.datetime.fromtimestamp(st.st_mtime, ZoneInfo(tz)).replace(tzinfo=None, microsecond=0)
        return cls(path.name, st.st_size, mtime, h.hexdigest())


@dataclass
class SourceResult:
    """Результат загрузки одного источника в снапшоте (строка `source_load` + данные)."""

    code: str
    kind: SourceKind
    status: SourceStatus
    frame: pd.DataFrame | None = None
    source_ts: dt.datetime | None = None
    files: list[FileInfo] = field(default_factory=list)
    error_text: str | None = None
    duration_ms: int = 0
    copied_from_snapshot: int | None = None  # частичное обновление: данные взяты из прошлого снапшота

    @property
    def rows(self) -> int:
        return 0 if self.frame is None else len(self.frame)

    @property
    def qty_sum(self) -> float:
        if self.frame is None or self.frame.empty:
            return 0.0
        col = {"stock": "qty", "supply": "remaining"}.get(self.kind)
        return float(self.frame[col].sum()) if col else 0.0

    @property
    def usable(self) -> bool:
        """Данные источника идут в расчёт (устаревшие — тоже, но с пометкой и блокировкой выгрузок)."""
        return self.status in (SourceStatus.ok, SourceStatus.stale) and self.frame is not None


def to_stock_rows(
    df: pd.DataFrame,
    *,
    platform: str,
    channel: str,
    source: str,
    physical: bool,
    article: str,
    indicators: list[tuple[str, str]],
    loaded_at: dt.datetime,
    location: str | None = None,
    warehouse: str | None = None,
    location_fixed: str | None = None,
    warehouse_fixed: str | None = None,
) -> pd.DataFrame:
    """Аналог fnСток: таблица источника → стандартные строки остатка (без пустых артикулов и нулей)."""
    art = norm_article(df[article])
    loc = (
        pd.Series(location_fixed, index=df.index, dtype="string")
        if location_fixed is not None
        else (norm_text(df[location]) if location else pd.Series(pd.NA, index=df.index, dtype="string"))
    )
    wh = (
        pd.Series(warehouse_fixed, index=df.index, dtype="string")
        if warehouse_fixed is not None
        else (norm_text(df[warehouse]) if warehouse else pd.Series(pd.NA, index=df.index, dtype="string"))
    )
    parts = [
        pd.DataFrame(
            {
                "location_src": loc,
                "warehouse_src": wh,
                "article": art,
                "indicator": ind,
                "qty": to_number(df[col]) if col in df.columns else 0.0,
            }
        )
        for ind, col in indicators
    ]
    out = pd.concat(parts, ignore_index=True)
    out = out[out["article"].notna() & (out["qty"] != 0)].reset_index(drop=True)
    out.insert(0, "platform", platform)
    out.insert(1, "channel", channel)
    out["physical"] = physical
    out["source"] = source
    out["loaded_at"] = pd.Timestamp(loaded_at)
    return out[STOCK_RAW_COLUMNS]
