"""Векторные аналоги служебных функций M-кода: fnАрт, fnЧисло, fnТекст, fnПлощадка."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

import numpy as np
import pandas as pd

from app.calc import rules

_PLATFORMS = {
    **dict.fromkeys(["OZON", "OZONE", "ОЗОН"], rules.OZON),
    **dict.fromkeys(["WB", "ВБ", "WILDBERRIES"], rules.WB),
    **dict.fromkeys(["YM", "ЯМ", "ЯНДЕКС", "ЯНДЕКС МАРКЕТ", "YANDEX"], rules.YM),
}
_RU_NUMBER = re.compile(r"^[+-]?\d+(,\d+)?$")
_EN_NUMBER = re.compile(r"^[+-]?(\d+|\d{1,3}(,\d{3})+)(\.\d+)?$")


def _as_text(s: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(s.dtype):
        s = s.map(lambda v: None if pd.isna(v) else (str(int(v)) if float(v).is_integer() else str(v)))
    return s.astype("string")


def norm_article(s: pd.Series) -> pd.Series:
    """trim → верхний регистр → кириллическая «М» в латинскую «M» → только начинающиеся с «M».

    Суффикс -DEF сохраняется: такие артикулы не склеиваются с основными.
    В отличие от Text.Trim срезается и неразрывный пробел: иначе ключ артикула молча не совпадёт.
    """
    t = _as_text(s).str.strip().str.upper().str.replace("М", "M", regex=False)
    return t.where(t.str.startswith("M").fillna(False)).astype("string")


# Text.Trim в M-коде не срезает неразрывный пробел (U+00A0): в эталоне он остаётся в наименованиях
M_TRIM = " \t\n\r\f\v"


def norm_text(s: pd.Series) -> pd.Series:
    """fnТекст: trim (как Text.Trim), пустая строка → пусто."""
    t = _as_text(s).str.strip(M_TRIM)
    return t.where(t != "").astype("string")


def norm_platform(s: pd.Series) -> pd.Series:
    """fnПлощадка: Ozon/OZON → Ozon, Wb/WB/ВБ → WB, YM/ЯМ → ЯМ, прочее → пусто."""
    t = _as_text(s).str.strip().str.upper()
    return t.map(lambda v: _PLATFORMS.get(v) if isinstance(v, str) else None).astype("string")


def _parse_number(v: object) -> float:
    if v is None or v is pd.NA:
        return 0.0
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, int | float):
        return 0.0 if pd.isna(v) else float(v)
    t = str(v).replace(" ", "").replace(" ", "")
    if _RU_NUMBER.match(t):
        return float(t.replace(",", "."))
    if _EN_NUMBER.match(t):
        return float(t.replace(",", ""))
    return 0.0


def to_number(s: pd.Series) -> pd.Series:
    """fnЧисло: число как есть; текст в формате ru-RU, затем en-US; иначе 0. Пусто → 0."""
    if pd.api.types.is_numeric_dtype(s.dtype) and not pd.api.types.is_bool_dtype(s.dtype):
        return s.astype("float64").fillna(0.0)
    return s.map(_parse_number).astype("float64")


def yes(s: pd.Series) -> pd.Series:
    """«Да» → True (как `Text.From(x) = "Да"` в M-коде)."""
    return (_as_text(s) == "Да").fillna(False).astype(bool)


def not_no(s: pd.Series) -> pd.Series:
    """Всё, кроме «Нет», → True (как `Text.From(x) = "Нет"` → исключить)."""
    return ~(_as_text(s) == "Нет").fillna(False).astype(bool)


def best_abc(a: pd.Series, b: pd.Series) -> pd.Series:
    """Лучшая (минимальная) из двух ABC без пустых; обе пусты → «Без ABC» (List.Min в M-коде)."""
    a, b = a.astype("string"), b.astype("string")
    take_a = b.isna() | (a.notna() & (a <= b)).fillna(False)
    return a.where(take_a, b).fillna(rules.NO_ABC).astype("string")


def round_half_even(x: pd.Series, digits: int) -> pd.Series:
    """Number.Round из M: масштабирование и округление к чётному (как .NET Math.Round)."""
    return x.round(digits)


def mask(s: Any) -> np.ndarray[Any, np.dtype[np.bool_]]:
    """Булева маска без пустых (NA → False) — для np.select / np.where."""
    if isinstance(s, pd.Series):
        return s.fillna(False).to_numpy(dtype=bool)
    return np.asarray(s, dtype=bool)


def select(conds: Sequence[Any], choices: Sequence[Any], default: Any, index: pd.Index) -> pd.Series:
    """np.select по маскам с NA → False; результат — Series с тем же индексом (object)."""
    arrs = [c.to_numpy(dtype=object) if isinstance(c, pd.Series) else c for c in choices]
    out = np.select(
        [mask(c) for c in conds],
        arrs,
        default=default.to_numpy(dtype=object) if isinstance(default, pd.Series) else default,
    )
    return pd.Series(out, index=index, dtype=object).where(lambda x: x.notna(), None)
