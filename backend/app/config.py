"""Настройки приложения из переменных окружения / .env.

Секреты (ключи API, пароли) хранятся как SecretStr: они не попадают в repr, логи и ответы API.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConnectorsMode(StrEnum):
    live = "live"
    fixtures = "fixtures"


BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_FIXTURES_DIR = BACKEND_DIR / "tests" / "fixtures" / "snapshot_2026-11-26"
DEFAULT_SOURCES_FIXTURES_DIR = BACKEND_DIR / "tests" / "fixtures" / "sources_2026-11-26"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../deploy/.env"), extra="ignore")

    # приложение
    app_secret: SecretStr = SecretStr("")
    app_tz: str = "Europe/Moscow"
    app_port: int = 8080
    database_url: str | None = None

    # КХД (только чтение)
    dwh_url: SecretStr | None = None
    dwh_statement_timeout_s: int = 120

    # маркетплейсы
    ozon_client_id: SecretStr | None = None
    ozon_api_key: SecretStr | None = None
    ym_api_key: SecretStr | None = None
    ym_business_id: str | None = None
    ym_campaign_id: str | None = None
    ym_fbs_warehouse_id: int | None = None

    # папки
    dir_mp_exports: Path | None = None
    dir_1c_exports: Path | None = None
    dir_ff_exports: Path | None = None
    file_sku_ref: Path | None = None

    # режимы
    connectors_mode: ConnectorsMode = ConnectorsMode.live
    fixtures_dir: Path = DEFAULT_FIXTURES_DIR
    sources_fixtures_dir: Path = DEFAULT_SOURCES_FIXTURES_DIR  # папка-образец источников для режима fixtures
    data_dir: Path = BACKEND_DIR / "var"  # файлы, загруженные через интерфейс
    scheduler_enabled: bool = False
    cookie_secure: bool = False  # true, если приложение открыто по HTTPS
    marketplace_write_enabled: bool = Field(default=False)

    # раздача собранного фронтенда
    frontend_dist: Path = BACKEND_DIR.parent / "frontend" / "dist"

    @model_validator(mode="after")
    def _write_disabled_in_mvp(self) -> Settings:
        # Правило 4: запись в кабинеты не реализуется до этапа 2.
        if self.marketplace_write_enabled:
            raise ValueError("MARKETPLACE_WRITE_ENABLED=true недопустим в MVP: запись в кабинеты — только этап 2")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
