"""Шаг 10 — очередь FBS по SKU × площадке (эталон: «4 FBS»).

Количество для публикации всегда вводит человек: автоправило объёма не делаем, пока не утверждено.
SKU «Снят с производства» и «На вывод» не исключаются — их выставляют на распродажу.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from app.calc import rules
from app.calc.demand import days_in_month
from app.calc.model import CalcSettings, Refs
from app.calc.normalize import round_half_even, select


def fbs_queue(
    rows: pd.DataFrame,
    stock: pd.DataFrame,
    plan_pp: pd.DataFrame,
    sku: pd.DataFrame,
    refs: Refs,
    settings: CalcSettings,
    warnings: list[str] | None = None,
) -> pd.DataFrame:
    days = days_in_month(settings)
    nat = rows.groupby(["platform", "channel", "article"], as_index=False).agg(
        avail=("available", "sum"), dd=("demand_day_exact", "sum")
    )
    pub = stock[stock["indicator"] == rules.PUBLISHED_FBS]
    pub_dmd = (
        pub[pub["location"] == rules.LOC_CS_DMD]
        .groupby(["platform", "article"], as_index=False)
        .agg(fbs_dmd=("qty", "sum"))
    )  # fmt: skip
    pub_ff = (
        pub[pub["location"].str.startswith(rules.LOC_FF_PREFIX).fillna(False)]
        .groupby(["platform", "article"], as_index=False)
        .agg(fbs_ff=("qty", "sum"))
    )  # fmt: skip
    cs = stock[
        (stock["platform"] == rules.CS) & (stock["channel"] == rules.CH_CS) & (stock["indicator"] == rules.AVAILABLE)
    ]
    cs_free = cs.groupby("article", as_index=False).agg(cs_free=("qty", "sum"))

    key_parts = [plan_pp.loc[plan_pp["plan"] > 0, ["platform", "article"]], pub_dmd[["platform", "article"]]]
    keys = pd.concat([k for k in key_parts if not k.empty] or key_parts[:1]).drop_duplicates()
    q = (
        keys.merge(plan_pp, on=["platform", "article"], how="left")
        .merge(pub_dmd, on=["platform", "article"], how="left")
        .merge(pub_ff, on=["platform", "article"], how="left")
        .merge(cs_free, on="article", how="left")
    )
    attrs = sku[["article", "name", "status_1c", "abc_ozon", "abc_wb", "abc_ym", "cat_ozon", "cat_wb", "cat_ym",
                 "fact_ozon", "fact_wb", "fact_ym", "barcode"]].drop_duplicates("article")  # fmt: skip
    q = q.merge(attrs, on="article", how="inner")  # SKU вне справочника в очередь не попадают

    p, idx = q["platform"], q.index
    q["main_channel"] = p.map(rules.MAIN_CHANNEL).astype("string")
    main = nat.rename(columns={"channel": "main_channel", "avail": "main_avail", "dd": "main_dd"})
    q = q.merge(main, on=["platform", "main_channel", "article"], how="left")
    ff = nat[nat["platform"] == rules.FF][["article", "avail", "dd"]].rename(
        columns={"avail": "ff_avail", "dd": "ff_dd"}
    )
    q = q.merge(ff, on="article", how="left")
    is_ym = q["platform"] == rules.YM
    q.loc[is_ym, ["ff_avail", "ff_dd"]] = np.nan  # у ЯМ нет ФФ
    for c in ["main_avail", "main_dd", "ff_avail", "ff_dd", "plan", "fbs_dmd", "fbs_ff", "cs_free"]:
        q[c] = q[c].astype("float64").fillna(0.0)

    p, idx = q["platform"], q.index
    is_oz, is_wb = p == rules.OZON, p == rules.WB
    q["abc"] = select([is_oz, is_wb], [q["abc_ozon"], q["abc_wb"]], default=q["abc_ym"], index=idx).astype("string")
    q["cat_mp"] = select([is_oz, is_wb], [q["cat_ozon"], q["cat_wb"]], default=q["cat_ym"], index=idx).astype("string")
    fact = select([is_oz, is_wb], [q["fact_ozon"], q["fact_wb"]], default=q["fact_ym"], index=idx)
    fact = pd.to_numeric(fact).astype("float64").fillna(0.0)

    norm = refs.norm.drop_duplicates(["platform", "channel", "abc"]).rename(columns={"channel": "main_channel"})
    q = q.merge(norm[["platform", "main_channel", "abc", "dos_risk"]], on=["platform", "main_channel", "abc"],
                how="left", indicator="_norm")  # fmt: skip
    norm_found = q["_norm"] == "both"
    if warnings is not None and (~norm_found).any():
        warnings.append(
            f"Очередь FBS: для {int((~norm_found).sum())} строк нет норматива — взят порог риска по умолчанию "
            f"{settings.fbs_default_risk_dos:g}"
        )
    risk = np.where(
        norm_found, pd.to_numeric(q["dos_risk"]).astype("float64").fillna(0.0), settings.fbs_default_risk_dos
    )

    dd = q["plan"] / days
    dos_main = q["main_avail"] / q["main_dd"].where(q["main_dd"] > 0)
    dos_ff = q["ff_avail"] / q["ff_dd"].where(q["ff_dd"] > 0)
    signal = select(
        [q["fbs_dmd"] > 0, q["cs_free"] > 0], [rules.SIG_PUBLISHED, rules.SIG_HAS_CS], default=rules.SIG_NO_CS,
        index=q.index,
    ).astype("string")  # fmt: skip
    needs_cover = (dos_main.notna() & (dos_main < risk)) | (dos_main.isna() & (dd > 0))

    out = pd.DataFrame(
        {
            "key": q["platform"].astype("string") + "|" + q["article"].astype("string"),
            "platform": q["platform"].astype("string"),
            "article": q["article"].astype("string"),
            "name": q["name"].astype("string"),
            "abc": q["abc"],
            "status_1c": q["status_1c"].astype("string"),
            "cat_mp": q["cat_mp"],
            "fbs_dmd": q["fbs_dmd"],
            "fbs_ff": q["fbs_ff"],
            "cs_free": q["cs_free"],
            "demand_day": round_half_even(dd, 2),
            "fact_day": round_half_even(fact, 2),
            "main_available": q["main_avail"],
            "main_demand": round_half_even(q["main_dd"], 2),
            "dos_main": round_half_even(dos_main, 1),
            "ff_available": q["ff_avail"],
            "ff_demand": round_half_even(q["ff_dd"], 2),
            "dos_ff": round_half_even(dos_ff, 1),
            "signal": signal,
            "needs_cover": needs_cover.astype(bool),
            "ref_7d": np.ceil(dd * 7).add(0.0),
            "barcode": q["barcode"].astype("string"),
        }
    )
    return sort_fbs_queue(out, settings.fbs_cover_first)


def sort_fbs_queue(out: pd.DataFrame, cover_first: bool = False) -> pd.DataFrame:
    """Порядок как в M-коде: сигнал → «Нужна подстраховка» по убыванию → ABC → площадка → артикул.

    В M-коде сортируется текст «Да»/«Нет» по убыванию, поэтому «Нет» оказывается раньше «Да».
    Повторяем буквально, чтобы совпасть с эталоном; вопрос владельцу — Э1-5.
    С параметром cover_first строки «Нужна подстраховка = Да» идут первыми.
    """
    rank = out["abc"].map(rules.ABC_RANK).fillna(4)
    key = ~out["needs_cover"] if cover_first else out["needs_cover"]  # сортировка по возрастанию: False раньше True
    out = out.assign(_r=rank, _cover_first=key)
    out = out.sort_values(["signal", "_cover_first", "_r", "platform", "article"], kind="stable")
    return out.drop(columns=["_r", "_cover_first"]).reset_index(drop=True)
