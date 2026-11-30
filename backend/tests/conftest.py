from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

TESTS = Path(__file__).resolve().parent
SNAPSHOT = "snapshot_2026-11-26"
FIXTURES = TESTS / "fixtures" / SNAPSHOT
EXPECTED = TESTS / "expected" / SNAPSHOT
SOURCE_XLSX = TESTS / "fixtures" / "source" / "ECOM_Monitor_2026-11-26.xlsx"


@pytest.fixture(scope="session")
def fixture_frame() -> Callable[[str], pd.DataFrame]:
    """Входы эталонного снапшота: fixture_frame("stock_raw") и т.п."""
    return lambda stem: pd.read_parquet(FIXTURES / f"{stem}.parquet")


@pytest.fixture(scope="session")
def expected_frame() -> Callable[[str], pd.DataFrame]:
    """Ожидаемые выходы Excel: expected_frame("calc_row") и т.п."""
    return lambda stem: pd.read_parquet(EXPECTED / f"{stem}.parquet")


@pytest.fixture(scope="session")
def params() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / "params.json").read_text())
    return data


SOURCES_DIR = TESTS / "fixtures" / "sources_2026-11-26"
SNAPSHOT_TIME = dt.datetime(2026, 11, 26, 16, 17)


def sources_config(root: Path = SOURCES_DIR, **kw: Any) -> Any:
    from app.connectors.registry import SourceConfig

    folders = {"mp": root / "mp_exports", "1c": root / "exports_1c", "ff": root / "ff_exports", "ref": root / "ref"}
    base: dict[str, Any] = {
        "folders": folders,
        "fixtures_mode": True,
        "recorded_dir": root / "recorded",
        "recorded_loaded_at": SNAPSHOT_TIME,
        "disabled": frozenset({"SHARES"}),
    }
    return SourceConfig(**(base | kw))
