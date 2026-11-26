"""Построчная сверка результата calc() с выходами Excel.

Ключ — набор колонок; допуски по ТЗ: штуки — точно, спрос — 0,01, DOS — 0,1, текст — точно.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import pandas as pd

EPS = 1e-9


def _is_null(v: object) -> bool:
    return v is None or v is pd.NA or v is pd.NaT or (isinstance(v, float) and math.isnan(v))


def compare_frames(
    actual: pd.DataFrame,
    expected: pd.DataFrame,
    key: Sequence[str],
    tolerances: dict[str, float] | None = None,
    max_report: int = 25,
) -> list[str]:
    """Вернуть список расхождений (пустой — совпало)."""
    tolerances = tolerances or {}
    problems: list[str] = []
    missing_cols = [c for c in expected.columns if c not in actual.columns]
    if missing_cols:
        return [f"нет колонок: {missing_cols}"]
    key = list(key)

    def keyed(df: pd.DataFrame, side: str) -> pd.DataFrame:
        k = df[key].astype("string").fillna("∅").agg("|".join, axis=1)
        if k.duplicated().any():
            problems.append(f"{side}: дубли ключа, например {k[k.duplicated()].iloc[0]!r}")
        return df.assign(_k=k).drop_duplicates("_k").set_index("_k")

    a, e = keyed(actual, "факт"), keyed(expected, "эталон")
    only_e, only_a = e.index.difference(a.index), a.index.difference(e.index)
    if len(only_e):
        problems.append(f"нет в результате {len(only_e)} строк, например: {list(only_e[:5])}")
    if len(only_a):
        problems.append(f"лишние в результате {len(only_a)} строк, например: {list(only_a[:5])}")
    common = e.index.intersection(a.index)
    for col in expected.columns:
        if col in key:
            continue
        ev, av = e.loc[common, col], a.loc[common, col]
        bad = []
        numeric = pd.api.types.is_numeric_dtype(ev.dtype) and not pd.api.types.is_bool_dtype(ev.dtype)
        tol = tolerances.get(col, 0.0) + EPS
        for k, x, y in zip(common, ev.tolist(), av.tolist(), strict=True):
            if _is_null(x) and _is_null(y):
                continue
            if _is_null(x) or _is_null(y):
                bad.append((k, x, y))
            elif numeric:
                if abs(float(x) - float(y)) > tol:
                    bad.append((k, x, y))
            elif x != y:
                bad.append((k, x, y))
        if bad:
            sample = "; ".join(f"{k}: эталон={x!r} факт={y!r}" for k, x, y in bad[:3])
            problems.append(f"{col}: {len(bad)} расхождений — {sample}")
        if len(problems) >= max_report:
            break
    return problems
