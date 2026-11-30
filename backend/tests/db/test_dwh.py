"""КХД green_cos_db: реестр запросов Б1–Б5, только чтение, таймаут — на PostgreSQL.

Тестовые таблицы содержат только колонки, которые используются в запросах M-кода (правило 2);
данные wb.stock — настоящие (записанный wb.stock среза 26.11).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator

import pandas as pd
import pytest
from sqlalchemy import Engine, text

from app.connectors import dwh as dwh_mod
from app.connectors import marketplace as mp
from app.connectors.base import SourceError, SourceStatus
from app.connectors.dwh import Dwh
from app.connectors.live import LiveContext, load_live
from app.connectors.registry import SOURCES_BY_CODE, load_source
from tests.conftest import SNAPSHOT_TIME, SOURCES_DIR, sources_config

pytestmark = pytest.mark.db
NOW = SNAPSHOT_TIME
DDL = """
DROP SCHEMA IF EXISTS wb CASCADE; DROP SCHEMA IF EXISTS onec CASCADE; DROP SCHEMA IF EXISTS ozon CASCADE;
CREATE SCHEMA wb; CREATE SCHEMA onec; CREATE SCHEMA ozon;
CREATE TABLE wb.goods (article_platform bigint, article_seller text, barcode text);
CREATE TABLE wb.stock (article_platform bigint, warehouse_name text, quantity numeric);
CREATE TABLE wb.stock_fbs (barcode text, warehouse_name text, amount numeric);
CREATE TABLE wb.supplies_info (supply_id bigint, status text, warehouse_name text, supply_date date);
CREATE TABLE wb.supplies_goods (supply_id bigint, article_seller text, quantity numeric, ready_for_sale_quantity numeric);
CREATE TABLE wb.orders (article_seller text, warehouse_type text, warehouse text, date date);
CREATE TABLE ozon.orders (article_seller text, delivery_schema text, shipment_warehouse text, pcs numeric, date date);
CREATE TABLE onec.properties (id int, name text);
CREATE TABLE onec.nomenclature (id int, article text, is_deleted boolean);
CREATE TABLE onec.nomenclature_property_values (property_id int, nomenclature_id int, value_text text);
"""


@pytest.fixture(scope="module")
def dwh_url(migrated: Engine, db_url: str) -> Iterator[str]:
    wb = pd.read_parquet(SOURCES_DIR / "recorded" / "wb_fbo.parquet")
    arts = sorted(wb["article_seller"].unique())
    nm = {a: 10_000 + i for i, a in enumerate(arts)}
    today = dt.date.today()
    with migrated.begin() as conn:
        for stmt in DDL.split(";"):
            if stmt.strip():
                conn.execute(text(stmt))
        goods = [{"p": nm[a], "a": a, "b": f"46{nm[a]}"} for a in arts]
        goods.append({"p": nm[arts[0]], "a": "ZZZ-duplicate", "b": "x"})  # DISTINCT ON берёт первый по алфавиту
        conn.execute(text("INSERT INTO wb.goods VALUES (:p, :a, :b)"), goods)
        stock = []
        for r in wb.to_dict("records"):  # каждая строка — двумя частями: SUM в запросе должен собрать обратно
            q = float(r["quantity"])
            stock += [{"p": nm[r["article_seller"]], "w": r["warehouse_name"], "q": q - 1},
                      {"p": nm[r["article_seller"]], "w": r["warehouse_name"], "q": 1}]  # fmt: skip
        stock += [{"p": nm[arts[1]], "w": "Пустой склад", "q": 5}, {"p": nm[arts[1]], "w": "Пустой склад", "q": -5}]
        conn.execute(text("INSERT INTO wb.stock VALUES (:p, :w, :q)"), stock)
        conn.execute(
            text("INSERT INTO wb.stock_fbs VALUES (:b, 'Мой склад', 3), (:b, 'Мой склад', 4)"),
            {"b": f"46{nm[arts[0]]}"},
        )
        conn.execute(text("""INSERT INTO wb.supplies_info VALUES (1, 'Отгрузка разрешена', 'Коледино', '2026-11-20'),
                             (2, 'Принято', 'Коледино', '2026-11-01')"""))  # fmt: skip
        conn.execute(text("""INSERT INTO wb.supplies_goods VALUES (1, 'M1', 10, 4), (1, 'M1', 5, 0), (1, 'M2', 3, 5),
                             (2, 'M1', 100, 100)"""))  # fmt: skip
        conn.execute(text("INSERT INTO onec.properties VALUES (1, 'МК_Статус'), (2, 'Другое')"))
        conn.execute(text("""INSERT INTO onec.nomenclature VALUES (1, 'M1', false), (2, 'M2', null), (3, 'M3', true),
                             (4, 'X9', false)"""))  # fmt: skip
        conn.execute(text("""INSERT INTO onec.nomenclature_property_values VALUES (1, 1, 'Новинка'), (1, 1, 'Вывод'),
                             (1, 2, 'Основной ассортимент'), (2, 2, 'не статус'), (1, 3, 'Закрыт'), (1, 4, 'Новинка')"""))  # fmt: skip
        conn.execute(text("""INSERT INTO ozon.orders VALUES ('M1', 'FBO', null, 20, :d), ('M1', 'FBS', 'Фулфилмент Казань', 10, :d),
                             ('M1', 'FBS', null, 5, :d), ('M1', 'FBO', null, 999, :old)"""),
                     {"d": today - dt.timedelta(days=1), "old": today - dt.timedelta(days=60)})  # fmt: skip
        conn.execute(text("INSERT INTO wb.orders VALUES ('M1', 'Склад WB', null, :d), ('M1', 'Склад продавца', 'Мой склад', :d)"),
                     {"d": today})  # fmt: skip
    yield db_url
    with migrated.begin() as conn:
        conn.execute(text("DROP SCHEMA wb CASCADE; DROP SCHEMA onec CASCADE; DROP SCHEMA ozon CASCADE"))


def test_b1_wb_fbo_equals_recorded(dwh_url: str) -> None:
    got = load_live("WB_FBO", LiveContext(dwh_url=dwh_url), NOW)
    want = mp.load_recorded("WB_FBO", SOURCES_DIR / "recorded", NOW)
    key = ["article", "warehouse_src"]
    pd.testing.assert_series_equal(
        got.groupby(key)["qty"].sum().sort_index(), want.groupby(key)["qty"].sum().sort_index(), check_dtype=False
    )
    assert len(got) == 374 and got["qty"].sum() == 58_291


def test_b2_wb_fbs_db_variant(dwh_url: str) -> None:
    cfg = sources_config(fixtures_mode=False, live=LiveContext(dwh_url=dwh_url), db_variants=frozenset({"WB_FBS"}))
    res = load_source(SOURCES_BY_CODE["WB_FBS"], cfg, NOW)
    assert res.status == SourceStatus.ok and res.files == []
    r = res.frame.iloc[0]  # type: ignore[union-attr]
    assert (r["source"], r["warehouse_src"], r["qty"], r["physical"]) == ("БД: wb.stock_fbs", "Мой склад", 7.0, False)


def test_b3_wb_supplies_db(dwh_url: str) -> None:
    df = load_live("WB_SUP", LiveContext(dwh_url=dwh_url), NOW).set_index("article")
    assert set(df.index) == {"M1", "M2"}  # поставка «Принято» исключена
    assert df.loc["M1", "qty"] == 15 and df.loc["M1", "remaining"] == 11 and df.loc["M2", "remaining"] == 0


def test_b4_statuses(dwh_url: str) -> None:
    df = load_live("SKU_STATUS", LiveContext(dwh_url=dwh_url), NOW).set_index("article")["status_1c"]
    assert df.to_dict() == {"M1": "Вывод / Новинка", "M2": "Основной ассортимент"}  # удалённые и не-M исключены


def test_b5_orders_for_channel_shares_with_window(dwh_url: str) -> None:
    df = load_live("SHARES", LiveContext(dwh_url=dwh_url, fact_window_days=30), NOW)
    got = {(r.platform, r.warehouse): r.qty for r in df.itertuples()}
    assert got == {("Ozon", "FBO"): 20, ("Ozon", "Фулфилмент Казань"): 10, ("Ozon", "FBS"): 5,
                   ("WB", "FBO"): 1, ("WB", "Мой склад"): 1}  # fmt: skip


def test_session_is_read_only_even_for_cte_writes(dwh_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    sneaky = dwh_mod.Query(
        "ТЕСТ", "запись через CTE", "WITH x AS (INSERT INTO wb.goods VALUES (1, 'M', 'b') RETURNING 1) SELECT * FROM x"
    )
    monkeypatch.setitem(dwh_mod.QUERIES, "ТЕСТ", sneaky)
    with pytest.raises(SourceError, match="ReadOnlySqlTransaction"):
        Dwh(dwh_url).query("ТЕСТ")


@pytest.mark.parametrize(
    "sql", ["DELETE FROM wb.goods", "SELECT 1; DROP TABLE wb.goods", "CREATE TEMP TABLE t (a int)"]
)
def test_only_single_select_allowed(sql: str) -> None:
    with pytest.raises(SourceError, match="только один SELECT"):
        dwh_mod.check_read_only_sql(sql)


def test_registry_only(dwh_url: str) -> None:
    with pytest.raises(SourceError, match="Б99 нет в реестре"):
        Dwh(dwh_url).query("Б99")
    with pytest.raises(SourceError, match="не переданы параметры"):
        Dwh(dwh_url).query("Б5")


def test_statement_timeout(dwh_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(dwh_mod.QUERIES, "СОН", dwh_mod.Query("СОН", "долгий", "SELECT pg_sleep(3)"))
    with pytest.raises(SourceError, match="превышен лимит 1 с"):
        Dwh(dwh_url, statement_timeout_s=1).query("СОН")


def test_ping_and_unreachable(dwh_url: str) -> None:
    assert Dwh(dwh_url).ping().startswith("только чтение")
    with pytest.raises(SourceError, match="нет подключения"):
        Dwh("postgresql://nobody:secret@127.0.0.1:1/x", connect_timeout_s=2).ping()


def test_live_mode_refresh_equals_golden(dwh_url: str, imported: Engine, expected_frame) -> None:  # type: ignore[no-untyped-def]
    """Полный снапшот в живом режиме: API — поддельные маркетплейсы с данными 26.11, wb.stock — из КХД, файлы — из папки."""
    from sqlalchemy.orm import Session

    from app.calc.labels import CALC_ROW_RU, to_ru
    from app.db import models as m
    from app.db.store import read_frame
    from app.pipeline.refresh import RefreshOptions, refresh
    from tests.calc.golden import compare_frames
    from tests.connectors.fake_api import FakeMarketplaces
    from tests.connectors.test_api import ctx

    with imported.begin() as conn:
        conn.execute(text("TRUNCATE ecom.snapshot, ecom.source_payload CASCADE"))
    live = ctx(FakeMarketplaces(SOURCES_DIR / "recorded"), dwh_url=dwh_url)
    sid = refresh(imported, sources_config(fixtures_mode=False, live=live), RefreshOptions(now=NOW))
    with Session(imported) as s:
        snap = s.get_one(m.Snapshot, sid)
        assert snap.status == "ok", snap.warnings
    with imported.connect() as conn:
        calc_row = read_frame(conn, "calc_row", sid)
    tol = {c: 0.01 for c in ["Спрос_мес", "Спрос_день", "Факт_день", "Целевой_запас"]} | {
        "DOS_тек": 0.1,
        "DOS_с_пост": 0.1,
    }
    problems = compare_frames(to_ru(calc_row, CALC_ROW_RU), expected_frame("calc_row"), ["Ключ"], tol)
    assert not problems, "\n".join(problems)
