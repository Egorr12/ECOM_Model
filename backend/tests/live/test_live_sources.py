"""Живые источники — запускает только человек на сервере (ТЗ, «Локальная разработка»):

    docker compose exec app python -m pytest -m live tests/live -v

Нужны настоящие ключи и DWH_URL в .env. Ничего не пишет ни в кабинеты, ни в КХД: только чтение.
"""

from __future__ import annotations

import pytest

from app.config import get_settings
from app.connectors.live import load_live
from app.pipeline.config import live_context
from app.pipeline.refresh import moscow_now
from app.settings_schema import defaults

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def ctx():  # type: ignore[no-untyped-def]
    return live_context(get_settings(), defaults())


@pytest.mark.parametrize("code", ["OZ_FBO", "OZ_FBS", "YM_FBY", "YM_FBS", "YM_SUP", "WB_FBO"])
def test_live_source_returns_rows(ctx, code: str) -> None:  # type: ignore[no-untyped-def]
    df = load_live(code, ctx, moscow_now())
    assert not df.empty, f"{code}: источник ответил, но строк нет"
    assert df["article"].str.startswith("M").all()


def test_check_connections_all_ok(ctx) -> None:  # type: ignore[no-untyped-def]
    from app.cli import check_live

    bad = [(n, msg) for n, ok, msg in check_live(ctx) if not ok]
    assert not bad
