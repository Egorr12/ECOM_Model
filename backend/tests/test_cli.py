from __future__ import annotations

from collections.abc import Iterator

import pytest

from app import config
from app.cli import NOT_READY_EXIT, main
from app.db import session


@pytest.fixture(autouse=True)
def no_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("CONNECTORS_MODE", "fixtures")
    config.get_settings.cache_clear()
    session.get_engine.cache_clear()
    yield
    config.get_settings.cache_clear()
    session.get_engine.cache_clear()


def test_check_connections_reports_each_source(capsys: pytest.CaptureFixture[str]) -> None:
    # без БД — ошибка, но файлы образца (режим fixtures) найдены
    assert main(["check-connections"]) == 1
    out = capsys.readouterr().out
    assert "ОШИБКА  БД приложения: DATABASE_URL не задан" in out
    assert "OK      ФФ Казань" in out and "OK      1С: ЦС Домодедово" in out


def test_create_user_not_ready_yet() -> None:
    assert main(["create-user", "--login", "u", "--role", "viewer"]) == NOT_READY_EXIT


@pytest.mark.parametrize("argv", [["import-excel", "x.xlsx"], ["refresh", "--wait"]])
def test_db_commands_need_database(argv: list[str]) -> None:
    with pytest.raises(RuntimeError, match="DATABASE_URL не задан"):
        main(argv)
