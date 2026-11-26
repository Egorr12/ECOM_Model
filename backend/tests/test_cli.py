from __future__ import annotations

import pytest

from app.cli import NOT_READY_EXIT, main


def test_check_connections_runs(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check-connections"]) == 0
    assert "Режим коннекторов" in capsys.readouterr().out


@pytest.mark.parametrize(
    "argv",
    [["import-excel", "x.xlsx"], ["refresh", "--wait"], ["create-user", "--login", "u", "--role", "viewer"]],
)
def test_not_ready_commands_fail_loudly(argv: list[str]) -> None:
    assert main(argv) == NOT_READY_EXIT
