"""Хранилище и конвейер обновления на PostgreSQL (проверка этапа 2: снапшот из папки = эталон)."""

from __future__ import annotations

import datetime as dt
import shutil
import threading
from pathlib import Path

import pandas as pd
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, func, select, text, update
from sqlalchemy.orm import Session

from app.calc.labels import CALC_ROW_RU, CS_BALANCE_RU, FBS_ROW_RU, STOCK_RU, to_ru
from app.connectors import files as f
from app.connectors.registry import SOURCES
from app.db import models as m
from app.db.store import read_frame, read_settings
from app.pipeline.refresh import RefreshBusyError, RefreshOptions, cleanup_snapshots, refresh, try_lock, unlock
from tests.calc.golden import compare_frames
from tests.conftest import EXPECTED, SNAPSHOT_TIME, SOURCES_DIR, sources_config

pytestmark = pytest.mark.db
NOW = SNAPSHOT_TIME
TOL_CALC = {c: 0.01 for c in ["Спрос_мес", "Спрос_день", "Факт_день", "Целевой_запас"]} | {
    "DOS_тек": 0.1,
    "DOS_с_пост": 0.1,
}
TOL_FBS = {c: 0.01 for c in ["Спрос_день", "Факт_день", "Спрос_основной", "Спрос_ФФ"]} | {
    "DOS_основной": 0.1,
    "DOS_ФФ": 0.1,
}


def _cfg(root: Path = SOURCES_DIR, **kw: object) -> object:
    return sources_config(root, stale_hours={s.code: 3 for s in SOURCES}, **kw)


def _refresh(engine: Engine, **kw: object) -> int:
    return refresh(engine, _cfg(), RefreshOptions(now=NOW, **kw))  # type: ignore[arg-type]


def _snapshot(engine: Engine, sid: int) -> tuple[m.Snapshot, dict[str, m.SourceLoad]]:
    with Session(engine) as s:
        snap = s.get_one(m.Snapshot, sid)
        loads = {x.source_code: x for x in s.scalars(select(m.SourceLoad).where(m.SourceLoad.snapshot_id == sid))}
        return snap, loads


def test_migration_matches_models(migrated: Engine) -> None:
    with migrated.connect() as conn:
        # если пользователь БД называется ecom, схема ecom — схема по умолчанию ("$user"); сравниваем явно
        conn.execute(text("SET search_path TO public"))
        ctx = MigrationContext.configure(conn, opts={"include_schemas": True, "version_table_schema": "ecom"})
        diff = [
            d
            for d in compare_metadata(ctx, m.Base.metadata)
            if not (d[0] == "remove_table" and d[1].name == "alembic_version")
        ]
    assert diff == []


def test_import_excel(imported: Engine) -> None:
    with imported.connect() as conn:
        values = read_settings(conn)
        assert values["plan_month"] == "2026-12-01" and values["min_demand_per_day"] == 0.2
        assert values["fbs_default_risk_dos"] == 14 and values["soh_in_cs_resource"] is False
        counts = {t: conn.execute(text(f"select count(*) from ecom.{t}")).scalar() for t in
                  ["ref_norm", "ref_location_share", "ref_warehouse", "ref_client", "ref_supply_status"]}  # fmt: skip
        assert counts == {"ref_norm": 16, "ref_location_share": 34, "ref_warehouse": 19, "ref_client": 4,
                          "ref_supply_status": 13}  # fmt: skip
        active = conn.execute(select(m.PlanVersion).where(m.PlanVersion.is_active.is_(True))).all()
        assert len(active) == 1
        assert conn.execute(select(func.count()).select_from(m.PlanLine)).scalar() == 1842 * 7


def test_full_refresh_equals_golden(engine: Engine, expected_frame) -> None:  # type: ignore[no-untyped-def]
    sid = _refresh(engine)
    snap, loads = _snapshot(engine, sid)
    assert snap.status == "ok", (snap.error_text, snap.warnings)
    assert all(ld.status == "ok" for ld in loads.values())
    # «Контроль» книги: строк и сумма по источникам остатков
    control = pd.read_parquet(EXPECTED / "control.parquet").set_index("Проверка")[["Строк", "Сумма"]].to_dict("index")
    with engine.connect() as conn:
        raw = read_frame(conn, "stock_raw", sid)
        for source, g in raw.groupby("source"):
            if str(source) in control:
                assert (len(g), g["qty"].sum()) == (control[str(source)]["Строк"], control[str(source)]["Сумма"])
        calc_row = read_frame(conn, "calc_row", sid)
        cs = read_frame(conn, "cs_balance", sid)
        fbs = read_frame(conn, "fbs_row", sid, order_by="position")
        stock = read_frame(conn, "stock", sid)
    problems = compare_frames(to_ru(calc_row, CALC_ROW_RU), expected_frame("calc_row"), ["Ключ"], TOL_CALC)
    problems += compare_frames(
        to_ru(cs, CS_BALANCE_RU), expected_frame("cs_balance"), ["Артикул"], {"Спрос_день_всего": 0.01}
    )
    problems += compare_frames(to_ru(fbs, FBS_ROW_RU), expected_frame("fbs_row"), ["Ключ"], TOL_FBS)
    exp_stock = expected_frame("stock")
    problems += compare_frames(to_ru(stock, STOCK_RU), exp_stock[exp_stock["Количество"] != 0],
                               list(STOCK_RU.values())[:11])  # fmt: skip
    assert not problems, "\n".join(problems)
    assert to_ru(fbs, FBS_ROW_RU)["Ключ"].tolist() == expected_frame("fbs_row")["Ключ"].tolist()


def test_partial_refresh_copies_other_sources(engine: Engine) -> None:
    first = _refresh(engine)
    second = _refresh(engine, sources=["FF_KZN"], trigger="file")
    snap, loads = _snapshot(engine, second)
    assert snap.base_snapshot_id == first and snap.status == "ok"
    assert loads["FF_KZN"].copied_from_snapshot_id is None
    assert all(ld.copied_from_snapshot_id == first for c, ld in loads.items() if c != "FF_KZN")
    _, loads1 = _snapshot(engine, first)
    assert loads["OZ_FBO"].source_ts == loads1["OZ_FBO"].source_ts  # исходное время источника сохраняется
    with engine.connect() as conn:
        a, b = read_frame(conn, "calc_row", first), read_frame(conn, "calc_row", second)
    pd.testing.assert_frame_equal(a, b)


def test_unchanged_file_is_not_reparsed(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    _refresh(engine)

    def boom(*_: object) -> None:
        raise AssertionError("файл не изменился — не должен перечитываться")

    import dataclasses

    from app.connectors.registry import SOURCES_BY_CODE

    spec = SOURCES_BY_CODE["CS"]
    patched = dataclasses.replace(spec, file=f.FileSpec(spec.file.file_name, boom))  # type: ignore[union-attr, arg-type]
    monkeypatch.setitem(SOURCES_BY_CODE, "CS", patched)
    sid = _refresh(engine, sources=["CS"])
    _, loads = _snapshot(engine, sid)
    assert loads["CS"].status == "ok" and loads["CS"].rows == 701


def test_missing_source_is_absent_not_zero(engine: Engine, tmp_path: Path) -> None:
    root = tmp_path / "src"
    shutil.copytree(SOURCES_DIR, root)
    for p in (root / "ff_exports").iterdir():
        p.unlink()
    sid = refresh(engine, _cfg(root), RefreshOptions(now=NOW))  # type: ignore[arg-type]
    snap, loads = _snapshot(engine, sid)
    assert snap.status == "partial"
    for code in ["FF_KZN", "FF_SPB", "FF_KRD", "FF_EKB"]:
        assert loads[code].status == "no_data" and loads[code].rows == 0
        assert "Файл не найден" in (loads[code].error_text or "")
    assert any("ФФ Казань" in w for w in snap.warnings)
    with engine.connect() as conn:
        raw = read_frame(conn, "stock_raw", sid)
    assert not (raw["platform"] == "ФФ").any()  # строк нет — а не «0»: статус источника объясняет почему


def test_recalc_uses_same_data_and_new_settings(engine: Engine) -> None:
    first = _refresh(engine)
    with engine.begin() as conn:
        conn.execute(update(m.Setting).where(m.Setting.key == "min_demand_per_day").values(value=1.0))
    second = refresh(engine, _cfg(), RefreshOptions(now=NOW, recalc_only=True, trigger="recalc"))  # type: ignore[arg-type]
    _, loads = _snapshot(engine, second)
    assert all(ld.copied_from_snapshot_id == first for ld in loads.values())
    with engine.connect() as conn:
        a, b = read_frame(conn, "calc_row", first), read_frame(conn, "calc_row", second)
        params = conn.execute(
            select(m.SnapshotParams.params).where(m.SnapshotParams.snapshot_id == second)
        ).scalar_one()
    assert (b["status"] == "0. Мало спроса").sum() > (a["status"] == "0. Мало спроса").sum()
    assert params["settings"]["min_demand_per_day"] == 1.0


def test_plan_month_missing_fails_snapshot_but_keeps_sources(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(update(m.Setting).where(m.Setting.key == "plan_month").values(value="2030-01-01"))
    sid = _refresh(engine)
    snap, loads = _snapshot(engine, sid)
    assert snap.status == "failed" and "2030-01" in (snap.error_text or "")
    assert loads["OZ_FBO"].rows == 8418
    with engine.connect() as conn:
        assert read_frame(conn, "calc_row", sid).empty


def test_only_one_refresh_at_a_time(engine: Engine) -> None:
    with engine.connect() as holder:
        assert try_lock(holder)
        try:
            with pytest.raises(RefreshBusyError):
                _refresh(engine)
        finally:
            unlock(holder)
            holder.commit()


def test_cleanup_keeps_daily_snapshot(engine: Engine) -> None:
    ids = [_refresh(engine, sources=["FF_KZN"]) for _ in range(3)]
    with engine.begin() as conn:
        for i, sid in enumerate(ids):
            conn.execute(update(m.Snapshot).where(m.Snapshot.id == sid).values(
                started_at=dt.datetime(2026, 1, 10, 9 + i)))  # fmt: skip
        deleted = cleanup_snapshots(conn, NOW, keep_days=90, keep_daily=True)
        left = conn.execute(select(m.Snapshot.id)).scalars().all()
    assert deleted == 2 and left == [ids[-1]]


def test_api_refresh_upload_and_snapshots(engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from app import config as app_config
    from app.main import create_app

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    app_config.get_settings.cache_clear()
    client = TestClient(create_app())
    first = _refresh(engine)

    with (SOURCES_DIR / "ff_exports" / "Остатки_ФФ_Казань.xlsx").open("rb") as fh:
        r = client.post("/api/files/upload/FF_KZN", files={"file": ("Остатки_ФФ_Казань.xlsx", fh)})
    assert r.status_code == 202, r.text
    sid = r.json()["snapshot_id"]
    for t in threading.enumerate():
        if t.name == f"refresh-{sid}":
            t.join(60)
    detail = client.get(f"/api/snapshots/{sid}").json()
    assert detail["trigger"] == "file" and detail["status"] in ("ok", "partial")
    kzn = next(x for x in detail["sources"] if x["source_code"] == "FF_KZN")
    assert kzn["rows"] == 256 and kzn["copied_from_snapshot_id"] is None and kzn["title"] == "ФФ Казань"
    assert [s["id"] for s in client.get("/api/snapshots").json()][:2] == [sid, first]

    assert client.post("/api/files/upload/OZ_FBO", files={"file": ("x.xlsx", b"x")}).status_code == 422
    assert client.post("/api/files/upload/FF_KZN", files={"file": ("x.csv", b"x")}).status_code == 422
    assert client.post("/api/refresh", json={"sources": ["NOPE"]}).status_code == 422
    assert client.get("/api/snapshots/999999").status_code == 404
    app_config.get_settings.cache_clear()
