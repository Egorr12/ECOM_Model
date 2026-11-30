"""Схема `ecom` приложения (ТЗ, «Модель данных приложения»).

Сырые строки и результаты расчёта привязаны к снапшоту и не перезаписываются; удаление снапшота
удаляет всё, что к нему относится (ON DELETE CASCADE).
"""

from __future__ import annotations

import datetime as dt
from typing import Any, ClassVar

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

SCHEMA = "ecom"


class Base(DeclarativeBase):
    metadata = MetaData(
        schema=SCHEMA,
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        },
    )
    type_annotation_map: ClassVar[dict[Any, Any]] = {dict[str, Any]: JSONB, list[Any]: JSONB}


def _snap_fk() -> Mapped[int]:
    return mapped_column(BigInteger, ForeignKey("snapshot.id", ondelete="CASCADE"), nullable=False)


TS = DateTime(timezone=False)  # время — московское локальное (APP_TZ), как в книге


# ---------------------------------------------------------------- снапшоты и источники


class PlanVersion(Base):
    __tablename__ = "plan_version"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    file_name: Mapped[str | None] = mapped_column(String(300))
    uploaded_by: Mapped[str | None] = mapped_column(String(100))
    uploaded_at: Mapped[dt.datetime] = mapped_column(TS, server_default=func.now())
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    months: Mapped[list[Any]] = mapped_column(default=list)  # ['2026-12', …]


class PlanLine(Base):
    __tablename__ = "plan_line"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("plan_version.id", ondelete="CASCADE"), index=True)
    platform: Mapped[str] = mapped_column(String(10))
    article: Mapped[str] = mapped_column(String(40))
    month: Mapped[dt.date] = mapped_column(Date)
    qty: Mapped[float] = mapped_column(Float)


class Snapshot(Base):
    __tablename__ = "snapshot"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    started_at: Mapped[dt.datetime] = mapped_column(TS)
    finished_at: Mapped[dt.datetime | None] = mapped_column(TS)
    status: Mapped[str] = mapped_column(String(10))  # running / ok / partial / failed
    trigger: Mapped[str] = mapped_column(String(10))  # schedule / manual / file / recalc
    base_snapshot_id: Mapped[int | None] = mapped_column(BigInteger)  # откуда скопированы не обновлявшиеся источники
    params_hash: Mapped[str | None] = mapped_column(String(64))
    plan_version_id: Mapped[int | None] = mapped_column(ForeignKey("plan_version.id", ondelete="SET NULL"))
    created_by: Mapped[str | None] = mapped_column(String(100))
    error_text: Mapped[str | None] = mapped_column(Text)
    warnings: Mapped[list[Any]] = mapped_column(default=list)


class SnapshotParams(Base):
    """Снимок параметров и справочников, на которых посчитан снапшот (воспроизводимость)."""

    __tablename__ = "snapshot_params"
    snapshot_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("snapshot.id", ondelete="CASCADE"), primary_key=True
    )
    params: Mapped[dict[str, Any]]


class SourcePayload(Base):
    """Разобранные строки источника (parquet), адресуются хешем содержимого: одинаковые данные не дублируются."""

    __tablename__ = "source_payload"
    hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    rows: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[dt.datetime] = mapped_column(TS, server_default=func.now())


class SourceLoad(Base):
    __tablename__ = "source_load"
    __table_args__ = (UniqueConstraint("snapshot_id", "source_code"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    snapshot_id: Mapped[int] = _snap_fk()
    source_code: Mapped[str] = mapped_column(String(20))
    kind: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(10))  # ok / no_data / stale / error
    rows: Mapped[int] = mapped_column(Integer, default=0)
    qty_sum: Mapped[float] = mapped_column(Float, default=0)
    source_ts: Mapped[dt.datetime | None] = mapped_column(TS)
    file_name: Mapped[str | None] = mapped_column(String(300))
    file_sha256: Mapped[str | None] = mapped_column(String(64))
    file_size: Mapped[int | None] = mapped_column(BigInteger)
    file_mtime: Mapped[dt.datetime | None] = mapped_column(TS)
    error_text: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    copied_from_snapshot_id: Mapped[int | None] = mapped_column(BigInteger)
    payload_hash: Mapped[str | None] = mapped_column(ForeignKey("source_payload.hash"))


# ---------------------------------------------------------------- строки снапшота


class StockRaw(Base):
    """Стандартные строки остатка (аналог и_Остатки)."""

    __tablename__ = "stock_raw"
    __table_args__ = (Index(None, "snapshot_id", "article"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    snapshot_id: Mapped[int] = _snap_fk()
    source_code: Mapped[str] = mapped_column(String(20))
    platform: Mapped[str] = mapped_column(String(10))
    channel: Mapped[str] = mapped_column(String(40))
    location_src: Mapped[str | None] = mapped_column(String(200))
    warehouse_src: Mapped[str | None] = mapped_column(String(200))
    article: Mapped[str] = mapped_column(String(40))
    indicator: Mapped[str] = mapped_column(String(30))
    qty: Mapped[float] = mapped_column(Float)
    physical: Mapped[bool] = mapped_column(Boolean)
    source: Mapped[str] = mapped_column(String(100))
    loaded_at: Mapped[dt.datetime | None] = mapped_column(TS)


class SupplyRaw(Base):
    """Реестр поставок (аналог и_Поставки)."""

    __tablename__ = "supply_raw"
    __table_args__ = (Index(None, "snapshot_id", "article"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    snapshot_id: Mapped[int] = _snap_fk()
    source_code: Mapped[str] = mapped_column(String(20))
    platform: Mapped[str] = mapped_column(String(10))
    supply_no: Mapped[str | None] = mapped_column(String(60))
    status_src: Mapped[str | None] = mapped_column(String(100))
    stage: Mapped[str] = mapped_column(String(20))
    location: Mapped[str | None] = mapped_column(String(200))
    warehouse: Mapped[str | None] = mapped_column(String(200))
    planned_date: Mapped[dt.date | None] = mapped_column(Date)
    article: Mapped[str] = mapped_column(String(40))
    qty: Mapped[float] = mapped_column(Float)
    remaining: Mapped[float] = mapped_column(Float)
    loaded_at: Mapped[dt.datetime | None] = mapped_column(TS)
    age_days: Mapped[float | None] = mapped_column(Float)


class Sku(Base):
    """Справочник SKU на дату снапшота (аналог и_SKU)."""

    __tablename__ = "sku"
    __table_args__ = (UniqueConstraint("snapshot_id", "article"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    snapshot_id: Mapped[int] = _snap_fk()
    article: Mapped[str] = mapped_column(String(40))
    name: Mapped[str | None] = mapped_column(Text)
    brand: Mapped[str | None] = mapped_column(String(100))
    series: Mapped[str | None] = mapped_column(String(100))
    product_category: Mapped[str | None] = mapped_column(String(100))
    type: Mapped[str | None] = mapped_column(String(50))
    barcode: Mapped[str | None] = mapped_column(String(40))
    cat_ozon: Mapped[str | None] = mapped_column(String(50))
    cat_wb: Mapped[str | None] = mapped_column(String(50))
    cat_ym: Mapped[str | None] = mapped_column(String(50))
    abc_ozon: Mapped[str | None] = mapped_column(String(20))
    abc_wb: Mapped[str | None] = mapped_column(String(20))
    abc_ym: Mapped[str | None] = mapped_column(String(20))
    status_1c: Mapped[str | None] = mapped_column(String(100))
    pack_qty: Mapped[float] = mapped_column(Float)
    fact_ozon: Mapped[float] = mapped_column(Float)
    fact_wb: Mapped[float] = mapped_column(Float)
    fact_ym: Mapped[float] = mapped_column(Float)
    in_production: Mapped[float] = mapped_column(Float)


class Stock(Base):
    """Нормализованный сток (аналог д_Сток)."""

    __tablename__ = "stock"
    __table_args__ = (
        Index(None, "snapshot_id", "article"),
        Index(None, "snapshot_id", "platform", "channel", "location"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    snapshot_id: Mapped[int] = _snap_fk()
    platform: Mapped[str] = mapped_column(String(10))
    channel: Mapped[str] = mapped_column(String(40))
    location: Mapped[str | None] = mapped_column(String(200))
    warehouse: Mapped[str | None] = mapped_column(String(200))
    article: Mapped[str] = mapped_column(String(40))
    name: Mapped[str | None] = mapped_column(Text)
    abc: Mapped[str | None] = mapped_column(String(20))
    status_1c: Mapped[str | None] = mapped_column(String(100))
    indicator: Mapped[str] = mapped_column(String(30))
    physical: Mapped[bool] = mapped_column(Boolean)
    source: Mapped[str] = mapped_column(String(100))
    qty: Mapped[float] = mapped_column(Float)
    loaded_at: Mapped[dt.datetime | None] = mapped_column(TS)


class CalcRow(Base):
    """Расчёт SKU × площадка × канал × локация (аналог д_Расчёт)."""

    __tablename__ = "calc_row"
    __table_args__ = (
        Index(None, "snapshot_id", "article"),
        Index(None, "snapshot_id", "platform", "channel", "location"),
        UniqueConstraint("snapshot_id", "key"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    snapshot_id: Mapped[int] = _snap_fk()
    key: Mapped[str] = mapped_column(String(300))
    platform: Mapped[str] = mapped_column(String(10))
    channel: Mapped[str] = mapped_column(String(10))
    location: Mapped[str] = mapped_column(String(200))
    article: Mapped[str] = mapped_column(String(40))
    name: Mapped[str | None] = mapped_column(Text)
    product_category: Mapped[str | None] = mapped_column(String(100))
    abc: Mapped[str] = mapped_column(String(20))
    status_1c: Mapped[str] = mapped_column(String(100))
    cat_mp: Mapped[str | None] = mapped_column(String(100))
    available: Mapped[float] = mapped_column(Float)
    in_transit: Mapped[float] = mapped_column(Float)
    requested: Mapped[float] = mapped_column(Float)
    to_ship: Mapped[float] = mapped_column(Float)
    stock_with_inbound: Mapped[float] = mapped_column(Float)
    demand_month: Mapped[float] = mapped_column(Float)
    demand_day: Mapped[float] = mapped_column(Float)
    demand_day_exact: Mapped[float] = mapped_column(Float)
    fact_day: Mapped[float] = mapped_column(Float)
    dos_target: Mapped[float] = mapped_column(Float)
    dos_risk: Mapped[float] = mapped_column(Float)
    dos_over: Mapped[float] = mapped_column(Float)
    target_stock: Mapped[float] = mapped_column(Float)
    dos_now: Mapped[float | None] = mapped_column(Float)
    dos_inbound: Mapped[float | None] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(30))
    action: Mapped[str] = mapped_column(String(30))
    need: Mapped[float] = mapped_column(Float)
    pack_qty: Mapped[float] = mapped_column(Float)
    need_rounded: Mapped[float] = mapped_column(Float)
    can_from_cs: Mapped[float] = mapped_column(Float)
    cs_limited: Mapped[bool] = mapped_column(Boolean)


class CsBalance(Base):
    """ЦС против потребности сети (аналог д_ЦС)."""

    __tablename__ = "cs_balance"
    __table_args__ = (UniqueConstraint("snapshot_id", "article"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    snapshot_id: Mapped[int] = _snap_fk()
    article: Mapped[str] = mapped_column(String(40))
    name: Mapped[str | None] = mapped_column(Text)
    status_1c: Mapped[str | None] = mapped_column(String(100))
    abc_ozon: Mapped[str | None] = mapped_column(String(20))
    abc_wb: Mapped[str | None] = mapped_column(String(20))
    abc_ym: Mapped[str | None] = mapped_column(String(20))
    cs_free: Mapped[float] = mapped_column(Float)
    cs_reserved: Mapped[float] = mapped_column(Float)
    soh: Mapped[float] = mapped_column(Float)
    in_production: Mapped[float] = mapped_column(Float)
    cs_resource: Mapped[float] = mapped_column(Float)
    fbs_dmd_ozon: Mapped[float] = mapped_column(Float)
    fbs_dmd_wb: Mapped[float] = mapped_column(Float)
    fbs_dmd_ym: Mapped[float] = mapped_column(Float)
    need_ozon: Mapped[float] = mapped_column(Float)
    need_wb: Mapped[float] = mapped_column(Float)
    need_ym: Mapped[float] = mapped_column(Float)
    need_ff: Mapped[float] = mapped_column(Float)
    need_total: Mapped[float] = mapped_column(Float)
    cs_deficit: Mapped[float] = mapped_column(Float)
    cs_after: Mapped[float] = mapped_column(Float)
    network_available: Mapped[float] = mapped_column(Float)
    network_inbound: Mapped[float] = mapped_column(Float)
    demand_day_total: Mapped[float] = mapped_column(Float)
    stock_total: Mapped[float] = mapped_column(Float)
    cs_status: Mapped[str] = mapped_column(String(30))


class FbsRow(Base):
    """Очередь FBS (аналог д_FBS)."""

    __tablename__ = "fbs_row"
    __table_args__ = (UniqueConstraint("snapshot_id", "platform", "article"), Index(None, "snapshot_id", "article"))
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    snapshot_id: Mapped[int] = _snap_fk()
    position: Mapped[int] = mapped_column(Integer)  # порядок очереди
    key: Mapped[str] = mapped_column(String(60))
    platform: Mapped[str] = mapped_column(String(10))
    article: Mapped[str] = mapped_column(String(40))
    name: Mapped[str | None] = mapped_column(Text)
    abc: Mapped[str | None] = mapped_column(String(20))
    status_1c: Mapped[str | None] = mapped_column(String(100))
    cat_mp: Mapped[str | None] = mapped_column(String(100))
    fbs_dmd: Mapped[float] = mapped_column(Float)
    fbs_ff: Mapped[float] = mapped_column(Float)
    cs_free: Mapped[float] = mapped_column(Float)
    demand_day: Mapped[float] = mapped_column(Float)
    fact_day: Mapped[float] = mapped_column(Float)
    main_available: Mapped[float] = mapped_column(Float)
    main_demand: Mapped[float] = mapped_column(Float)
    dos_main: Mapped[float | None] = mapped_column(Float)
    ff_available: Mapped[float] = mapped_column(Float)
    ff_demand: Mapped[float] = mapped_column(Float)
    dos_ff: Mapped[float | None] = mapped_column(Float)
    signal: Mapped[str] = mapped_column(String(40))
    needs_cover: Mapped[bool] = mapped_column(Boolean)
    ref_7d: Mapped[float] = mapped_column(Float)
    barcode: Mapped[str | None] = mapped_column(String(40))


# ---------------------------------------------------------------- параметры и справочники


class Setting(Base):
    __tablename__ = "setting"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB)
    comment: Mapped[str | None] = mapped_column(Text)
    updated_by: Mapped[str | None] = mapped_column(String(100))
    updated_at: Mapped[dt.datetime] = mapped_column(TS, server_default=func.now(), onupdate=func.now())


class RefNorm(Base):
    __tablename__ = "ref_norm"
    __table_args__ = (UniqueConstraint("platform", "channel", "abc"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    platform: Mapped[str] = mapped_column(String(10))
    channel: Mapped[str] = mapped_column(String(10))
    abc: Mapped[str] = mapped_column(String(20))
    dos_target: Mapped[float | None] = mapped_column(Float)
    dos_risk: Mapped[float | None] = mapped_column(Float)
    dos_over: Mapped[float | None] = mapped_column(Float)


class RefChannelShare(Base):
    __tablename__ = "ref_channel_share"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    platform: Mapped[str] = mapped_column(String(10))
    channel: Mapped[str] = mapped_column(String(10))
    share: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(10), default="manual")  # manual / db
    valid_from: Mapped[dt.date | None] = mapped_column(Date)


class RefLocationShare(Base):
    __tablename__ = "ref_location_share"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    platform: Mapped[str] = mapped_column(String(10))
    channel: Mapped[str] = mapped_column(String(10))
    location: Mapped[str] = mapped_column(String(200))
    share: Mapped[float] = mapped_column(Float)
    served: Mapped[bool] = mapped_column(Boolean)
    source: Mapped[str] = mapped_column(String(10), default="manual")
    valid_from: Mapped[dt.date | None] = mapped_column(Date)


class RefWarehouse(Base):
    __tablename__ = "ref_warehouse"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    platform: Mapped[str] = mapped_column(String(10))
    channel: Mapped[str] = mapped_column(String(10))
    warehouse_src: Mapped[str] = mapped_column(String(200))
    location: Mapped[str | None] = mapped_column(String(200))
    counted: Mapped[bool] = mapped_column(Boolean, default=True)


class RefClient(Base):
    __tablename__ = "ref_client"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_1c: Mapped[str] = mapped_column(String(300))
    platform: Mapped[str] = mapped_column(String(10))
    channel: Mapped[str] = mapped_column(String(10))
    location: Mapped[str | None] = mapped_column(String(200))


class RefClusterAlias(Base):
    __tablename__ = "ref_cluster_alias"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    platform: Mapped[str] = mapped_column(String(10))
    cluster_src: Mapped[str] = mapped_column(String(200))
    location: Mapped[str] = mapped_column(String(200))


class RefSupplyStatus(Base):
    __tablename__ = "ref_supply_status"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    platform: Mapped[str] = mapped_column(String(10))
    status_src: Mapped[str] = mapped_column(String(100))
    stage: Mapped[str] = mapped_column(String(20))


# ---------------------------------------------------------------- решения, выгрузки, пользователи (этапы 4–6)


class ExportBatch(Base):
    __tablename__ = "export_batch"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))  # wb_fbs / ozon_fbs / ym_fbs / replenishment / table
    snapshot_id: Mapped[int | None] = mapped_column(ForeignKey("snapshot.id", ondelete="SET NULL"))
    file_name: Mapped[str] = mapped_column(String(300))
    rows: Mapped[int] = mapped_column(Integer)
    created_by: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[dt.datetime] = mapped_column(TS, server_default=func.now())
    file: Mapped[bytes] = mapped_column(LargeBinary)
    # ожидаемые значения по строкам файла — для сверки со следующими снапшотами
    lines: Mapped[list[Any]] = mapped_column(default=list)
    done_at: Mapped[dt.datetime | None] = mapped_column(TS)
    done_by: Mapped[str | None] = mapped_column(String(100))


class Decision(Base):
    __tablename__ = "decision"
    __table_args__ = (Index(None, "snapshot_id", "article"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))  # fbs / replenishment
    snapshot_id: Mapped[int | None] = mapped_column(ForeignKey("snapshot.id", ondelete="SET NULL"))
    platform: Mapped[str] = mapped_column(String(10))
    channel: Mapped[str | None] = mapped_column(String(10))
    location: Mapped[str | None] = mapped_column(String(200))
    article: Mapped[str] = mapped_column(String(40))
    qty: Mapped[float] = mapped_column(Float)
    comment: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="draft")  # draft / approved / exported / done / cancelled
    created_by: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[dt.datetime] = mapped_column(TS, server_default=func.now())
    approved_by: Mapped[str | None] = mapped_column(String(100))
    export_id: Mapped[int | None] = mapped_column(ForeignKey("export_batch.id", ondelete="SET NULL"))


class AppUser(Base):
    __tablename__ = "app_user"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    login: Mapped[str] = mapped_column(String(100), unique=True)
    name: Mapped[str | None] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(10))  # viewer / planner / admin
    password_hash: Mapped[str] = mapped_column(String(300))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ts: Mapped[dt.datetime] = mapped_column(TS, server_default=func.now(), index=True)
    user: Mapped[str | None] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(String(50))
    entity: Mapped[str | None] = mapped_column(String(50))
    entity_id: Mapped[str | None] = mapped_column(String(100))
    before: Mapped[Any] = mapped_column(JSONB, nullable=True)
    after: Mapped[Any] = mapped_column(JSONB, nullable=True)


class QualityOverride(Base):
    """Ручное снятие блокировки качества на снапшоте (с обязательным комментарием)."""

    __tablename__ = "quality_override"
    __table_args__ = (UniqueConstraint("snapshot_id", "block"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    snapshot_id: Mapped[int] = _snap_fk()
    block: Mapped[str] = mapped_column(String(40))
    comment: Mapped[str] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[dt.datetime] = mapped_column(TS, server_default=func.now())
