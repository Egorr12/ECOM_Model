"""Контрактные тесты Backend API на снапшоте 26.11 (PostgreSQL): вход и роли, CSRF, таблицы с итогами
«сумма на сумму», пульт, контроль, карточка SKU, S&OE, выгрузка xlsx, настройки, справочники, план, пользователи,
решения и блокировки качества."""

from __future__ import annotations

import io
import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text

from app import config as app_config
from app.api.deps import clear_cache
from app.auth import CSRF_COOKIE, CSRF_HEADER, hash_password, make_session_token
from app.db import models as m
from app.pipeline.refresh import RefreshOptions, refresh
from tests.conftest import EXPECTED, FIXTURES, SNAPSHOT_TIME, SOURCES_DIR, sources_config

pytestmark = pytest.mark.db
SECRET = "test-secret-" + "x" * 40
PASSWORDS = {"admin1": "admin-password-1", "plan1": "planner-password-1", "view1": "viewer-password-1"}
ROLES = {"admin1": "admin", "plan1": "planner", "view1": "viewer"}


@pytest.fixture(scope="module")
def api(imported: Engine, tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    import os

    old_secret, old_data = os.environ.get("APP_SECRET"), os.environ.get("DATA_DIR")
    os.environ["APP_SECRET"] = SECRET
    os.environ["DATA_DIR"] = str(tmp_path_factory.mktemp("data"))
    app_config.get_settings.cache_clear()
    clear_cache()
    with imported.begin() as conn:
        conn.execute(text("TRUNCATE ecom.snapshot, ecom.source_payload, ecom.decision, ecom.audit_log CASCADE"))
        saved = conn.execute(text("SELECT key, value FROM ecom.setting")).all()
        # данные среза 26.11 при пересчёте «сейчас» устарели бы; блокировки по свежести проверяются отдельно
        conn.execute(text("UPDATE ecom.setting SET value = '{}'::jsonb WHERE key = 'source_stale_hours'"))
        for login, role in ROLES.items():
            conn.execute(text("DELETE FROM ecom.app_user WHERE login = :l"), {"l": login})
            conn.execute(text("INSERT INTO ecom.app_user (login, name, role, password_hash, active) VALUES (:l, :n, :r, :h, true)"),
                         {"l": login, "n": login.title(), "r": role, "h": hash_password(PASSWORDS[login])})  # fmt: skip
    sid = refresh(imported, sources_config(), RefreshOptions(now=SNAPSHOT_TIME))
    from app.main import create_app

    yield {"engine": imported, "sid": sid, "app": create_app()}
    with imported.begin() as conn:
        for key, value in saved:
            conn.execute(
                text("UPDATE ecom.setting SET value = CAST(:v AS jsonb) WHERE key = :k"),
                {"k": key, "v": json.dumps(value)},
            )
        conn.execute(text("UPDATE ecom.plan_version SET is_active = (id = (SELECT min(id) FROM ecom.plan_version))"))
    for k, v in (("APP_SECRET", old_secret), ("DATA_DIR", old_data)):
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    app_config.get_settings.cache_clear()
    clear_cache()


def client(api: dict[str, Any], login: str | None = None) -> TestClient:
    c = TestClient(api["app"])
    if login:
        r = c.post("/api/auth/login", json={"login": login, "password": PASSWORDS[login]})
        assert r.status_code == 200, r.text
        c.headers[CSRF_HEADER] = c.cookies[CSRF_COOKIE]
    return c


def wait(sid: int) -> None:
    for t in threading.enumerate():
        if t.name == f"refresh-{sid}":
            t.join(120)


# ------------------------------------------------------------------ вход, роли, CSRF


def test_auth_required_and_login_flow(api: dict[str, Any]) -> None:
    anon = client(api)
    assert anon.get("/api/calc").status_code == 401
    assert anon.get("/api/health").status_code == 200  # health — без входа
    assert anon.post("/api/auth/login", json={"login": "view1", "password": "wrong-password"}).status_code == 401
    c = client(api, "view1")
    me = c.get("/api/auth/me").json()
    assert me["role"] == "viewer" and me["login"] == "view1"
    assert c.cookies.get("ecom_session") and "httponly" in str(anon.post("/api/auth/login", json={
        "login": "view1", "password": PASSWORDS["view1"]}).headers.get("set-cookie", "")).lower()  # fmt: skip
    assert c.post("/api/auth/logout").status_code == 204
    with api["engine"].connect() as conn:
        actions = conn.execute(text("SELECT action FROM ecom.audit_log WHERE \"user\" = 'view1'")).scalars().all()
    assert {"login", "login_failed", "logout"} <= set(actions)


def test_roles(api: dict[str, Any]) -> None:
    v, p = client(api, "view1"), client(api, "plan1")
    assert v.post("/api/refresh", json={"recalc_only": True}).status_code == 403
    assert v.get("/api/users").status_code == 403 and p.get("/api/users").status_code == 403
    assert client(api, "admin1").get("/api/users").status_code == 200


def test_csrf_required_for_changes(api: dict[str, Any]) -> None:
    p = client(api, "plan1")
    del p.headers[CSRF_HEADER]
    r = p.put("/api/settings", json={"values": {"min_demand_per_day": 0.2}})
    assert r.status_code == 403 and "CSRF" in r.json()["detail"]


def test_forged_or_expired_session(api: dict[str, Any]) -> None:
    c = TestClient(api["app"])
    c.cookies.set("ecom_session", make_session_token(1, "другой-секрет-" + "y" * 40))
    assert c.get("/api/auth/me").status_code == 401
    c.cookies.set("ecom_session", make_session_token(1, SECRET, now=0))  # истёк в 1970
    assert c.get("/api/auth/me").status_code == 401


def test_login_rate_limit(api: dict[str, Any]) -> None:
    c = TestClient(api["app"])
    codes = [
        c.post("/api/auth/login", json={"login": "nobody-x", "password": "bad-password"}).status_code for _ in range(6)
    ]
    assert codes == [401] * 5 + [429]


# ------------------------------------------------------------------ таблицы и итоги


def test_calc_totals_match_spec_control_figures(api: dict[str, Any]) -> None:
    v = client(api, "view1")
    want = {("Ozon", "FBO"): (326_574, 7177.01, 61_806, 40_608), ("WB", "FBO"): (129_528, 1689.51, 1_425, 1_150),
            ("ФФ", "ФФ"): (107_637, 3331.97, 23_833, 17_784), ("ЯМ", "FBY"): (34_136, 504.25, 3_033, 2_622)}  # fmt: skip
    r = v.get("/api/calc", params={"group_by": "platform,channel", "limit": 1}).json()
    assert r["total_rows"] == 13_909 and r["totals"]["rows"] == 13_909
    for g in r["groups"]:
        a, d, n, c = want[(g["platform"], g["channel"])]
        assert (g["available"], g["need_rounded"], g["can_from_cs"]) == (a, n, c)
        assert g["demand_day"] == pytest.approx(d, abs=0.01)
    assert "demand_day_exact" not in r["rows"][0] and "_target_exact" not in r["rows"][0]
    oz = next(g for g in r["groups"] if g["platform"] == "Ozon")
    assert oz["boxes_need"] == int(oz["boxes_need"]) and 0 < oz["boxes_can"] <= oz["boxes_need"]


def test_group_dos_is_sum_over_sum_not_average(api: dict[str, Any]) -> None:
    exp = pd.read_parquet(EXPECTED / "calc_row.parquet")
    oz = exp[(exp["Площадка"] == "Ozon") & (exp["Канал"] == "FBO") & (exp["Статус"] != "0. Нет спроса")]
    r = client(api, "view1").get("/api/calc", params={"platform": "Ozon", "channel": "FBO", "limit": 1}).json()
    exact = r["totals"]["available"] / (oz["Спрос_мес"].sum() / 31)
    assert r["totals"]["dos_now"] == pytest.approx(exact, abs=0.1)
    assert abs(r["totals"]["dos_now"] - oz["DOS_тек"].mean()) > 1  # среднее по строкам дало бы другое число
    assert r["totals"]["skus"] < r["totals"]["rows"]  # «уникальных SKU» и «позиций» — разные счётчики


def test_filters_sort_paging_and_validation(api: dict[str, Any]) -> None:
    v = client(api, "view1")
    r = v.get("/api/calc", params=[("status", "2. Риск"), ("status", "1. Нет в наличии"), ("sort", "-need_rounded"),
                                   ("limit", 10), ("offset", 5)]).json()  # fmt: skip
    assert r["total_rows"] == 711 + 1916 and len(r["rows"]) == 10
    needs = [x["need_rounded"] for x in r["rows"]]
    assert needs == sorted(needs, reverse=True)
    assert v.get("/api/calc", params={"color": "red"}).status_code == 422
    assert v.get("/api/calc", params={"group_by": "platform,channel,location,article"}).status_code == 422
    assert v.get("/api/calc", params={"sort": "nope"}).status_code == 422
    assert v.get("/api/calc", params={"q": "m561311"}).json()["totals"]["skus"] == 1
    assert v.get("/api/calc", params={"cs_limited": "да"}).json()["total_rows"] == 346


def test_other_tables(api: dict[str, Any]) -> None:
    v = client(api, "view1")
    assert v.get("/api/stock", params={"limit": 1}).json()["totals"]["qty"] == 1_514_248
    fbs = v.get("/api/fbs", params={"group_by": "platform,signal", "limit": 1}).json()
    got = {(g["platform"], g["signal"]): g["rows"] for g in fbs["groups"]}
    assert got[("Ozon", "1. Закончился, есть на ЦС")] == 173 and got[("ЯМ", "2. Закончился, нет на ЦС")] == 4
    assert "cs_free" not in fbs["totals"]  # ЦС не суммируется по площадкам
    cs = v.get("/api/cs", params={"limit": 1}).json()["totals"]
    assert (cs["rows"], cs["cs_free"], cs["need_total"], cs["cs_deficit"]) == (515, 552_222, 90_097, 23_292)
    sup = v.get("/api/supplies", params={"platform": "ЯМ", "limit": 1}).json()
    assert sup["total_rows"] == 154 and sup["totals"]["remaining"] == 7350 and "name" in sup["rows"][0]


def test_export_table_xlsx(api: dict[str, Any]) -> None:
    r = client(api, "view1").get("/api/export/table", params={"view": "calc", "platform": "ЯМ", "sort": "article"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/vnd.openxmlformats")
    wb = openpyxl.load_workbook(io.BytesIO(r.content), read_only=True)
    rows = list(wb["Расчёт"].iter_rows(values_only=True))
    assert rows[0][:5] == ("Ключ", "Площадка", "Канал", "Локация", "Артикул")
    assert {x[1] for x in rows[1:]} == {"ЯМ"} and "Параметры выгрузки" in wb.sheetnames
    assert client(api, "view1").get("/api/export/table", params={"view": "nope"}).status_code == 422


# ------------------------------------------------------------------ пульт, контроль, SKU, S&OE


def test_dashboard(api: dict[str, Any]) -> None:
    d = client(api, "view1").get("/api/dashboard").json()
    assert [(c["platform"], c["channel"]) for c in d["cards"]] == [
        ("Ozon", "FBO"),
        ("WB", "FBO"),
        ("ЯМ", "FBY"),
        ("ФФ", "ФФ"),
    ]
    assert d["cards"][0]["available"] == 326_574 and d["cards"][0]["dos_target"] == 35.0
    assert sum(x["rows"] for x in d["status_matrix"]) == 13_909
    assert d["cs"]["cs_deficit"] == 23_292 and d["cs"]["skus_deficit"] == 24
    assert d["snapshot"]["id"] == api["sid"] and d["quality"]["light"] in ("green", "yellow")
    assert any(t["platform"] == "Ozon" for t in d["dos_trend"])


def test_control_checks_on_real_snapshot(api: dict[str, Any]) -> None:
    c = client(api, "view1").get("/api/control").json()
    assert len(c["sources"]) == 22 and all(s["status"] == "ok" for s in c["sources"])
    codes = {x["code"]: x for x in c["checks"]}
    # в книге 13: ещё 4 артикула она насчитала по нулевым строкам д_Сток, которых нет во входе (Э1-1)
    assert codes["article_not_in_ref"]["count"] == 9
    assert "M512302-DEF" in codes["article_not_in_ref"]["details"]
    assert codes["stuck_requests"]["count"] > 0  # в снапшоте 26.11 есть таймслоты от 08.09 (ТЗ)
    assert "unmapped_warehouse" not in codes and c["blocked"] == []


def test_sku_card_search_and_soe(api: dict[str, Any]) -> None:
    v = client(api, "view1")
    card = v.get("/api/sku/m561311").json()
    assert card["article"] == "M561311" and card["attributes"]["status_1c"] == "Основной ассортимент"
    assert card["cs"]["cs_status"] == "2. ЦС не хватает" and len(card["calc_rows"]) > 10
    assert card["history"] and card["stock_by_warehouse"]
    assert v.get("/api/sku/M000000").status_code == 404
    found = v.get("/api/sku", params={"q": "LOCO"}).json()
    assert found and all("LOCO" in (f["name"] or "").upper() for f in found)
    soe = v.get("/api/soe", params={"from": "2026-11-01"}).json()
    assert soe["days"][0]["date"] == "2026-11-26" and soe["cs"][0]["cs_deficit"] == 23_292


# ------------------------------------------------------------------ настройки, справочники, план, пользователи


def test_settings_change_with_audit_and_recalc(api: dict[str, Any]) -> None:
    p = client(api, "plan1")
    items = {x["key"]: x for x in p.get("/api/settings").json()}
    assert items["min_demand_per_day"]["value"] == 0.2 and items["schedule"]["role"] == "admin"
    assert items["fbs_cover_first"]["value"] is False and items["clip_negative_stock"]["value"] is False
    assert p.put("/api/settings", json={"values": {"schedule": {"api": "0 * * * *"}}}).status_code == 403
    assert p.put("/api/settings", json={"values": {"nope": 1}}).status_code == 422
    r = p.put("/api/settings", json={"values": {"fbs_cover_first": True}, "recalc": True}).json()
    assert r["recalc_snapshot_id"]
    wait(r["recalc_snapshot_id"])
    fbs = client(api, "view1").get("/api/fbs", params={"snapshot": r["recalc_snapshot_id"], "limit": 3}).json()["rows"]
    assert fbs[0]["needs_cover"] is True  # Р1 переключается параметром
    with api["engine"].connect() as conn:
        a = conn.execute(select(m.AuditLog).where(m.AuditLog.action == "settings_update")
                         .order_by(m.AuditLog.id.desc())).first()  # fmt: skip
    assert a is not None and a.before == {"fbs_cover_first": False} and a.after == {"fbs_cover_first": True}
    p.put("/api/settings", json={"values": {"fbs_cover_first": False}})


def test_refs_edit_validate_export_import(api: dict[str, Any]) -> None:
    p = client(api, "plan1")
    rows = p.get("/api/refs/supply_status").json()
    assert len(rows) == 13
    bad = p.put(
        "/api/refs/supply_status", json={"rows": [*rows, {"platform": "ЯМ", "status_src": "", "stage": "Заявка"}]}
    )
    assert bad.status_code == 422 and "не заполнено" in bad.json()["detail"]
    dup = p.put("/api/refs/supply_status", json={"rows": [*rows, rows[0]]})
    assert dup.status_code == 422
    ok = p.put("/api/refs/supply_status", json={"rows": [*rows, {"platform": "ЯМ", "status_src": "NEED_PREPARATION",
                                                                  "stage": "Заявка"}]})  # fmt: skip
    assert ok.status_code == 200 and len(p.get("/api/refs/supply_status").json()) == 14
    x = p.get("/api/refs/export/xlsx")
    assert x.status_code == 200
    r = p.put("/api/refs/supply_status", json={"rows": rows})  # вернуть как было
    assert r.status_code == 200
    imp = p.post("/api/refs/import", files={"file": ("Справочники.xlsx", x.content)})
    assert imp.status_code == 200, imp.text
    assert len(p.get("/api/refs/supply_status").json()) == 14  # из файла экспорта
    assert p.put("/api/refs/supply_status", json={"rows": rows}).status_code == 200
    norms = p.get("/api/refs/norm").json()
    assert p.put("/api/refs/norm", json={"rows": [{**norms[0], "dos_target": "много"}, *norms[1:]]}).status_code == 422


def test_plan_upload_and_activate(api: dict[str, Any], tmp_path: Path) -> None:
    plan = pd.read_parquet(FIXTURES / "plan.parquet")
    buf = io.BytesIO()
    with pd.ExcelWriter(buf) as w:
        pd.DataFrame([["План продаж декабрь"]]).to_excel(w, index=False, header=False, startrow=0)
        plan.to_excel(w, index=False, startrow=2)
    p = client(api, "plan1")
    r = p.post("/api/plan/upload", files={"file": ("План.xlsx", buf.getvalue())}, data={"name": "Тест"}).json()
    assert r["rows"] == 1842 * 7 and r["months"][0] == "2026-12" and r["active"] is False
    versions = p.get("/api/plan/versions").json()
    assert versions[0]["id"] == r["id"] and not versions[0]["is_active"]
    act = p.post(f"/api/plan/{r['id']}/activate", params={"recalc": False})
    assert act.status_code == 200 and p.get("/api/plan/versions").json()[0]["is_active"]
    assert client(api, "view1").post("/api/plan/upload", files={"file": ("x.xlsx", b"x")}).status_code == 403


def test_users_admin(api: dict[str, Any]) -> None:
    a = client(api, "admin1")
    assert a.post("/api/users", json={"login": "temp1", "role": "viewer", "password": "short"}).status_code == 422
    with api["engine"].begin() as conn:
        conn.execute(text("DELETE FROM ecom.app_user WHERE login = 'temp1'"))
    u = a.post(
        "/api/users", json={"login": "temp1", "name": "Врем", "role": "viewer", "password": "temp-password-1"}
    ).json()
    t = TestClient(api["app"])
    assert t.post("/api/auth/login", json={"login": "temp1", "password": "temp-password-1"}).status_code == 200
    assert a.patch(f"/api/users/{u['id']}", json={"active": False}).json()["active"] is False
    assert t.get("/api/auth/me").status_code == 401  # отключение действует сразу
    me = a.get("/api/auth/me").json()
    assert a.patch(f"/api/users/{me['id']}", json={"active": False}).status_code == 422


def test_cli_create_user(api: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    from app.cli import main

    monkeypatch.setattr("sys.stdin", io.StringIO("cli-password-123\n"))
    assert main(["create-user", "--login", "cli1", "--role", "planner", "--password-stdin"]) == 0
    assert (
        client(api).post("/api/auth/login", json={"login": "cli1", "password": "cli-password-123"}).status_code == 200
    )


# ------------------------------------------------------------------ решения и блокировки


def test_decisions_flow_and_cs_check(api: dict[str, Any]) -> None:
    p, v = client(api, "plan1"), client(api, "view1")
    assert (
        v.post("/api/decisions", json={"kind": "fbs", "platform": "WB", "article": "M511702", "qty": 5}).status_code
        == 403
    )
    d1 = p.post("/api/decisions", json={"kind": "fbs", "platform": "Wb", "article": "m511702", "qty": 50}).json()
    assert (d1["platform"], d1["channel"], d1["article"], d1["status"]) == ("WB", "FBS", "M511702", "draft")
    calc = v.get("/api/calc", params={"article": "M511702", "action": "Допоставить", "limit": 1}).json()["rows"][0]
    d2 = p.post("/api/decisions", json={"kind": "replenishment", "platform": calc["platform"], "channel": calc["channel"],
                                        "location": calc["location"], "article": "M511702", "qty": 7}).json()  # fmt: skip
    assert any("не кратно коробу" in w for w in d2["warnings"])
    assert p.post("/api/decisions", json={"kind": "replenishment", "platform": "Ozon", "channel": "FBO", "location": "Марс",
                                          "article": "M511702", "qty": 7}).status_code == 422  # fmt: skip
    chk = p.post(
        "/api/decisions/check", json={"items": [{"kind": "fbs", "article": "M511702", "qty": 1_000_000}]}
    ).json()
    assert chk[0]["check"] == "Превышает ЦС" and chk[0]["fbs_add"] == 1_000_050
    ok = p.post("/api/decisions/approve", json={"ids": [d1["id"], d2["id"]]})
    assert ok.status_code == 200, ok.text
    assert p.delete(f"/api/decisions/{d1['id']}").status_code == 409  # утверждённое — только отменить
    assert p.patch(f"/api/decisions/{d1['id']}", json={"status": "done"}).status_code == 409
    assert p.patch(f"/api/decisions/{d1['id']}", json={"status": "cancelled"}).json()["status"] == "cancelled"
    big = p.post(
        "/api/decisions", json={"kind": "fbs", "platform": "Ozon", "article": "M511702", "qty": 999_999}
    ).json()
    r = p.post("/api/decisions/approve", json={"ids": [big["id"]]})
    assert r.status_code == 409 and r.json()["detail"]["over"][0]["article"] == "M511702"
    assert p.post("/api/decisions/approve", json={"ids": [big["id"], 10**9]}).status_code == 404
    r = p.post("/api/decisions/approve", json={"ids": [big["id"]], "confirm_over_cs": True})
    assert r.status_code == 200 and r.json()["over_cs"]
    assert p.patch(f"/api/decisions/{big['id']}", json={"status": "cancelled"}).status_code == 200
    assert p.patch(f"/api/decisions/{d2['id']}", json={"status": "cancelled"}).status_code == 200
    card = v.get("/api/sku/M511702").json()
    assert card["decisions"] == []  # отменённые в карточке не показываются


def test_quality_block_and_override(api: dict[str, Any], tmp_path: Path) -> None:
    import shutil

    root = tmp_path / "src"
    shutil.copytree(SOURCES_DIR, root)
    (root / "ff_exports" / "Остатки_ФФ_Казань.xlsx").unlink()
    sid = refresh(api["engine"], sources_config(root), RefreshOptions(now=SNAPSHOT_TIME))
    p = client(api, "plan1")
    ctrl = p.get("/api/control", params={"snapshot": sid}).json()
    assert ctrl["light"] == "red" and ctrl["blocked"] == ["ФФ·ФФ"]
    row = p.get("/api/calc", params={"platform": "ФФ", "action": "Допоставить", "limit": 1}).json()["rows"][0]
    d = p.post("/api/decisions", json={"kind": "replenishment", "platform": "ФФ", "channel": "ФФ", "location": row["location"],
                                       "article": row["article"], "qty": row["pack_qty"]}).json()  # fmt: skip
    r = p.post("/api/decisions/approve", json={"ids": [d["id"]]})
    assert r.status_code == 409 and "ФФ·ФФ" in r.json()["detail"]
    assert (
        p.post("/api/control/override", json={"block": "Ozon·FBO", "comment": "нет такой блокировки"}).status_code
        == 422
    )
    assert p.post("/api/control/override", json={"block": "ФФ·ФФ", "comment": "ок"}).status_code == 422  # коротко
    o = p.post(
        "/api/control/override", json={"block": "ФФ·ФФ", "comment": "файл Казани придёт завтра, данные вчерашние"}
    )
    assert o.status_code == 201
    assert p.get("/api/control").json()["blocked"] == [] and p.get("/api/control").json()["overrides"]
    assert p.post("/api/decisions/approve", json={"ids": [d["id"]], "confirm_over_cs": True}).status_code == 200
    p.patch(f"/api/decisions/{d['id']}", json={"status": "cancelled"})


def test_upload_file_refresh_and_snapshots(api: dict[str, Any]) -> None:
    p = client(api, "plan1")
    with (SOURCES_DIR / "ff_exports" / "Остатки_ФФ_Казань.xlsx").open("rb") as fh:
        r = p.post("/api/files/upload/FF_KZN", files={"file": ("Остатки_ФФ_Казань.xlsx", fh)})
    assert r.status_code == 202, r.text
    sid = r.json()["snapshot_id"]
    wait(sid)
    detail = p.get(f"/api/snapshots/{sid}").json()
    assert detail["trigger"] == "file" and detail["status"] in ("ok", "partial")
    kzn = next(x for x in detail["sources"] if x["source_code"] == "FF_KZN")
    assert kzn["rows"] == 256 and kzn["copied_from_snapshot_id"] is None and kzn["title"] == "ФФ Казань"
    assert p.get("/api/snapshots").json()[0]["id"] == sid
    assert p.post("/api/files/upload/OZ_FBO", files={"file": ("x.xlsx", b"x")}).status_code == 422
    assert p.post("/api/files/upload/FF_KZN", files={"file": ("x.csv", b"x")}).status_code == 422
    assert p.post("/api/refresh", json={"sources": ["NOPE"]}).status_code == 422
    assert p.get("/api/snapshots/999999").status_code == 404
    assert client(api, "view1").post("/api/files/upload/FF_KZN", files={"file": ("a.xlsx", b"x")}).status_code == 403
    with api["engine"].connect() as conn:
        who = conn.execute(select(m.Snapshot.created_by).where(m.Snapshot.id == sid)).scalar()
    assert who == "plan1"


def test_decisions_batch(api: dict[str, Any]) -> None:
    p = client(api, "plan1")
    r = p.post("/api/decisions/batch", json={"items": [
        {"kind": "fbs", "platform": "WB", "article": "M511702", "qty": 3},
        {"kind": "fbs", "platform": "Ozon", "article": "M511704", "qty": 4},
    ]})  # fmt: skip
    assert r.status_code == 201, r.text
    ids = [d["id"] for d in r.json()["created"]]
    assert len(ids) == 2
    bad = p.post("/api/decisions/batch", json={"items": [{"kind": "fbs", "platform": "WB", "article": "M511702", "qty": 1},
                                                        {"kind": "fbs", "platform": "Lamoda", "article": "M1", "qty": 1}]})  # fmt: skip
    assert bad.status_code == 422  # всё или ничего
    assert len(p.get("/api/decisions", params={"status": "draft"}).json()) == 2
    for i in ids:
        p.delete(f"/api/decisions/{i}")


# ------------------------------------------------------------------ выгрузки (этап 6)


def _approve(p: TestClient, items: list[dict[str, Any]]) -> list[int]:
    r = p.post("/api/decisions/batch", json={"items": items})
    assert r.status_code == 201, r.text
    ids = [d["id"] for d in r.json()["created"]]
    ok = p.post("/api/decisions/approve", json={"ids": ids, "confirm_over_cs": True})
    assert ok.status_code == 200, ok.text
    return ids


def _sheets(content: bytes) -> dict[str, list[tuple[Any, ...]]]:
    wb = openpyxl.load_workbook(io.BytesIO(content))
    return {ws.title: [tuple(r) for r in ws.iter_rows(values_only=True)] for ws in wb.worksheets}


def test_export_fbs_wb_file_status_and_download(api: dict[str, Any]) -> None:
    p, v = client(api, "plan1"), client(api, "view1")
    assert v.post("/api/exports/wb_fbs").status_code == 403
    assert p.post("/api/exports/lamoda_fbs").status_code == 404
    assert p.post("/api/exports/wb_fbs").status_code == 422  # нет утверждённых
    ids = _approve(p, [{"kind": "fbs", "platform": "WB", "article": "M511704", "qty": 10},
                       {"kind": "fbs", "platform": "WB", "article": "M511702", "qty": 50},
                       {"kind": "fbs", "platform": "WB", "article": "M511702", "qty": 5},
                       {"kind": "fbs", "platform": "Ozon", "article": "M511702", "qty": 7}])  # fmt: skip
    pend = {x["kind"]: x for x in v.get("/api/exports/pending").json()}
    assert (pend["wb_fbs"]["decisions"], pend["wb_fbs"]["skus"], pend["ozon_fbs"]["decisions"]) == (3, 2, 1)
    assert pend["replenishment"]["decisions"] == 0 and pend["wb_fbs"]["title"] == "WB FBS"
    r = p.post("/api/exports/wb_fbs")
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["rows"] == 2 and sorted(out["decisions"]) == sorted(ids[:3]) and out["file_name"].startswith("WB_FBS_")
    f = v.get(f"/api/exports/{out['id']}/file")
    assert f.status_code == 200 and "attachment" in f.headers["content-disposition"]
    # кабинет заменяет остаток: количество = текущая публикация с ЦС ДМД + добавка; одна строка на артикул
    pub = {r["article"]: r["fbs_dmd"] or 0 for r in v.get("/api/fbs", params={"platform": "WB", "limit": 5000}).json()["rows"]
           if r["article"] in ("M511702", "M511704")}  # fmt: skip
    assert pub["M511702"] > 0  # в образце источников у M511702 есть публикация WB FBS
    assert _sheets(f.content) == {"Остатки": [("Баркод", "Количество"), ("4650017012259", pub["M511702"] + 55),
                                              ("4650017012273", pub["M511704"] + 10)]}  # fmt: skip
    ds = {d["id"]: d for d in p.get("/api/decisions").json()}
    assert all(ds[i]["status"] == "exported" for i in ids[:3]) and ds[ids[3]]["status"] == "approved"
    assert p.post("/api/exports/wb_fbs").status_code == 422  # уже выгружены
    oz = p.post("/api/exports/ozon_fbs").json()
    assert _sheets(v.get(f"/api/exports/{oz['id']}/file").content)["Остатки"] == [
        ("Склад", "Артикул", "Количество"), ("Домодедово FBS", "M511702", 7)]  # fmt: skip
    hist = v.get("/api/exports").json()
    assert [h["id"] for h in hist[:2]] == [oz["id"], out["id"]]
    assert hist[1]["reconcile"]["state"] == "pending" and hist[1]["created_by"] == "plan1"
    one = v.get(f"/api/exports/{out['id']}").json()
    assert one["lines"][0] == {"platform": "WB", "article": "M511702", "published_before": pub["M511702"], "add": 55.0,
                               "expected": pub["M511702"] + 55, "actual": None, "match": None}  # fmt: skip
    assert v.post(f"/api/exports/{out['id']}/done").status_code == 403
    done = p.post(f"/api/exports/{out['id']}/done").json()
    assert done["done_by"] == "plan1" and done["done_at"]
    assert p.post(f"/api/exports/{out['id']}/done").status_code == 409
    ds = {d["id"]: d for d in p.get("/api/decisions").json()}
    assert all(ds[i]["status"] == "done" for i in ids[:3])
    with api["engine"].connect() as conn:
        acts = conn.execute(select(m.AuditLog.action).where(m.AuditLog.entity == "export_batch")).scalars().all()
    assert acts.count("export") >= 2 and "export_done" in acts


def test_export_reconcile_with_next_snapshot(api: dict[str, Any]) -> None:
    p = client(api, "plan1")
    _approve(p, [{"kind": "fbs", "platform": "ЯМ", "article": "M511702", "qty": 3}])
    b = p.post("/api/exports/ym_fbs").json()
    p.post(f"/api/exports/{b['id']}/done")
    sid = refresh(api["engine"], sources_config(), RefreshOptions(trigger="recalc", recalc_only=True))
    rec = p.get(f"/api/exports/{b['id']}").json()
    # кабинет не обновился (в новом снапшоте публикация та же) → расхождение по строке
    assert rec["reconcile"] == {"state": "mismatch", "snapshot_id": sid, "mismatches": 1}
    assert rec["lines"][0]["actual"] == 0.0 and rec["lines"][0]["match"] is False
    with api["engine"].begin() as conn:  # как если бы кабинет показал ожидаемое
        conn.execute(text("UPDATE ecom.export_batch SET lines = jsonb_set(lines, '{0,expected}', '0') WHERE id = :i"),
                     {"i": b["id"]})  # fmt: skip
    assert p.get(f"/api/exports/{b['id']}").json()["reconcile"]["state"] == "ok"


def test_export_fbs_adds_to_current_publication(api: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api import exports

    monkeypatch.setattr(exports, "publications", lambda sid: {("ЯМ", "M511704"): 12.0})
    p = client(api, "plan1")
    _approve(p, [{"kind": "fbs", "platform": "ЯМ", "article": "M511704", "qty": 6}])
    b = p.post("/api/exports/ym_fbs").json()
    assert _sheets(p.get(f"/api/exports/{b['id']}/file").content)["Остатки"] == [
        ("Ваш SKU", "Доступное количество"), ("M511704", 18)]  # fmt: skip
    assert p.get(f"/api/exports/{b['id']}").json()["lines"][0]["published_before"] == 12.0


def test_export_blocks_barcode_and_template(api: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from app.api import exports

    p, a = client(api, "plan1"), client(api, "admin1")
    ids = _approve(p, [{"kind": "fbs", "platform": "WB", "article": "M513316Э", "qty": 2}])
    r = p.post("/api/exports/wb_fbs")
    assert r.status_code == 422 and "M513316Э" in r.json()["detail"]
    monkeypatch.setattr(exports, "compute_quality", lambda sid: SimpleNamespace(blocked=["WB·FBS"]))
    r = p.post("/api/exports/wb_fbs")
    assert r.status_code == 409 and "WB·FBS" in r.json()["detail"]
    monkeypatch.undo()
    p.patch(f"/api/decisions/{ids[0]}", json={"status": "cancelled"})
    # шаблон кабинета меняется параметром, без правки кода
    tpl = {x["key"]: x for x in p.get("/api/settings").json()}["export_templates"]["value"]
    new = {**tpl, "ym_fbs": {"sheet": "Stocks", "columns": [["qty", "Остаток"], ["article", "SKU"]]}}
    assert a.put("/api/settings", json={"values": {"export_templates": new}}).status_code == 200
    _approve(p, [{"kind": "fbs", "platform": "ЯМ", "article": "M511702", "qty": 4}])
    b = p.post("/api/exports/ym_fbs").json()
    assert _sheets(p.get(f"/api/exports/{b['id']}/file").content) == {"Stocks": [("Остаток", "SKU"), (4, "M511702")]}
    bad = {**tpl, "ym_fbs": {"columns": [["price", "Цена"]]}}
    a.put("/api/settings", json={"values": {"export_templates": bad}})
    _approve(p, [{"kind": "fbs", "platform": "ЯМ", "article": "M511702", "qty": 1}])
    r = p.post("/api/exports/ym_fbs")
    assert r.status_code == 422 and "price" in r.json()["detail"]
    a.put("/api/settings", json={"values": {"export_templates": tpl}})
    assert p.post("/api/exports/ym_fbs").status_code == 201


def test_export_replenishment_sheets_and_boxes(api: dict[str, Any]) -> None:
    p, v = client(api, "plan1"), client(api, "view1")

    def first(platform: str) -> dict[str, Any]:
        q = {"action": "Допоставить", "platform": platform, "channel": "FBO", "limit": 200}
        return next(r for r in v.get("/api/calc", params=q).json()["rows"] if r["pack_qty"] > 1)

    r1, r2 = first("Ozon"), first("WB")
    _approve(p, [
        {"kind": "replenishment", "platform": "Ozon", "channel": "FBO", "location": r1["location"], "article": r1["article"],
         "qty": r1["pack_qty"] + 1, "comment": "срочно"},
        {"kind": "replenishment", "platform": "WB", "channel": "FBO", "location": r2["location"], "article": r2["article"],
         "qty": r2["pack_qty"] * 2},
    ])  # fmt: skip
    out = p.post("/api/exports/replenishment").json()
    assert out["rows"] == 2 and any("не кратно коробу" in w for w in out["warnings"])
    sheets = _sheets(v.get(f"/api/exports/{out['id']}/file").content)
    assert len(sheets) == 2 and list(sheets) == sorted(sheets)
    oz = sheets[f"Ozon FBO {r1['location']}"[:31]]
    assert oz[0] == ("Площадка", "Канал", "Локация", "Артикул", "Наименование", "Кол-во, шт", "Кратность", "Коробов",
                     "Комментарий")  # fmt: skip
    assert oz[1][3] == r1["article"] and oz[1][5] == r1["pack_qty"] + 1 and oz[1][7] == 2 and oz[1][8] == "срочно"
    wb = next(v for k, v in sheets.items() if k.startswith("WB FBO"))
    assert wb[1][7] == 2 and wb[1][4] == r2["name"]
    assert v.get(f"/api/exports/{out['id']}").json()["reconcile"]["state"] == "n/a"
