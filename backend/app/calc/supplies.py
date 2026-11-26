"""Нормализация реестра поставок: склад → локация, статус источника → этап (эталон: «1 Поставки»)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from app.calc import rules
from app.calc.model import Refs
from app.calc.normalize import select


def normalize_supplies(raw: pd.DataFrame, refs: Refs) -> pd.DataFrame:
    """raw: platform, status_src, location (кластер из источника или пусто), warehouse, … → + stage, location."""
    wh = refs.warehouse.drop_duplicates(["platform", "channel", "warehouse_src"])
    wh = wh.rename(columns={"warehouse_src": "_wh", "location": "_wloc"})[["platform", "channel", "_wh", "_wloc"]]
    df = raw.assign(
        channel=np.where(raw["platform"] == rules.YM, rules.FBY, rules.FBO),
        _wh=raw["warehouse"].fillna("").astype("string"),
    ).merge(wh.assign(_found=True), on=["platform", "channel", "_wh"], how="left")
    df.index = raw.index
    found = df["_found"].notna()
    df["location"] = select(
        [found, raw["location"].notna(), raw["platform"] == rules.WB],
        [df["_wloc"], raw["location"], rules.LOC_RF],
        default=rules.LOC_UNMAPPED,
        index=df.index,
    ).astype("string")
    st = refs.supply_status.drop_duplicates(["platform", "status_src"])
    st = st.rename(columns={"status_src": "_st", "stage": "_stage"})[["platform", "_st", "_stage"]]
    df = df.assign(_st=raw["status_src"].fillna("").astype("string")).merge(st, on=["platform", "_st"], how="left")
    df.index = raw.index
    df["stage"] = df["_stage"].fillna(rules.STAGE_UNKNOWN).astype("string")
    return df.drop(columns=["channel", "_wh", "_wloc", "_found", "_st", "_stage"])
