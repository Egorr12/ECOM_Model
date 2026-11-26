"""Alembic: миграции схемы `ecom` (первая миграция — этап 2)."""

from __future__ import annotations

from sqlalchemy import create_engine, pool, text

from alembic import context
from app.config import get_settings

SCHEMA = "ecom"
target_metadata = None  # заменится на app.db.models.Base.metadata на этапе 2


def _url() -> str:
    url = get_settings().database_url
    if not url:
        raise RuntimeError("DATABASE_URL не задан")
    return url


def run_migrations_offline() -> None:
    context.configure(
        url=_url(), target_metadata=target_metadata, literal_binds=True, version_table_schema=SCHEMA
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_url(), poolclass=pool.NullPool)
    with engine.connect() as conn:
        conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
        conn.commit()
        context.configure(connection=conn, target_metadata=target_metadata, version_table_schema=SCHEMA)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
