"""Тесты с настоящим PostgreSQL. База задаётся TEST_DATABASE_URL (её схема `ecom` пересоздаётся!).

Без TEST_DATABASE_URL тесты БД пропускаются с явной причиной в отчёте pytest.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text

from alembic import command
from app import config as app_config
from app.db import session as db_session
from app.importer import import_excel
from tests.conftest import SOURCE_XLSX

BACKEND = Path(__file__).resolve().parents[2]
TEST_URL = os.environ.get("TEST_DATABASE_URL")
SNAPSHOT_TABLES = ["snapshot", "source_payload", "audit_log"]


def _reset_caches() -> None:
    app_config.get_settings.cache_clear()
    db_session.get_engine.cache_clear()


@pytest.fixture(scope="session")
def db_url() -> Iterator[str]:
    if not TEST_URL:
        pytest.skip("TEST_DATABASE_URL не задан — тесты с PostgreSQL пропущены")
    try:
        with create_engine(TEST_URL).connect() as conn:
            conn.execute(text("select 1"))
    except Exception as e:
        if os.environ.get("REQUIRE_DB"):
            raise
        pytest.skip(f"PostgreSQL для тестов недоступен ({e.__class__.__name__}) — запустите `make db`")
    old = {k: os.environ.get(k) for k in ("DATABASE_URL", "CONNECTORS_MODE")}
    os.environ["DATABASE_URL"] = TEST_URL
    os.environ["CONNECTORS_MODE"] = "fixtures"
    _reset_caches()
    yield TEST_URL
    for k, v in old.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    _reset_caches()


@pytest.fixture(scope="session")
def migrated(db_url: str) -> Engine:
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS ecom CASCADE"))
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    command.upgrade(cfg, "head")
    return engine


@pytest.fixture(scope="session")
def imported(migrated: Engine) -> Engine:
    with migrated.begin() as conn:
        import_excel(conn, SOURCE_XLSX, user="test")
    return migrated


@pytest.fixture
def engine(imported: Engine) -> Iterator[Engine]:
    """Чистые снапшоты перед каждым тестом; параметры восстанавливаются после теста."""
    with imported.begin() as conn:
        conn.execute(text("TRUNCATE " + ", ".join(f"ecom.{t}" for t in SNAPSHOT_TABLES) + " CASCADE"))
        saved = conn.execute(text("SELECT key, value FROM ecom.setting")).all()
    yield imported
    with imported.begin() as conn:
        for key, value in saved:
            conn.execute(text("UPDATE ecom.setting SET value = CAST(:v AS jsonb) WHERE key = :k"),
                         {"k": key, "v": __import__("json").dumps(value)})  # fmt: skip
