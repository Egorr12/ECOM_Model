"""Подготовка базы для сквозных тестов интерфейса (Playwright): схема ecom пересоздаётся!

DATABASE_URL — отдельная база для e2e. Делает: миграции, импорт книги-эталона, снапшот 26.11 из папки-образца,
пользователь e2e (planner) с паролем из E2E_PASSWORD.
"""

from __future__ import annotations

import datetime as dt
import os
import sys
from pathlib import Path
from typing import Any

from alembic.config import Config
from sqlalchemy import create_engine, text

from alembic import command
from app.auth import hash_password
from app.config import get_settings
from app.importer import import_excel
from app.pipeline.config import source_config
from app.pipeline.refresh import RefreshOptions, refresh

BACKEND = Path(__file__).resolve().parent.parent


def main() -> int:
    url = get_settings().database_url
    if not url or "e2e" not in url:
        print(
            "DATABASE_URL должен указывать на отдельную базу e2e (в имени — «e2e»): схема ecom будет пересоздана",
            file=sys.stderr,
        )
        return 2
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS ecom CASCADE"))
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    command.upgrade(cfg, "head")
    with engine.begin() as conn:
        import_excel(conn, BACKEND / "tests" / "fixtures" / "source" / "ECOM_Monitor_2026-11-26.xlsx", user="e2e")
        conn.execute(text("UPDATE ecom.setting SET value = '{}'::jsonb WHERE key = 'source_stale_hours'"))
        conn.execute(
            text(
                "INSERT INTO ecom.app_user (login, name, role, password_hash, active) "
                "VALUES ('e2e', 'E2E', 'planner', :h, true)"
            ),
            {"h": hash_password(os.environ.get("E2E_PASSWORD", "e2e-password-1"))},
        )
        values: dict[str, Any] = {k: v for k, v in conn.execute(text("SELECT key, value FROM ecom.setting")).all()}
    sid = refresh(engine, source_config(get_settings(), values), RefreshOptions(now=dt.datetime(2026, 11, 26, 16, 17)))
    print(f"e2e: снапшот {sid} готов")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
