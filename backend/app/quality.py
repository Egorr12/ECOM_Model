"""Проверки качества снапшота (ТЗ, «Контроль качества»). Показываются, только когда что-то не так.

Каждая проверка говорит, что она блокирует: направление «площадка·канал» или «ЦС» (все выгрузки).
Выгрузки (этап 6) не формируются по заблокированному направлению, пока блокировку не снимут вручную с комментарием.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import frame, setting_values
from app.calc import rules
from app.connectors.registry import SOURCES_BY_CODE
from app.db import models as m
from app.db.session import get_engine

Severity = Literal["error", "warning", "info"]
DETAILS_LIMIT = 50

# какой источник что блокирует, если он не загружен или устарел
SOURCE_BLOCKS: dict[str, list[str]] = {
    "OZ_FBO": ["Ozon·FBO"],
    "OZ_FBS": ["Ozon·FBS"],
    "YM_FBY": ["ЯМ·FBY"],
    "YM_FBS": ["ЯМ·FBS"],
    "YM_SUP": ["ЯМ·FBY"],
    "WB_FBO": ["WB·FBO"],
    "WB_RB": ["WB·FBO"],
    "WB_SUP": ["WB·FBO"],
    "WB_FBS": ["WB·FBS"],
    "FF_KZN": ["ФФ·ФФ"],
    "FF_SPB": ["ФФ·ФФ"],
    "FF_KRD": ["ФФ·ФФ"],
    "FF_EKB": ["ФФ·ФФ"],
    "CS": ["ЦС"],
    "UNBOOKED": ["Ozon·FBO", "WB·FBO", "ФФ·ФФ"],
}


@dataclass
class Check:
    code: str
    severity: Severity
    title: str
    message: str
    count: int = 0
    details: list[Any] = field(default_factory=list)
    blocks: list[str] = field(default_factory=list)
    source_code: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class QualityReport:
    snapshot_id: int
    light: Literal["green", "yellow", "red"]
    checks: list[Check]
    blocked: list[str]  # направления, по которым выгрузки заблокированы (за вычетом снятых вручную)
    overrides: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "snapshot_id": self.snapshot_id,
            "light": self.light,
            "blocked": self.blocked,
            "overrides": self.overrides,
            "checks": [c.as_dict() for c in self.checks],
        }


def direction_blocks(kind: str, platform: str, channel: str | None) -> list[str]:
    """Какие блокировки мешают решению: FBS площадки → «Площадка·FBS»; пополнение → «Площадка·Канал»; всё — «ЦС»."""
    own = f"{platform}·FBS" if kind == "fbs" else f"{platform}·{channel}"
    return [own, "ЦС"]


def _source_checks(loads: list[m.SourceLoad], prev: dict[str, m.SourceLoad], jump: float) -> list[Check]:
    out = []
    for ld in loads:
        title = SOURCES_BY_CODE[ld.source_code].title if ld.source_code in SOURCES_BY_CODE else ld.source_code
        blocks = SOURCE_BLOCKS.get(ld.source_code, [])
        if ld.status in ("no_data", "error"):
            out.append(
                Check(
                    "source_missing",
                    "error",
                    f"Источник не загружен: {title}",
                    ld.error_text or "Нет данных",
                    blocks=blocks,
                    source_code=ld.source_code,
                )
            )
        elif ld.status == "stale":
            out.append(
                Check(
                    "source_stale",
                    "warning",
                    f"Источник устарел: {title}",
                    ld.error_text or "Устарел",
                    blocks=blocks,
                    source_code=ld.source_code,
                )
            )
        p = prev.get(ld.source_code)
        if (
            p is not None
            and ld.status == "ok"
            and p.status == "ok"
            and p.qty_sum > 0
            and ld.copied_from_snapshot_id is None
        ):
            change = (ld.qty_sum - p.qty_sum) / p.qty_sum
            if abs(change) > jump:
                out.append(
                    Check(
                        "source_jump",
                        "warning",
                        f"Резкий скачок: {title}",
                        f"Сумма {p.qty_sum:,.0f} → {ld.qty_sum:,.0f} ({change:+.0%}) к прошлому снапшоту".replace(
                            ",", " "
                        ),
                        source_code=ld.source_code,
                    )
                )
    return out


def _limited(values: list[Any]) -> list[Any]:
    return values[:DETAILS_LIMIT]


def compute(snapshot_id: int) -> QualityReport:
    values = setting_values()
    with Session(get_engine()) as s:
        snap = s.get_one(m.Snapshot, snapshot_id)
        loads = list(
            s.scalars(select(m.SourceLoad).where(m.SourceLoad.snapshot_id == snapshot_id).order_by(m.SourceLoad.id))
        )
        prev_id = s.scalar(
            select(m.Snapshot.id)
            .where(m.Snapshot.id < snapshot_id, m.Snapshot.status.in_(["ok", "partial"]))
            .order_by(m.Snapshot.id.desc())
            .limit(1)
        )
        prev = (
            {x.source_code: x for x in s.scalars(select(m.SourceLoad).where(m.SourceLoad.snapshot_id == prev_id))}
            if prev_id
            else {}
        )
        status, error_text, warnings = snap.status, snap.error_text, list(snap.warnings or [])

    checks: list[Check] = []
    if status == "failed":
        checks.append(
            Check("snapshot_failed", "error", "Расчёт не выполнен", error_text or "Ошибка расчёта", blocks=["ЦС"])
        )
    checks += _source_checks(loads, prev, float(values["jump_threshold"]))

    stock_raw = frame("stock_raw", snapshot_id)
    stock = frame("stock", snapshot_id)
    supply = frame("supply_raw", snapshot_id)

    neg = stock_raw[stock_raw["qty"] < 0]
    if len(neg):
        clip = bool(values.get("clip_negative_stock"))
        checks.append(
            Check(
                "negative_stock",
                "warning",
                "Отрицательные остатки",
                f"{len(neg)} строк с количеством < 0"
                + (" — в расчёте ограничены нулём" if clip else " — в расчёт идут как есть (Р2)"),
                count=len(neg),
                details=_limited(sorted(set(neg["source"] + ": " + neg["article"]))),
            )
        )

    if not stock.empty:
        no_ref = sorted(stock.loc[stock["name"] == rules.NOT_IN_REF, "article"].dropna().unique())
        if no_ref:
            checks.append(
                Check(
                    "article_not_in_ref",
                    "warning",
                    "Артикулы без справочника",
                    f"{len(no_ref)} артикулов есть в стоке, но нет в справочнике SKU",
                    count=len(no_ref),
                    details=_limited(list(no_ref)),
                )
            )
        unmapped = stock[(stock["location"] == rules.LOC_UNMAPPED) | (stock["channel"] == rules.CH_CLIENT_UNMAPPED)]
        if len(unmapped):
            names = sorted({f"{r.platform} · {r.channel} · {r.warehouse}" for r in unmapped.itertuples()})
            checks.append(
                Check(
                    "unmapped_warehouse",
                    "warning",
                    "Склады / клиенты без сопоставления",
                    "Добавьте их в справочник складов или клиентов",
                    count=len(names),
                    details=_limited(names),
                )
            )

    if not supply.empty:
        unknown = sorted(
            {f"{r.platform}: {r.status_src}" for r in supply[supply["stage"] == rules.STAGE_UNKNOWN].itertuples()}
        )
        if unknown:
            checks.append(
                Check(
                    "unknown_supply_status",
                    "warning",
                    "Статусы поставок без этапа",
                    "Такие поставки не учитываются в поступлениях — добавьте статус в справочник",
                    count=len(unknown),
                    details=_limited(unknown),
                )
            )
        days = int(values["stuck_request_days"])
        stuck = supply[(supply["stage"] == rules.STAGE_REQUEST) & (supply["age_days"] > days)]
        if len(stuck):
            dated = stuck[stuck["planned_date"].notna()]
            dates = pd.to_datetime(dated["planned_date"]).dt.strftime("%d.%m.%Y")
            nums = sorted(
                set(dated["platform"].astype(str) + " " + dated["supply_no"].astype(str) + " (" + dates + ")")
            )
            checks.append(
                Check(
                    "stuck_requests",
                    "warning",
                    "Зависшие заявки",
                    f"Этап «Заявка», дата старше {days} дней: {len(nums)} поставок",
                    count=len(nums),
                    details=_limited(nums),
                )
            )

    source_titles = {SOURCES_BY_CODE[c].title for c in SOURCES_BY_CODE}
    calc_warnings = [w for w in warnings if not any(w.startswith(t + ":") for t in source_titles)]
    if calc_warnings:
        checks.append(
            Check(
                "calc_warnings",
                "info",
                "Предупреждения расчёта",
                "; ".join(calc_warnings[:5]),
                count=len(calc_warnings),
                details=_limited(calc_warnings),
            )
        )

    with Session(get_engine()) as s:
        overrides = {
            o.block: o for o in s.scalars(select(m.QualityOverride).where(m.QualityOverride.snapshot_id == snapshot_id))
        }
        override_list = [
            {"block": o.block, "comment": o.comment, "created_by": o.created_by, "created_at": o.created_at.isoformat()}
            for o in overrides.values()
        ]
    raw_blocked = {b for c in checks if c.severity in ("error", "warning") for b in c.blocks}
    blocked = sorted(raw_blocked - set(overrides))
    light: Literal["green", "yellow", "red"] = (
        "red"
        if any(c.severity == "error" for c in checks)
        else "yellow"
        if any(c.severity == "warning" for c in checks)
        else "green"
    )
    return QualityReport(snapshot_id, light, checks, blocked, override_list)
