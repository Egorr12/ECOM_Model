"""Табличные эндпоинты: расчёт, сток, FBS, ЦС, поставки — фильтры, группировка до 3 уровней, итоги с сервера,
сортировка, страницы; и выгрузка любой из этих таблиц в xlsx с теми же фильтрами."""

from __future__ import annotations

import datetime as dt
import io
from collections.abc import Callable
from typing import Annotated, Any
from urllib.parse import quote

import pandas as pd
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from pydantic import BaseModel

from app.api.deps import SnapshotId, Viewer, frame
from app.api.query import Ratio, TableSpec, apply_filters, parse_filters, run_table, sort_frame
from app.calc.labels import CALC_ROW_RU, CS_BALANCE_RU, FBS_ROW_RU, STOCK_RU

router = APIRouter(tags=["Таблицы"])

SUPPLY_RU = {
    "platform": "Площадка",
    "supply_no": "Номер",
    "status_src": "Статус источника",
    "stage": "Этап",
    "location": "Локация",
    "warehouse": "Склад",
    "planned_date": "Дата",
    "age_days": "Возраст, дн",
    "article": "Артикул",
    "name": "Наименование",
    "qty": "Количество",
    "remaining": "Осталось принять",
}


def _calc(sid: int) -> pd.DataFrame:
    df = frame("calc_row", sid)
    df["_target_exact"] = df["demand_day_exact"] * df["dos_target"]
    # коробов: потребность и «можно с ЦС» уже кратны коробу, поэтому деление даёт целые коробы
    df["boxes_need"] = df["need_rounded"] / df["pack_qty"]
    df["boxes_can"] = df["can_from_cs"] / df["pack_qty"]
    return df


def _supplies(sid: int) -> pd.DataFrame:
    df = frame("supply_raw", sid)
    names = frame("sku", sid)[["article", "name"]]
    return df.merge(names, on="article", how="left")


CALC = TableSpec(
    name="calc",
    filters=(
        "platform",
        "channel",
        "location",
        "article",
        "status",
        "action",
        "abc",
        "product_category",
        "cat_mp",
        "status_1c",
        "cs_limited",
    ),
    groups=(
        "platform",
        "channel",
        "location",
        "article",
        "status",
        "action",
        "abc",
        "product_category",
        "cat_mp",
        "status_1c",
    ),
    # штуки — сумма показанных (округлённых) значений, как сумма колонки в Excel (контрольные цифры ТЗ);
    # DOS и взвешенная цель — по точному спросу (так считает книга, Э1-2)
    sums=(
        "available",
        "in_transit",
        "requested",
        "to_ship",
        "stock_with_inbound",
        "demand_month",
        "demand_day",
        "demand_day_exact",
        "fact_day",
        "target_stock",
        "_target_exact",
        "need",
        "need_rounded",
        "can_from_cs",
        "boxes_need",
        "boxes_can",
        "cs_limited",
    ),
    ratios={
        "dos_now": Ratio("available", "demand_day_exact"),
        "dos_inbound": Ratio("stock_with_inbound", "demand_day_exact"),
        "dos_target": Ratio("_target_exact", "demand_day_exact"),
    },
    hidden=("demand_day_exact", "_target_exact"),
)
STOCK = TableSpec(
    name="stock",
    filters=(
        "platform",
        "channel",
        "location",
        "warehouse",
        "article",
        "indicator",
        "physical",
        "source",
        "abc",
        "status_1c",
    ),
    groups=("platform", "channel", "location", "warehouse", "indicator", "source", "article", "abc", "physical"),
    sums=("qty",),
)
FBS = TableSpec(
    name="fbs",
    filters=("platform", "article", "signal", "needs_cover", "abc", "status_1c", "cat_mp"),
    groups=("platform", "signal", "needs_cover", "abc", "status_1c", "cat_mp"),
    # ЦС свободно не суммируется: у одного артикула он повторяется на каждой площадке
    sums=(
        "fbs_dmd",
        "fbs_ff",
        "demand_day",
        "fact_day",
        "main_available",
        "main_demand",
        "ff_available",
        "ff_demand",
        "ref_7d",
    ),
    ratios={"dos_main": Ratio("main_available", "main_demand"), "dos_ff": Ratio("ff_available", "ff_demand")},
)
CS = TableSpec(
    name="cs",
    filters=("article", "cs_status", "status_1c", "abc_ozon", "abc_wb", "abc_ym"),
    groups=("cs_status", "status_1c", "abc_ozon", "abc_wb", "abc_ym"),
    sums=(
        "cs_free",
        "cs_reserved",
        "soh",
        "in_production",
        "cs_resource",
        "fbs_dmd_ozon",
        "fbs_dmd_wb",
        "fbs_dmd_ym",
        "need_ozon",
        "need_wb",
        "need_ym",
        "need_ff",
        "need_total",
        "cs_deficit",
        "cs_after",
        "network_available",
        "network_inbound",
        "demand_day_total",
        "stock_total",
    ),
    ratios={
        "dos_cs": Ratio("cs_resource", "demand_day_total"),
        "dos_network": Ratio("stock_total", "demand_day_total"),
    },
)
SUPPLIES = TableSpec(
    name="supplies",
    filters=("platform", "stage", "status_src", "location", "warehouse", "supply_no", "article"),
    groups=("platform", "stage", "status_src", "location", "warehouse", "supply_no", "article"),
    sums=("qty", "remaining"),
    search=("article", "name", "supply_no"),
)

VIEWS: dict[str, tuple[TableSpec, Callable[[int], pd.DataFrame], dict[str, str], str]] = {
    "calc": (CALC, _calc, CALC_ROW_RU, "Расчёт"),
    "stock": (STOCK, lambda sid: frame("stock", sid), STOCK_RU, "Сток"),
    "fbs": (FBS, lambda sid: frame("fbs_row", sid), FBS_ROW_RU, "FBS"),
    "cs": (CS, lambda sid: frame("cs_balance", sid), CS_BALANCE_RU, "ЦС"),
    "supplies": (SUPPLIES, _supplies, SUPPLY_RU, "Поставки"),
}


class TableOut(BaseModel):
    snapshot_id: int
    total_rows: int
    offset: int
    limit: int
    group_by: list[str]
    totals: dict[str, Any]
    groups: list[dict[str, Any]]
    rows: list[dict[str, Any]]


def _endpoint(view: str, default_sort: str | None) -> Callable[..., TableOut]:
    spec, loader, _, title = VIEWS[view]

    def handler(
        request: Request,
        sid: SnapshotId,
        _: Viewer,
        group_by: Annotated[str | None, Query(description="до 3 колонок через запятую")] = None,
        sort: Annotated[str | None, Query(description="колонки через запятую, «-» — по убыванию")] = default_sort,
        offset: int = 0,
        limit: int = 500,
        q: Annotated[str | None, Query(description="поиск по артикулу и наименованию")] = None,
    ) -> TableOut:
        res = run_table(
            loader(sid), spec, request.query_params, group_by=group_by, sort=sort, offset=offset, limit=limit, q=q
        )
        return TableOut(snapshot_id=sid, **res.__dict__)

    handler.__doc__ = (
        f"{title}: фильтры — повторяющиеся параметры ({', '.join(spec.filters)}), например ?platform=Ozon&platform=WB. "
        f"Группировка: {', '.join(spec.groups)}. Итоги считает сервер: штуки — сумма, DOS — сумма на сумму."
    )
    return handler


router.add_api_route(
    "/calc", _endpoint("calc", "platform,channel,location,article"), methods=["GET"], response_model=TableOut
)
router.add_api_route("/stock", _endpoint("stock", None), methods=["GET"], response_model=TableOut)
router.add_api_route("/fbs", _endpoint("fbs", None), methods=["GET"], response_model=TableOut)
router.add_api_route("/cs", _endpoint("cs", None), methods=["GET"], response_model=TableOut)
router.add_api_route(
    "/supplies", _endpoint("supplies", "platform,stage,planned_date"), methods=["GET"], response_model=TableOut
)


def xlsx_response(sheets: list[tuple[str, pd.DataFrame]], file_name: str) -> StreamingResponse:
    wb = Workbook(write_only=True)
    for title, df in sheets:
        ws = wb.create_sheet(title[:31])
        ws.append([str(c) for c in df.columns])
        for row in df.itertuples(index=False, name=None):
            ws.append(
                [
                    None
                    if (isinstance(v, float) and pd.isna(v)) or v is pd.NA
                    else (v.to_pydatetime() if isinstance(v, pd.Timestamp) else v)
                    for v in row
                ]
            )
    buf = io.BytesIO()
    wb.save(buf)
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(file_name)}"}
    return StreamingResponse(
        iter([buf.getvalue()]),
        headers=headers,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@router.get("/export/table", response_class=StreamingResponse)
def export_table(
    request: Request,
    sid: SnapshotId,
    _: Viewer,
    view: Annotated[str, Query(description="calc | stock | fbs | cs | supplies")],
    sort: str | None = None,
    q: str | None = None,
) -> StreamingResponse:
    """Текущая таблица экрана в xlsx — с теми же фильтрами, русскими заголовками и листом с параметрами выгрузки."""
    if view not in VIEWS:
        raise HTTPException(422, f"Неизвестная таблица {view}; доступны: {', '.join(VIEWS)}")
    spec, loader, labels, title = VIEWS[view]
    filters = parse_filters(request.query_params, spec)
    df = sort_frame(apply_filters(loader(sid), filters, q, spec), sort)
    cols = [c for c in labels if c in df.columns]
    out = df[cols].rename(columns=labels)
    for c in out.columns:
        if pd.api.types.is_bool_dtype(out[c].dtype):
            out[c] = out[c].map({True: "Да", False: "Нет"})
    params = pd.DataFrame(
        [
            ["Снапшот", sid],
            ["Выгружено", dt.datetime.now().strftime("%d.%m.%Y %H:%M")],
            ["Строк", len(out)],
            *[[k, ", ".join(v)] for k, v in filters.items()],
            *([["Поиск", q]] if q else []),
        ],
        columns=["Параметр", "Значение"],
    )
    return xlsx_response([(title, out), ("Параметры выгрузки", params)], f"{title}_снапшот_{sid}.xlsx")
