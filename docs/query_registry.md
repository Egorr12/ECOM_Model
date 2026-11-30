# Реестр запросов к КХД green_cos_db (Б1–Б14)

Правила (ТЗ, «Источники данных»): только `SELECT`, отдельный пользователь только на чтение,
`default_transaction_read_only = on`, `statement_timeout = 120s`, агрегация в базе и окно дат.
Коннектор `app/connectors/dwh.py` выполняет **только** запросы из этого реестра (словарь `QUERIES`).
Текст запроса в коде и здесь должен совпадать; меняется только вместе, с тестом в `tests/db/test_dwh.py`.

Где используется (этап 3):

| Код | Источник приложения | Когда |
| --- | --- | --- |
| Б1 | `WB_FBO` | всегда (раз в день, 07:40) |
| Б2 | `WB_FBS` | если параметр «Источник WB FBS» = БД (по умолчанию — файл) |
| Б3 | `WB_SUP` | если «Источник WB поставок» = БД |
| Б4 | `SKU_STATUS` | если «Источник статусов 1С» = БД |
| Б5 | `SHARES` | если «Доли каналов из БД» = Да; параметр окна — «Окно факта, дней» |

> Статус реестра на этапе 0. Ниже — запросы, которые реально используются в рабочем
> M-коде (`docs/ECOM_Monitor_PowerQuery.m`), с кодами из ТЗ. Полного текста Б1–Б14 в
> переданных материалах нет (файл `docs/db_green_cos_db.xlsx` тоже не передан), поэтому
> пустые позиции **не придумываются** (правило 2) и ждут документации КХД.

| Код | Назначение (ТЗ) | Источник SQL | Статус |
| --- | --- | --- | --- |
| Б1 | WB FBO: wb.stock + wb.goods | M-код `ист WB FBO` | есть текст |
| Б2 | WB FBS: wb.stock_fbs | M-код `ист WB FBS` (ветка «БД») | есть текст |
| Б3 | Поставки WB: wb.supplies_goods + wb.supplies_info | M-код `ист WB поставки` (ветка «БД») | есть текст |
| Б4 | Статусы 1С (МК_Статус) | M-код `ист Статусы 1С` (ветка «БД») | есть текст |
| Б5 | Заказы по каналам (доли FBO/ФФ) | M-код `1 Доли каналов БД` | есть текст; уточнить, Б5 это или Б12 |
| Б6 | — | нет | нужна документация |
| Б7 | — | нет | нужна документация |
| Б8 | Поставки Ozon | нет; нужны литералы статусов (открытый вопрос 4) | нужна документация |
| Б9 | — | нет | нужна документация |
| Б10 | — | нет | нужна документация |
| Б11 | Факт продаж (усечённое среднее 10 %) | нет | нужна документация |
| Б12 | Заказы по кластерам / доли из БД | нет | нужна документация |
| Б13 | — | нет | нужна документация |
| Б14 | — | нет | нужна документация |

## Б1 — WB FBO остатки

```sql
SELECT g.article_seller, s.warehouse_name, SUM(s.quantity) AS quantity
FROM wb.stock s
LEFT JOIN (
    SELECT DISTINCT ON (article_platform) article_platform, article_seller
    FROM wb.goods
    ORDER BY article_platform, article_seller
) g ON g.article_platform = s.article_platform
GROUP BY g.article_seller, s.warehouse_name
HAVING SUM(s.quantity) <> 0
```

→ WB · FBO · склад `warehouse_name`, показатель «Доступно», источник «БД: wb.stock».

## Б2 — WB FBS остатки

```sql
SELECT g.article_seller, f.warehouse_name, SUM(f.amount) AS amount
FROM wb.stock_fbs f
LEFT JOIN (
    SELECT DISTINCT ON (barcode) barcode, article_seller
    FROM wb.goods
    ORDER BY barcode, article_seller
) g ON g.barcode = f.barcode
GROUP BY g.article_seller, f.warehouse_name
```

→ WB · FBS · склад `warehouse_name`, «Опубликовано FBS», физический = нет.

## Б3 — Поставки WB

```sql
SELECT g.supply_id, i.status, i.warehouse_name, i.supply_date, g.article_seller,
       SUM(g.quantity) AS quantity, SUM(g.ready_for_sale_quantity) AS ready_for_sale_quantity
FROM wb.supplies_goods g
JOIN wb.supplies_info i ON i.supply_id = g.supply_id
WHERE i.status <> 'Принято'
GROUP BY g.supply_id, i.status, i.warehouse_name, i.supply_date, g.article_seller
```

→ Осталось = max(0, quantity − ready_for_sale_quantity).
Открытый момент: в запросе нет окна дат (ТЗ требует окно) — уточнить окно у владельца.

## Б4 — Статусы 1С

```sql
SELECT n.article AS article, v.value_text AS value_text
FROM onec.nomenclature_property_values v
JOIN onec.properties p ON p.id = v.property_id
JOIN onec.nomenclature n ON n.id = v.nomenclature_id
WHERE p.name = 'МК_Статус'
  AND NOT COALESCE(n.is_deleted::boolean, false)
  AND n.article LIKE 'M%'
```

→ группировка по артикулу, значения через « / » (сортированные, без повторов).

## Б5 (или Б12) — Заказы по каналам за окно

Параметр `days` = «Окно факта, дней» (в книге 30), передаётся параметром запроса.

```sql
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
GROUP BY 1, 2, 3
```

В M-коде число дней подставляется конкатенацией строки; в приложении — только параметром.
