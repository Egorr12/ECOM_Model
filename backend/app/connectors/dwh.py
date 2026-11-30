"""КХД green_cos_db: только SELECT из реестра запросов (docs/query_registry.md), только чтение (правило 3).

Защита в три слоя:
1. отдельный пользователь КХД только на чтение (выдаёт ИТ);
2. сессия открывается с default_transaction_read_only = on и statement_timeout, транзакция read only;
3. выполнить можно только запрос из реестра QUERIES, и он обязан начинаться с SELECT/WITH и быть одним оператором.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import pandas as pd
import psycopg

from app.connectors.base import SourceError


@dataclass(frozen=True)
class Query:
    code: str
    title: str
    sql: str
    params: tuple[str, ...] = ()


QUERIES: dict[str, Query] = {
    q.code: q
    for q in [
        Query("Б1", "WB FBO: остатки (wb.stock + wb.goods)", """
            SELECT g.article_seller, s.warehouse_name, SUM(s.quantity) AS quantity
            FROM wb.stock s
            LEFT JOIN (
                SELECT DISTINCT ON (article_platform) article_platform, article_seller
                FROM wb.goods
                ORDER BY article_platform, article_seller
            ) g ON g.article_platform = s.article_platform
            GROUP BY g.article_seller, s.warehouse_name
            HAVING SUM(s.quantity) <> 0"""),
        Query("Б2", "WB FBS: остатки (wb.stock_fbs)", """
            SELECT g.article_seller, f.warehouse_name, SUM(f.amount) AS amount
            FROM wb.stock_fbs f
            LEFT JOIN (
                SELECT DISTINCT ON (barcode) barcode, article_seller
                FROM wb.goods
                ORDER BY barcode, article_seller
            ) g ON g.barcode = f.barcode
            GROUP BY g.article_seller, f.warehouse_name"""),
        Query("Б3", "Поставки WB (wb.supplies_goods + wb.supplies_info)", """
            SELECT g.supply_id, i.status, i.warehouse_name, i.supply_date, g.article_seller,
                   SUM(g.quantity) AS quantity, SUM(g.ready_for_sale_quantity) AS ready_for_sale_quantity
            FROM wb.supplies_goods g
            JOIN wb.supplies_info i ON i.supply_id = g.supply_id
            WHERE i.status <> 'Принято'
            GROUP BY g.supply_id, i.status, i.warehouse_name, i.supply_date, g.article_seller"""),
        Query("Б4", "Статусы 1С (МК_Статус)", """
            SELECT n.article AS article, v.value_text AS value_text
            FROM onec.nomenclature_property_values v
            JOIN onec.properties p ON p.id = v.property_id
            JOIN onec.nomenclature n ON n.id = v.nomenclature_id
            WHERE p.name = 'МК_Статус'
              AND NOT COALESCE(n.is_deleted::boolean, false)
              AND n.article LIKE 'M%%'"""),
        Query("Б5", "Заказы по каналам за окно (доли FBO/ФФ)", """
            SELECT 'Ozon' AS mp, article_seller,
                   CASE WHEN delivery_schema = 'FBO' THEN 'FBO' ELSE COALESCE(shipment_warehouse, 'FBS') END AS wh,
                   SUM(pcs) AS pcs
            FROM ozon.orders
            WHERE date >= CURRENT_DATE - %(days)s::int
            GROUP BY 1, 2, 3
            UNION ALL
            SELECT 'WB' AS mp, article_seller,
                   CASE WHEN warehouse_type = 'Склад WB' THEN 'FBO' ELSE COALESCE(warehouse, 'FBS') END AS wh,
                   COUNT(*) AS pcs
            FROM wb.orders
            WHERE date >= CURRENT_DATE - %(days)s::int
            GROUP BY 1, 2, 3""", ("days",)),
    ]
}  # fmt: skip

_ALLOWED = re.compile(r"^\s*(SELECT|WITH)\b", re.IGNORECASE)


def check_read_only_sql(sql: str) -> None:
    body = sql.strip().rstrip(";")
    if not _ALLOWED.match(body) or ";" in body:
        raise SourceError("КХД: разрешён только один SELECT из реестра запросов")


class Dwh:
    def __init__(self, url: str, statement_timeout_s: int = 120, connect_timeout_s: int = 15) -> None:
        self.url = url.replace("postgresql+psycopg://", "postgresql://")
        self.timeout = statement_timeout_s
        self.connect_timeout = connect_timeout_s

    def _connect(self) -> psycopg.Connection[Any]:
        try:
            conn = psycopg.connect(
                self.url,
                connect_timeout=self.connect_timeout,
                options=f"-c default_transaction_read_only=on -c statement_timeout={self.timeout * 1000}",
            )
        except psycopg.Error as e:
            # текст psycopg может содержать хост и пользователя, но не пароль; пароль в сообщения не попадает
            raise SourceError(f"КХД: нет подключения ({e.__class__.__name__})") from e
        conn.read_only = True
        return conn

    def query(self, code: str, **params: Any) -> pd.DataFrame:
        q = QUERIES.get(code)
        if q is None:
            raise SourceError(f"КХД: запроса {code} нет в реестре")
        missing = [p for p in q.params if p not in params]
        if missing:
            raise SourceError(f"КХД {code}: не переданы параметры {missing}")
        check_read_only_sql(q.sql)
        with self._connect() as conn, conn.cursor() as cur:
            try:
                cur.execute(q.sql, {p: params[p] for p in q.params})  # всегда dict: %% → %
            except psycopg.errors.QueryCanceled as e:
                raise SourceError(f"КХД {code}: превышен лимит {self.timeout} с") from e
            except psycopg.Error as e:
                raise SourceError(f"КХД {code}: {e.__class__.__name__}: {str(e).splitlines()[0][:200]}") from e
            cols = [d.name for d in cur.description or []]
            return pd.DataFrame(cur.fetchall(), columns=cols)

    def ping(self) -> str:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SHOW default_transaction_read_only")
            ro = cur.fetchone()
            if not ro or ro[0] != "on":
                raise SourceError("КХД: сессия не в режиме только чтения")
            cur.execute(
                "SELECT table_schema || '.' || table_name FROM information_schema.tables "
                "WHERE table_schema IN ('wb', 'ozon', 'ym', 'onec')"
            )
            n = len(cur.fetchall())
        return f"только чтение, доступных таблиц в схемах wb/ozon/ym/onec: {n}"
