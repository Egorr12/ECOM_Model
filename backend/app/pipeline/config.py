"""Конфигурация источников из .env (папки, режим) и таблицы `setting` (пороги свежести, имена файлов)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

from app.config import ConnectorsMode, Settings
from app.connectors.live import LiveContext
from app.connectors.registry import SourceConfig
from app.settings_schema import defaults

# параметры «Источник … = БД» → файловый источник читается из КХД
DB_VARIANT_PARAMS = {"wb_fbs_source": "WB_FBS", "wb_supply_source": "WB_SUP", "sku_status_source": "SKU_STATUS"}


def _secret(v: Any) -> str | None:
    return v.get_secret_value() if v is not None else None


def live_context(app: Settings, values: dict[str, Any]) -> LiveContext:
    return LiveContext(
        ozon_client_id=_secret(app.ozon_client_id),
        ozon_api_key=_secret(app.ozon_api_key),
        ym_api_key=_secret(app.ym_api_key),
        ym_business_id=app.ym_business_id,
        ym_campaign_id=app.ym_campaign_id,
        ym_fbs_warehouse_id=app.ym_fbs_warehouse_id,
        dwh_url=_secret(app.dwh_url),
        dwh_timeout_s=app.dwh_statement_timeout_s,
        fact_window_days=int(values["fact_window_days"]),
    )


def source_config(app: Settings, values: dict[str, Any]) -> SourceConfig:
    values = defaults() | {k: v for k, v in values.items() if v is not None}
    fixtures = app.connectors_mode == ConnectorsMode.fixtures
    root = app.sources_fixtures_dir
    ref_dir = app.file_sku_ref.parent if app.file_sku_ref else None

    def folder(env: Path | None, sub: str) -> Path | None:
        return env if env is not None else (root / sub if fixtures else None)

    file_names = dict(values.get("source_file_names") or {})
    if app.file_sku_ref is not None:
        file_names.setdefault("SKU_REF", app.file_sku_ref.name)
    recorded_at = None
    stamp = root / "recorded" / "loaded_at.txt"
    if fixtures and stamp.is_file():
        recorded_at = dt.datetime.fromisoformat(stamp.read_text().strip())
    return SourceConfig(
        folders={
            "mp": folder(app.dir_mp_exports, "mp_exports"),
            "1c": folder(app.dir_1c_exports, "exports_1c"),
            "ff": folder(app.dir_ff_exports, "ff_exports"),
            "ref": folder(ref_dir, "ref"),
        },
        fixtures_mode=fixtures,
        recorded_dir=root / "recorded" if fixtures else None,
        recorded_loaded_at=recorded_at,
        stale_hours={k: float(v) for k, v in (values.get("source_stale_hours") or {}).items()},
        file_names=file_names,
        tz=app.app_tz,
        live=live_context(app, values),
        db_variants=frozenset(code for key, code in DB_VARIANT_PARAMS.items() if values.get(key) == "БД"),
        disabled=frozenset() if values.get("channel_shares_from_db") else frozenset({"SHARES"}),
    )
