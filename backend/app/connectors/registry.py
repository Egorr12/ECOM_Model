"""Реестр источников и загрузка одного источника со статусом (строка `source_load`)."""

from __future__ import annotations

import datetime as dt
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import pandas as pd

from app.connectors import files as f
from app.connectors import marketplace as mp
from app.connectors.base import FileInfo, SourceError, SourceKind, SourceResult, SourceStatus
from app.connectors.live import LiveContext, load_live

Group = Literal["file", "api", "db"]
Folder = Literal["mp", "1c", "ff", "ref"]


@dataclass(frozen=True)
class SourceSpec:
    code: str
    kind: SourceKind
    title: str  # для интерфейса и «Контроля»
    group: Group
    folder: Folder | None = None
    file: f.FileSpec | None = None


SOURCES: list[SourceSpec] = [
    # API и БД (живые клиенты — этап 3; в режиме fixtures читаются записанные ответы)
    SourceSpec("OZ_FBO", "stock", "Ozon: остатки FBO", "api"),
    SourceSpec("OZ_FBS", "stock", "Ozon: остатки FBS", "api"),
    SourceSpec("YM_FBY", "stock", "ЯМ: остатки FBY", "api"),
    SourceSpec("YM_FBS", "stock", "ЯМ: остатки FBS", "api"),
    SourceSpec("YM_SUP", "supply", "ЯМ: поставки", "api"),
    SourceSpec("WB_FBO", "stock", "WB: остатки FBO (БД)", "db"),
    SourceSpec("SHARES", "orders_share", "БД: заказы для долей каналов", "db"),
    # файлы выгрузок МП (L:)
    SourceSpec(
        "WB_FBS", "stock", "WB: остатки FBS (файл)", "file", "mp", f.FileSpec("WB_stock_FBS.xlsx", f.parse_wb_fbs)
    ),
    SourceSpec(
        "WB_RB", "stock", "WB: остатки FBO РБ (файл)", "file", "mp", f.FileSpec("ВБ_сток_FBO.xlsx", f.parse_wb_rb)
    ),
    SourceSpec(
        "SOH", "stock", "1С: ответственное хранение", "file", "mp", f.FileSpec("Склад_Отв_хранение.xlsx", f.parse_soh)
    ),
    SourceSpec(
        "WB_SUP",
        "supply",
        "WB: поставки (файл)",
        "file",
        "mp",
        f.FileSpec("ВБ_ Товары в поставках.xlsx", f.parse_wb_supplies),
    ),
    SourceSpec(
        "OZ_SUP",
        "supply",
        "Ozon: поставки (файл)",
        "file",
        "mp",
        f.FileSpec("Оз_ Товары в поставках.xlsx", f.parse_ozon_supplies),
    ),
    SourceSpec(
        "SKU_STATUS", "sku_status", "1С: статусы SKU", "file", "mp", f.FileSpec("Статусы_1С.xlsx", f.parse_sku_status)
    ),
    SourceSpec(
        "SKU_LOGISTICS",
        "sku_logistics",
        "1С: логистические параметры",
        "file",
        "mp",
        f.FileSpec("Логистические параметры_1С.xlsx", f.parse_sku_logistics),
    ),
    SourceSpec(
        "FACT",
        "sku_fact",
        "Среднедневные продажи МП",
        "file",
        "mp",
        f.FileSpec("Среднедневные продажи_МП.xlsx", f.parse_sku_fact),
    ),
    # выгрузки 1С (L:)
    SourceSpec("CS", "stock", "1С: ЦС Домодедово", "file", "1c", f.FileSpec("Отчет по обеспечению.csv", f.parse_cs)),
    SourceSpec(
        "UNBOOKED", "stock", "1С: не забронировано", "file", "1c", f.FileSpec("Отчет по сборке.csv", f.parse_unbooked)
    ),
    SourceSpec(
        "PROD",
        "sku_production",
        "1С: в производстве",
        "file",
        "1c",
        f.FileSpec("Остатки по заказам на производство.csv", f.parse_sku_production),
    ),
    # фулфилменты (P:)
    SourceSpec(
        "FF_KZN",
        "stock",
        "ФФ Казань",
        "file",
        "ff",
        f.FileSpec("Остатки_ФФ_Казань.xlsx", f._ff("Остатки", "Кол-во", "ФФ Казань", "Остатки_ФФ_Казань")),
    ),
    SourceSpec(
        "FF_SPB",
        "stock",
        "ФФ Питер",
        "file",
        "ff",
        f.FileSpec("Остатки_ФФ_Питер.xlsx", f._ff("Worksheet", "Остаток свободный", "ФФ Питер", "Остатки_ФФ_Питер")),
    ),
    SourceSpec(
        "FF_KRD",
        "stock",
        "ФФ Краснодар",
        "file",
        "ff",
        f.FileSpec("Остатки_ФФ_Краснодар.xlsx", f._ff("Остатки", "Свободно", "ФФ Краснодар", "Остатки_ФФ_Краснодар")),
    ),
    SourceSpec(
        "FF_EKB",
        "stock",
        "ФФ Екатеринбург",
        "file",
        "ff",
        f.FileSpec(
            "Остатки_ФФ_Екатеринбург.xlsx",
            f._ff("Sheet1", "Доступный остаток", "ФФ Екатеринбург", "Остатки_ФФ_Екатеринбург", last7=True),
        ),
    ),
    # справочник
    SourceSpec(
        "SKU_REF",
        "sku_ref",
        "Справочник «Артикулы МП»",
        "file",
        "ref",
        f.FileSpec("Справочник Артикулы МП.xlsx", f.parse_sku_ref),
    ),
]
SOURCES_BY_CODE = {s.code: s for s in SOURCES}


@dataclass(frozen=True)
class SourceConfig:
    """Где искать источники и как оценивать свежесть (из .env и таблицы `setting`)."""

    folders: dict[str, Path | None]  # mp, 1c, ff, ref
    fixtures_mode: bool
    recorded_dir: Path | None = None
    recorded_loaded_at: dt.datetime | None = None
    stale_hours: dict[str, float] = field(default_factory=dict)  # код источника → порог «Устарел», ч
    file_names: dict[str, str] = field(default_factory=dict)  # переопределение имён файлов
    file_paths: dict[str, Path] = field(default_factory=dict)  # полный путь (ручная загрузка через интерфейс)
    tz: str = "Europe/Moscow"  # APP_TZ: в нём считаются время файлов и «Устарел»
    live: LiveContext | None = None  # ключи и параметры живых API и КХД
    db_variants: frozenset[str] = frozenset()  # файловые источники, которые читаются из КХД («Источник … = БД»)
    disabled: frozenset[str] = frozenset()  # не используются (SHARES, пока «Доли каналов из БД» = Нет)

    def enabled(self) -> list[SourceSpec]:
        return [s for s in SOURCES if s.code not in self.disabled]


Reuse = Callable[[str, str], pd.DataFrame | None]  # (код, sha256) → строки из прошлого снапшота


def source_path(spec: SourceSpec, cfg: SourceConfig) -> Path:
    assert spec.file is not None and spec.folder is not None
    if spec.code in cfg.file_paths:
        return Path(cfg.file_paths[spec.code])
    folder = cfg.folders.get(spec.folder)
    if folder is None:
        raise SourceError(f"Не задана папка источника ({spec.folder})")
    return folder / cfg.file_names.get(spec.code, spec.file.file_name)


def load_source(spec: SourceSpec, cfg: SourceConfig, now: dt.datetime, reuse: Reuse | None = None) -> SourceResult:
    """Загрузить источник. Ошибка не роняет снапшот: статус и текст ошибки идут в `source_load`."""
    t0 = time.perf_counter()
    res = SourceResult(code=spec.code, kind=spec.kind, status=SourceStatus.ok)
    try:
        if spec.group == "file" and spec.code not in cfg.db_variants:
            assert spec.file is not None
            path = source_path(spec, cfg)
            if not path.is_file():
                res.status, res.error_text = SourceStatus.no_data, f"Файл не найден: {path.name}"
                return res
            info = FileInfo.of(path, cfg.tz)
            res.files, res.source_ts = [info], info.mtime
            cached = reuse(spec.code, info.sha256) if reuse else None
            res.frame = cached if cached is not None else spec.file.parse(path, now)
        elif cfg.fixtures_mode and cfg.recorded_dir is not None:
            res.frame = mp.load_recorded(spec.code, cfg.recorded_dir, now)
            res.source_ts = cfg.recorded_loaded_at
        else:
            if cfg.live is None:
                raise SourceError("Живые коннекторы не настроены")
            res.frame = load_live(spec.code, cfg.live, now)
            res.source_ts = now
        if res.frame is None or res.frame.empty:
            res.status, res.error_text = SourceStatus.no_data, "Источник прочитан, но строк нет"
        else:
            limit = cfg.stale_hours.get(spec.code)
            if limit is not None and res.source_ts is not None and now - res.source_ts > dt.timedelta(hours=limit):
                res.status = SourceStatus.stale
                res.error_text = f"Данные старше {limit:g} ч (от {res.source_ts:%d.%m.%Y %H:%M})"
    except SourceError as e:
        res.status, res.error_text, res.frame = SourceStatus.error, str(e), None
    except Exception as e:
        res.status, res.frame = SourceStatus.error, None
        res.error_text = f"Ошибка чтения ({e.__class__.__name__}): {e}"
    finally:
        res.duration_ms = int((time.perf_counter() - t0) * 1000)
    return res
