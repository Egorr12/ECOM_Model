"""Потребность и округление до короба."""

from __future__ import annotations

import numpy as np
import pandas as pd

# поправка на ошибку плавающей точки перед округлением вверх (как в M-коде: RoundUp(x - 0.000001))
_CEIL_EPS = 1e-6


def need_units(target_stock: pd.Series, stock_with_inbound: pd.Series, blocked: pd.Series) -> pd.Series:
    """Потребность = ⌈max(0, Спрос·Цель − Запас_пост)⌉; 0 для стоп-листа и малого спроса."""
    raw = np.ceil(np.maximum(0.0, target_stock - stock_with_inbound) - _CEIL_EPS)
    return pd.Series(np.where(blocked, 0.0, raw), index=target_stock.index).add(0.0)


def round_to_pack(need: pd.Series, pack_qty: pd.Series, threshold: float) -> pd.Series:
    """k · ⌊Потребность / k + (1 − p)⌋: с доли короба ≥ p округляем вверх до целого короба."""
    rounded = np.floor(need / pack_qty + (1 - threshold)) * pack_qty
    return pd.Series(np.where(need > 0, rounded, 0.0), index=need.index).add(0.0)
