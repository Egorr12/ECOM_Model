"""Параметры, справочники, план продаж и пользователи. Все изменения — в audit_log (до / после).

Права (ТЗ): planner — нормативы, доли, справочники, план, параметры расчёта; admin — пользователи, расписание,
пути и имена файлов, пороги источников, хранение.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Annotated, Any

import pandas as pd
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.deps import Admin, Planner, Viewer, clear_cache
from app.api.query import records
from app.api.tables import xlsx_response
from app.audit import audit
from app.auth import ROLES, hash_password
from app.calc.snapshot_io import refs_from_book
from app.config import get_settings
from app.db import models as m
from app.db.session import get_engine
from app.db.store import REF_TABLES, read_ref, read_settings, replace_ref, upsert_settings
from app.importer import BOOK_TABLES, plan_lines, read_workbook_tables, save_plan
from app.pipeline.config import source_config
from app.pipeline.refresh import RefreshBusyError, RefreshOptions, start_refresh_in_background
from app.settings_schema import PARAMS, PARAMS_BY_KEY, coerce, defaults

router = APIRouter(tags=["Настройки"])
ADMIN_KEYS = {"schedule", "retention", "source_file_names", "source_stale_hours"}
MAX_UPLOAD = 30 * 1024 * 1024


def start_recalc(user: str) -> int | None:
    """Пересчёт на данных последнего снапшота после правки настроек; None — если обновление уже идёт."""
    engine = get_engine()
    with engine.connect() as conn:
        cfg = source_config(get_settings(), read_settings(conn))
    try:
        return start_refresh_in_background(engine, cfg, RefreshOptions(trigger="recalc", recalc_only=True, user=user))
    except RefreshBusyError:
        return None


class ChangeOut(BaseModel):
    saved: bool = True
    recalc_snapshot_id: int | None = None
    message: str | None = None


def _recalc(recalc: bool, user: str) -> ChangeOut:
    if not recalc:
        return ChangeOut()
    sid = start_recalc(user)
    return ChangeOut(
        recalc_snapshot_id=sid, message=None if sid else "Сохранено; пересчёт не запущен — идёт обновление"
    )


# ---------------------------------------------------------------- параметры


@router.get("/settings")
def get_settings_list(_: Viewer) -> list[dict[str, Any]]:
    with get_engine().connect() as conn:
        values = defaults() | read_settings(conn)
    return [
        {
            "key": p.key,
            "label": p.label,
            "kind": p.kind,
            "value": values.get(p.key),
            "comment": p.comment,
            "in_workbook": p.in_workbook,
            "role": "admin" if p.key in ADMIN_KEYS else "planner",
        }
        for p in PARAMS
    ]


class SettingsIn(BaseModel):
    values: dict[str, Any]
    recalc: bool = False


@router.put("/settings", response_model=ChangeOut)
def put_settings(body: SettingsIn, user: Planner) -> ChangeOut:
    unknown = [k for k in body.values if k not in PARAMS_BY_KEY]
    if unknown:
        raise HTTPException(422, f"Неизвестные параметры: {', '.join(unknown)}")
    if any(k in ADMIN_KEYS for k in body.values) and not user.can("admin"):
        raise HTTPException(403, "Расписание, хранение, пути и пороги источников меняет администратор")
    try:
        new = {k: coerce(PARAMS_BY_KEY[k], v) for k, v in body.values.items()}
    except (ValueError, TypeError) as e:
        raise HTTPException(422, f"Неверное значение: {e}") from e
    with get_engine().begin() as conn:
        before = {k: v for k, v in read_settings(conn).items() if k in new}
        upsert_settings(conn, new, {k: PARAMS_BY_KEY[k].comment for k in new}, user.login)
        audit(conn, user.login, "settings_update", "setting", ",".join(new), before=before, after=new)
    return _recalc(body.recalc, user.login)


# ---------------------------------------------------------------- справочники

REF_LABELS = {
    "norm": (
        "Нормативы DOS",
        {
            "platform": "Площадка",
            "channel": "Канал",
            "abc": "ABC",
            "dos_target": "Цель DOS",
            "dos_risk": "Порог риска DOS",
            "dos_over": "Порог оверстока DOS",
        },
    ),
    "channel_share": ("Доли каналов", {"platform": "Площадка", "channel": "Канал", "share": "Доля"}),
    "location_share": (
        "Доли локаций",
        {"platform": "Площадка", "channel": "Канал", "location": "Локация", "share": "Доля", "served": "Обслуживается"},
    ),
    "warehouse": (
        "Склады",
        {
            "platform": "Площадка",
            "channel": "Канал",
            "warehouse_src": "Склад источника",
            "location": "Локация",
            "counted": "Учитывать",
        },
    ),
    "client": (
        "Клиенты 1С",
        {"client_1c": "Клиент 1С", "platform": "Площадка", "channel": "Канал", "location": "Локация"},
    ),
    "cluster_alias": ("Кластеры", {"platform": "Площадка", "cluster_src": "Кластер источника", "location": "Локация"}),
    "supply_status": ("Статусы поставок", {"platform": "Площадка", "status_src": "Статус источника", "stage": "Этап"}),
}
REQUIRED = {
    "norm": ["platform", "channel", "abc"],
    "channel_share": ["platform", "channel", "share"],
    "location_share": ["platform", "channel", "location", "share"],
    "warehouse": ["platform", "channel", "warehouse_src"],
    "client": ["client_1c", "platform", "channel"],
    "cluster_alias": ["platform", "cluster_src", "location"],
    "supply_status": ["platform", "status_src", "stage"],
}
NUMERIC = {"dos_target", "dos_risk", "dos_over", "share"}
BOOLEAN = {"served", "counted"}


@router.get("/refs")
def list_refs(_: Viewer) -> list[dict[str, Any]]:
    with get_engine().connect() as conn:
        return [
            {"name": n, "title": REF_LABELS[n][0], "columns": REF_LABELS[n][1], "rows": len(read_ref(conn, n))}
            for n in REF_TABLES
        ]


@router.get("/refs/{name}")
def get_ref(name: str, _: Viewer) -> list[dict[str, Any]]:
    if name not in REF_TABLES:
        raise HTTPException(404, f"Нет справочника {name}")
    with get_engine().connect() as conn:
        return records(read_ref(conn, name))


class RefIn(BaseModel):
    rows: list[dict[str, Any]]
    recalc: bool = False


def _validate_rows(name: str, rows: list[dict[str, Any]]) -> pd.DataFrame:
    cols = REF_TABLES[name][1]
    df = pd.DataFrame(rows, columns=cols)
    errors = []
    for i, r in enumerate(df.to_dict("records"), start=1):
        for c in REQUIRED[name]:
            if r[c] is None or (isinstance(r[c], float) and pd.isna(r[c])) or str(r[c]).strip() == "":
                errors.append(f"строка {i}: не заполнено «{REF_LABELS[name][1][c]}»")
        for c in NUMERIC & set(cols):
            if r[c] is not None and not (isinstance(r[c], float) and pd.isna(r[c])):
                try:
                    float(str(r[c]).replace(",", "."))
                except ValueError:
                    errors.append(f"строка {i}: «{REF_LABELS[name][1][c]}» — не число")
    if errors:
        raise HTTPException(422, "; ".join(errors[:20]))
    for c in NUMERIC & set(cols):
        df[c] = pd.to_numeric(df[c].astype(str).str.replace(",", "."), errors="coerce")
    for c in BOOLEAN & set(cols):
        df[c] = df[c].map(lambda v: v if isinstance(v, bool) else str(v).strip().lower() in ("да", "true", "1"))
    key = REQUIRED[name][:-1] if name in ("channel_share", "location_share", "supply_status") else REQUIRED[name]
    dup = df[df.duplicated(key, keep=False)]
    if len(dup):
        raise HTTPException(422, f"Повторяются строки по ключу {', '.join(key)}: {records(dup.head(3)[key])}")
    return df


@router.put("/refs/{name}", response_model=ChangeOut)
def put_ref(name: str, body: RefIn, user: Planner) -> ChangeOut:
    if name not in REF_TABLES:
        raise HTTPException(404, f"Нет справочника {name}")
    df = _validate_rows(name, body.rows)
    with get_engine().begin() as conn:
        before = records(read_ref(conn, name))
        replace_ref(conn, name, df)
        audit(conn, user.login, "ref_replace", f"ref_{name}", len(df), before=before, after=records(df))
    return _recalc(body.recalc, user.login)


@router.get("/refs/export/xlsx")
def export_refs(_: Viewer) -> Any:
    """Все справочники одним файлом — в формате листа «Параметры» книги (для правки и обратной загрузки)."""
    with get_engine().connect() as conn:
        sheets = []
        for name, (title, labels) in REF_LABELS.items():
            df = read_ref(conn, name).rename(columns=labels)
            for c in df.columns:
                if pd.api.types.is_bool_dtype(df[c].dtype):
                    df[c] = df[c].map({True: "Да", False: "Нет"})
            sheets.append((title, df))
    return xlsx_response(sheets, "Справочники_ECOM.xlsx")


@router.post("/refs/import", response_model=ChangeOut)
async def import_refs(
    user: Planner, file: Annotated[UploadFile, File()], recalc: Annotated[bool, Form()] = False
) -> ChangeOut:
    """Справочники из xlsx: книга ECOM_Монитор.xlsx (таблицы tbl…) или файл из «экспорта» (листы по названиям)."""
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "Файл больше 30 МБ")
    tmp = get_settings().data_dir / "uploads" / "refs"
    tmp.mkdir(parents=True, exist_ok=True)
    path = tmp / Path(file.filename or "refs.xlsx").name
    path.write_bytes(data)
    try:
        tables = read_workbook_tables(path)
        if not any(t in tables for t in BOOK_TABLES.values()):
            book = pd.read_excel(io.BytesIO(data), sheet_name=None, dtype=object)
            by_title = {REF_LABELS[n][0]: BOOK_TABLES[f"ref_{n}"] for n in REF_LABELS}
            tables = {by_title[t]: df for t, df in book.items() if t in by_title}
    except Exception as e:
        raise HTTPException(422, f"Не удалось прочитать файл: {e.__class__.__name__}") from e
    found = {stem for stem, t in BOOK_TABLES.items() if t in tables}
    if not found:
        raise HTTPException(422, "В файле нет ни одного справочника (tblНормативы, tblСклады … или листов экспорта)")

    def read(stem: str) -> pd.DataFrame:
        if stem in found:
            return tables[BOOK_TABLES[stem]]
        if stem == "channel_orders_db":
            return pd.DataFrame(columns=["Площадка", "Артикул", "Склад", "Шт"])
        return pd.DataFrame(columns=list(REF_LABELS[stem.removeprefix("ref_")][1].values()))

    refs = refs_from_book(read)
    with get_engine().begin() as conn:
        for stem in sorted(found):
            name = stem.removeprefix("ref_")
            df = _validate_rows(name, records(getattr(refs, name)))
            before = records(read_ref(conn, name))
            replace_ref(conn, name, df)
            audit(conn, user.login, "ref_import", f"ref_{name}", file.filename, before=before, after=records(df))
    return _recalc(recalc, user.login)


# ---------------------------------------------------------------- план продаж


@router.get("/plan/versions")
def plan_versions(_: Viewer) -> list[dict[str, Any]]:
    with Session(get_engine()) as s:
        rows = s.scalars(select(m.PlanVersion).order_by(m.PlanVersion.id.desc())).all()
        return [
            {
                "id": v.id,
                "name": v.name,
                "file_name": v.file_name,
                "uploaded_by": v.uploaded_by,
                "uploaded_at": v.uploaded_at,
                "is_active": v.is_active,
                "months": v.months,
            }
            for v in rows
        ]


@router.post("/plan/upload")
async def upload_plan(
    user: Planner,
    file: Annotated[UploadFile, File(description="xlsx: Маркетплейс, Артикул, Наименование, ГГГГ-ММ…")],
    name: Annotated[str | None, Form()] = None,
    activate: Annotated[bool, Form()] = False,
) -> dict[str, Any]:
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "Файл больше 30 МБ")
    try:
        book = pd.read_excel(io.BytesIO(data), sheet_name=None, dtype=object, header=None)
    except Exception as e:
        raise HTTPException(422, f"Не удалось прочитать xlsx ({e.__class__.__name__})") from e
    wide = None
    for _sheet, raw in book.items():  # шапка — первая строка, где есть «Маркетплейс» и «Артикул»
        for i in range(min(len(raw), 30)):
            header = [str(v).strip() for v in raw.iloc[i].tolist()]
            if "Маркетплейс" in header and "Артикул" in header:
                wide = raw.iloc[i + 1 :].set_axis(header, axis=1)
                break
        if wide is not None:
            break
    if wide is None:
        raise HTTPException(422, "Не найдена шапка с колонками «Маркетплейс» и «Артикул»")
    lines, months, dropped = plan_lines(wide)
    if not months:
        raise HTTPException(422, "Нет колонок месяцев вида ГГГГ-ММ")
    with get_engine().begin() as conn:
        vid = save_plan(conn, lines, months, name or f"Загрузка {file.filename}", file.filename, user.login, activate)
        audit(
            conn,
            user.login,
            "plan_upload",
            "plan_version",
            vid,
            after={"rows": len(lines), "months": months, "active": activate},
        )
    return {"id": vid, "rows": len(lines), "months": months, "skipped_rows": dropped, "active": activate}


@router.post("/plan/{version_id}/activate", response_model=ChangeOut)
def activate_plan(version_id: int, user: Planner, recalc: bool = True) -> ChangeOut:
    with get_engine().begin() as conn:
        exists = conn.execute(select(m.PlanVersion.id).where(m.PlanVersion.id == version_id)).scalar()
        if exists is None:
            raise HTTPException(404, f"Нет версии плана {version_id}")
        before = conn.execute(select(m.PlanVersion.id).where(m.PlanVersion.is_active.is_(True))).scalar()
        conn.execute(update(m.PlanVersion).values(is_active=False))
        conn.execute(update(m.PlanVersion).where(m.PlanVersion.id == version_id).values(is_active=True))
        audit(conn, user.login, "plan_activate", "plan_version", version_id, before=before, after=version_id)
    return _recalc(recalc, user.login)


# ---------------------------------------------------------------- пользователи


class UserIn(BaseModel):
    login: str = Field(min_length=2, max_length=100, pattern=r"^[A-Za-z0-9._-]+$")
    name: str | None = None
    role: str
    password: str


class UserPatch(BaseModel):
    name: str | None = None
    role: str | None = None
    active: bool | None = None
    password: str | None = None


def _user_out(u: m.AppUser) -> dict[str, Any]:
    return {"id": u.id, "login": u.login, "name": u.name, "role": u.role, "active": u.active}


@router.get("/users")
def list_users(_: Admin) -> list[dict[str, Any]]:
    with Session(get_engine()) as s:
        return [_user_out(u) for u in s.scalars(select(m.AppUser).order_by(m.AppUser.login))]


@router.post("/users", status_code=201)
def create_user(body: UserIn, admin: Admin) -> dict[str, Any]:
    if body.role not in ROLES:
        raise HTTPException(422, f"Роль — одна из {', '.join(ROLES)}")
    try:
        ph = hash_password(body.password)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    with Session(get_engine()) as s:
        if s.scalar(select(m.AppUser.id).where(m.AppUser.login == body.login)):
            raise HTTPException(409, f"Логин {body.login} уже занят")
        u = m.AppUser(login=body.login, name=body.name, role=body.role, password_hash=ph, active=True)
        s.add(u)
        s.commit()
        out = _user_out(u)
    with get_engine().begin() as conn:
        audit(
            conn,
            admin.login,
            "user_create",
            "app_user",
            out["id"],
            after={k: out[k] for k in ("login", "name", "role")},
        )
    return out


@router.patch("/users/{user_id}")
def patch_user(user_id: int, body: UserPatch, admin: Admin) -> dict[str, Any]:
    with Session(get_engine()) as s:
        u = s.get(m.AppUser, user_id)
        if u is None:
            raise HTTPException(404, "Нет такого пользователя")
        before = _user_out(u)
        if body.role is not None:
            if body.role not in ROLES:
                raise HTTPException(422, f"Роль — одна из {', '.join(ROLES)}")
            u.role = body.role
        if body.name is not None:
            u.name = body.name
        if body.active is not None:
            if u.id == admin.id and not body.active:
                raise HTTPException(422, "Нельзя отключить самого себя")
            u.active = body.active
        if body.password is not None:
            try:
                u.password_hash = hash_password(body.password)
            except ValueError as e:
                raise HTTPException(422, str(e)) from e
        s.commit()
        after = _user_out(u)
    with get_engine().begin() as conn:
        audit(
            conn,
            admin.login,
            "user_update",
            "app_user",
            user_id,
            before=before,
            after={**after, **({"password": "изменён"} if body.password else {})},
        )
    clear_cache()
    return after
