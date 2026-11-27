"""Чтение и запись данных снапшота, справочников, параметров и плана.

Строки снапшота пишутся через COPY (десятки тысяч строк за доли секунды) и читаются целиком в pandas.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import Connection, delete, insert, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.calc.model import Refs
from app.db import models as m

SNAPSHOT_TABLES: dict[str, type[m.Base]] = {
    "stock_raw": m.StockRaw,
    "supply_raw": m.SupplyRaw,
    "sku": m.Sku,
    "stock": m.Stock,
    "calc_row": m.CalcRow,
    "cs_balance": m.CsBalance,
    "fbs_row": m.FbsRow,
}


def _data_columns(model: type[m.Base]) -> list[str]:
    return [c.name for c in model.__table__.columns if c.name not in ("id", "snapshot_id")]


def _copy_value(v: Any) -> str:
    if v is None or v is pd.NA or v is pd.NaT or (isinstance(v, float) and np.isnan(v)):
        return "\\N"
    if isinstance(v, bool | np.bool_):
        return "t" if v else "f"
    if isinstance(v, pd.Timestamp | dt.datetime):
        return v.isoformat(sep=" ")
    s = str(v)
    return s.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")


def write_frame(conn: Connection, table: str, snapshot_id: int, df: pd.DataFrame) -> int:
    """COPY строк снапшота в таблицу. Колонки DataFrame должны совпадать с колонками модели."""
    model = SNAPSHOT_TABLES[table]
    cols = _data_columns(model)
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise ValueError(f"{table}: нет колонок {missing}")
    if df.empty:
        return 0
    buf = io.StringIO()
    values = df[cols].astype(object).to_numpy()
    for row in values:
        buf.write(str(snapshot_id) + "\t" + "\t".join(_copy_value(v) for v in row) + "\n")
    raw = conn.connection.dbapi_connection
    assert raw is not None
    with raw.cursor() as cur:  # type: ignore[attr-defined]
        col_sql = ", ".join(f'"{c}"' for c in ["snapshot_id", *cols])
        with cur.copy(f"COPY {m.SCHEMA}.{table} ({col_sql}) FROM STDIN") as cp:
            cp.write(buf.getvalue())
    return len(df)


def read_frame(conn: Connection, table: str, snapshot_id: int, order_by: str = "id") -> pd.DataFrame:
    model = SNAPSHOT_TABLES[table]
    cols = _data_columns(model)
    tbl = model.__table__
    stmt = select(*[tbl.c[c] for c in cols]).where(tbl.c.snapshot_id == snapshot_id).order_by(tbl.c[order_by])
    rows = conn.execute(stmt).all()
    df = pd.DataFrame(rows, columns=cols)
    for c in tbl.columns:
        if c.name not in cols:
            continue
        py = c.type.python_type if hasattr(c.type, "python_type") else object
        if py is str:
            df[c.name] = df[c.name].astype("string")
        elif py is float:
            df[c.name] = pd.to_numeric(df[c.name]).astype("float64")
        elif py is bool:
            df[c.name] = df[c.name].astype(bool)
        elif py is dt.datetime:
            df[c.name] = pd.to_datetime(df[c.name])
    return df


# ---------------- полезная нагрузка источников (для повторного использования неизменившихся данных)


def frame_hash(df: pd.DataFrame) -> str:
    return hashlib.sha256(pd.util.hash_pandas_object(df, index=False).to_numpy().tobytes()).hexdigest()


def save_payload(conn: Connection, kind: str, df: pd.DataFrame) -> str:
    h = frame_hash(df)
    buf = io.BytesIO()
    df.to_parquet(buf, index=False)
    conn.execute(
        pg_insert(m.SourcePayload)
        .values(hash=h, kind=kind, rows=len(df), data=buf.getvalue())
        .on_conflict_do_nothing(index_elements=["hash"])
    )
    return h


def load_payload(conn: Connection, h: str) -> pd.DataFrame:
    data = conn.execute(select(m.SourcePayload.data).where(m.SourcePayload.hash == h)).scalar_one()
    return pd.read_parquet(io.BytesIO(data))


# ---------------- справочники, параметры, план

REF_TABLES: dict[str, tuple[type[m.Base], list[str]]] = {
    "norm": (m.RefNorm, ["platform", "channel", "abc", "dos_target", "dos_risk", "dos_over"]),
    "channel_share": (m.RefChannelShare, ["platform", "channel", "share"]),
    "location_share": (m.RefLocationShare, ["platform", "channel", "location", "share", "served"]),
    "warehouse": (m.RefWarehouse, ["platform", "channel", "warehouse_src", "location", "counted"]),
    "client": (m.RefClient, ["client_1c", "platform", "channel", "location"]),
    "cluster_alias": (m.RefClusterAlias, ["platform", "cluster_src", "location"]),
    "supply_status": (m.RefSupplyStatus, ["platform", "status_src", "stage"]),
}


def read_ref(conn: Connection, name: str) -> pd.DataFrame:
    model, cols = REF_TABLES[name]
    tbl = model.__table__
    rows = conn.execute(select(*[tbl.c[c] for c in cols]).order_by(tbl.c.id)).all()
    df = pd.DataFrame(rows, columns=cols)
    for c in cols:
        if c in ("served", "counted"):
            df[c] = df[c].astype(bool)
        elif c in ("share", "dos_target", "dos_risk", "dos_over"):
            df[c] = pd.to_numeric(df[c]).astype("float64")
        else:
            df[c] = df[c].astype("string")
    return df


def replace_ref(conn: Connection, name: str, df: pd.DataFrame) -> None:
    model, cols = REF_TABLES[name]
    conn.execute(delete(model))
    records = [{str(c): (None if pd.isna(v) else v) for c, v in r.items()} for r in df[cols].to_dict("records")]
    if records:
        conn.execute(insert(model), records)


def load_refs(conn: Connection, channel_orders_db: pd.DataFrame | None = None) -> Refs:
    orders = (
        channel_orders_db
        if channel_orders_db is not None
        else pd.DataFrame(columns=["platform", "article", "warehouse", "qty"])
    )
    return Refs(**{name: read_ref(conn, name) for name in REF_TABLES}, channel_orders_db=orders)


def read_settings(conn: Connection) -> dict[str, Any]:
    return {k: v for k, v in conn.execute(select(m.Setting.key, m.Setting.value)).all()}


def upsert_settings(conn: Connection, values: dict[str, Any], comments: dict[str, str], user: str | None) -> None:
    for k, v in values.items():
        stmt = pg_insert(m.Setting).values(key=k, value=v, comment=comments.get(k), updated_by=user)
        conn.execute(
            stmt.on_conflict_do_update(
                index_elements=["key"],
                set_={"value": stmt.excluded.value, "updated_by": user, "updated_at": text("now()")},
            )
        )


def active_plan(conn: Connection) -> tuple[int | None, pd.DataFrame]:
    """Активная версия плана в виде, который ждёт расчёт: platform_raw, article_raw, month (ГГГГ-ММ), qty."""
    vid = conn.execute(select(m.PlanVersion.id).where(m.PlanVersion.is_active.is_(True))).scalar()
    cols = ["platform_raw", "article_raw", "month", "qty"]
    if vid is None:
        return None, pd.DataFrame(columns=cols)
    rows = conn.execute(
        select(m.PlanLine.platform, m.PlanLine.article, m.PlanLine.month, m.PlanLine.qty)
        .where(m.PlanLine.version_id == vid)
        .order_by(m.PlanLine.id)
    ).all()
    df = pd.DataFrame(rows, columns=cols)
    df["month"] = pd.to_datetime(df["month"]).dt.strftime("%Y-%m").astype("string")
    df["qty"] = pd.to_numeric(df["qty"]).astype("float64")
    return int(vid), df
