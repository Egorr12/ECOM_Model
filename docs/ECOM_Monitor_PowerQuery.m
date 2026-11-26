// ECOM_Монитор.xlsx — полный код Power Query (Section1), 26.11.2026
// Каждый блок 'shared <Имя> = ...;' — отдельный запрос книги. Для вставки в другую книгу: текст между '=' и ';' -> Расширенный редактор.

section Section1;

// =====================================================================
// СЛУЖЕБНЫЕ: параметры, ключи, функции
// =====================================================================

shared П = let
    Т = Excel.CurrentWorkbook(){[Name = "tblПараметры"]}[Content],
    Р = Record.FromList(Т[Значение], List.Transform(Т[Параметр], each Text.Trim(Text.From(_))))
in
    Р;

shared Ключи = let
    Файл = Text.From(П[#"Файл ключей API"]),
    Json = Json.Document(File.Contents(Файл))
in
    Json;

shared fnТаблица = (Имя as text) as table =>
    let
        Найдено = Table.SelectRows(Excel.CurrentWorkbook(), each [Name] = Имя)
    in
        if Table.IsEmpty(Найдено) then error "В книге нет таблицы " & Имя else Найдено{0}[Content];

shared fnАрт = (Значение as any) as nullable text =>
    let
        Т = if Значение = null then null else Text.Upper(Text.Trim(Text.From(Значение))),
        Л = if Т = null then null else Text.Replace(Т, "М", "M")
    in
        if Л <> null and Text.StartsWith(Л, "M") then Л else null;

shared fnЧисло = (Значение as any) as number =>
    let
        Р =
            if Значение = null then null
            else if Value.Is(Значение, type number) then Значение
            else
                try Number.FromText(Text.Remove(Text.From(Значение), {" ", Character.FromNumber(160)}), "ru-RU")
                otherwise try Number.FromText(Text.From(Значение), "en-US") otherwise null
    in
        if Р = null then 0 else Р;

shared fnТекст = (Значение as any) as nullable text =>
    if Значение = null then null
    else let Т = Text.Trim(Text.From(Значение)) in if Т = "" then null else Т;

shared fnПлощадка = (Значение as any) as nullable text =>
    let Т = if Значение = null then "" else Text.Upper(Text.Trim(Text.From(Значение)))
    in
        if List.Contains({"OZON", "OZONE", "ОЗОН"}, Т) then "Ozon"
        else if List.Contains({"WB", "ВБ", "WILDBERRIES"}, Т) then "WB"
        else if List.Contains({"YM", "ЯМ", "ЯНДЕКС", "ЯНДЕКС МАРКЕТ", "YANDEX"}, Т) then "ЯМ"
        else null;

// Приведение произвольной таблицы источника к стандартной строке остатков
shared fnСток = (Т as table, Площадка as text, Канал as text, Источник as text, Физический as text,
                 КолАртикул as text, КолЛокация as nullable text, КолСклад as nullable text,
                 Показатели as list, ЛокацияФикс as nullable text, СкладФикс as nullable text) as table =>
    let
        Время = DateTime.LocalNow(),
        Строки = List.Transform(Table.ToRecords(Т), (r) =>
            let
                А = fnАрт(Record.FieldOrDefault(r, КолАртикул, null)),
                Л = if ЛокацияФикс <> null then ЛокацияФикс
                    else if КолЛокация = null then null
                    else fnТекст(Record.FieldOrDefault(r, КолЛокация, null)),
                С = if СкладФикс <> null then СкладФикс
                    else if КолСклад = null then null
                    else fnТекст(Record.FieldOrDefault(r, КолСклад, null))
            in
                List.Transform(Показатели, (п) => [
                    Площадка = Площадка, Канал = Канал, Локация = Л, Склад = С, Артикул = А,
                    Показатель = п{0}, Количество = fnЧисло(Record.FieldOrDefault(r, п{1}, null)),
                    Физический = Физический, Источник = Источник, Загружено = Время])),
        Таблица = Table.FromRecords(List.Combine(Строки), type table [
            Площадка = text, Канал = text, Локация = nullable text, Склад = nullable text, Артикул = nullable text,
            Показатель = text, Количество = number, Физический = text, Источник = text, Загружено = datetime]),
        Итог = Table.SelectRows(Таблица, each [Артикул] <> null and [Количество] <> 0)
    in
        Итог;

shared fnФайлExcel = (Путь as text, ИмяЛиста as text, optional Пропуск as nullable number) as table =>
    let
        Книга = Excel.Workbook(File.Contents(Путь), null, true),
        Лист = try Книга{[Item = ИмяЛиста, Kind = "Sheet"]}[Data] otherwise Книга{0}[Data],
        БезШапки = if Пропуск = null then Лист else Table.Skip(Лист, Пропуск),
        Заголовки = Table.PromoteHeaders(БезШапки, [PromoteAllScalars = true])
    in
        Заголовки;

// Ozon Seller API (POST с повторами)
shared fnOzon = (Метод as text, Тело as record) =>
    let
        Попытка = (Номер as number) as any =>
            let
                Ответ = try Web.Contents("https://api-seller.ozon.ru", [
                    RelativePath = Метод,
                    Headers = [#"Content-Type" = "application/json",
                               #"Client-Id" = Text.From(Ключи[ozon_client_id]),
                               #"Api-Key" = Text.From(Ключи[ozon_api_key])],
                    Content = Json.FromValue(Тело),
                    ManualStatusHandling = {429, 500, 502, 503, 504},
                    IsRetry = Номер > 1,
                    Timeout = #duration(0, 0, 2, 0)]),
                Статус = if Ответ[HasError] then null else try Value.Metadata(Ответ[Value])[Response.Status] otherwise 200,
                Повтор = (Ответ[HasError] or List.Contains({429, 500, 502, 503, 504}, Статус)) and Номер < 5,
                Итог =
                    if Повтор then Function.InvokeAfter(() => @Попытка(Номер + 1),
                        #duration(0, 0, 0, if Статус = 429 then 15 * Номер else Number.Power(2, Номер)))
                    else if Ответ[HasError] then error Ответ[Error]
                    else if Статус <> 200 then error Error.Record("Ozon API", "Ошибка HTTP " & Text.From(Статус), [Метод = Метод])
                    else Json.Document(Ответ[Value])
            in
                Итог
    in
        Попытка(1);

// Яндекс Маркет Partner API (POST)
shared fnYM = (Путь as text, Запрос as record, Тело as record) =>
    Json.Document(Web.Contents("https://api.partner.market.yandex.ru", [
        RelativePath = Путь,
        Query = Запрос,
        Headers = [#"Api-Key" = Text.From(Ключи[ym_api_key]), #"Content-Type" = "application/json"],
        Content = Json.FromValue(Тело)]));

// =====================================================================
// ИСТОЧНИКИ (только подключение)
// =====================================================================

shared #"ист Ozon FBO" = let
    Страница = (Последний as text) as record =>
        let
            Ответ = fnOzon("v3/product/list", [filter = [], last_id = Последний, limit = 1000]),
            Рез = Ответ[result]
        in
            [Items = Рез[items], Next = Record.FieldOrDefault(Рез, "last_id", "")],
    Страницы = List.Generate(
        () => Страница(""),
        each List.Count([Items]) > 0,
        each if [Next] = "" or [Next] = null then [Items = {}, Next = ""] else Страница([Next]),
        each [Items]),
    Товары = List.Combine(Страницы),
    SKU = List.Distinct(List.Transform(List.RemoveNulls(List.Transform(Товары, each Record.FieldOrDefault(_, "sku", null))), Text.From)),
    Пачки = List.Split(SKU, 100),
    Остатки = List.Combine(List.Transform(Пачки, (п) =>
        Function.InvokeAfter(() =>
            let О = fnOzon("v1/analytics/stocks", [skus = п, unmarked_stocks_only = false])
            in if Record.HasFields(О, "items") then О[items] else {}, #duration(0, 0, 0, 3)))),
    Таблица = Table.FromRecords(Остатки, {"offer_id", "warehouse_name", "cluster_name",
        "available_stock_count", "requested_stock_count", "transit_stock_count"}, MissingField.UseNull),
    Итог = fnСток(Таблица, "Ozon", "FBO", "Ozon API: остатки FBO", "Да", "offer_id", "cluster_name", "warehouse_name",
        {{"Доступно", "available_stock_count"}, {"Заявки", "requested_stock_count"}, {"В пути", "transit_stock_count"}}, null, null)
in
    Итог;

shared #"ист Ozon FBS" = let
    Страница = (Последний as text) as record =>
        let Р = fnOzon("v3/product/list", [filter = [], last_id = Последний, limit = 1000])[result]
        in [Items = Record.FieldOrDefault(Р, "items", {}), Next = Record.FieldOrDefault(Р, "last_id", "")],
    Страницы = List.Generate(
        () => Страница(""),
        each List.Count([Items]) > 0,
        each if [Next] = "" or [Next] = null then [Items = {}, Next = ""] else Страница([Next]),
        each [Items]),
    SKU = List.Distinct(List.Transform(List.RemoveNulls(List.Transform(List.Combine(Страницы), each Record.FieldOrDefault(_, "sku", null))), Text.From)),
    Партия = (Список as list) as list =>
        let
            Стр = (Курсор as text) as record =>
                let О = fnOzon("v2/product/info/stocks-by-warehouse/fbs", [cursor = Курсор, limit = 1000, sku = Список])
                in [P = Record.FieldOrDefault(О, "products", {}), More = Record.FieldOrDefault(О, "has_next", false), C = Record.FieldOrDefault(О, "cursor", "")],
            Все = List.Generate(() => Стр(""), each _ <> null,
                each if [More] = true and [C] <> "" then Стр([C]) else null, each [P])
        in
            List.Combine(Все),
    Данные = List.Combine(List.Transform(List.Split(SKU, 1000), Партия)),
    Таблица = Table.FromRecords(Данные, {"offer_id", "warehouse_name", "free_stock"}, MissingField.UseNull),
    Итог = fnСток(Таблица, "Ozon", "FBS", "Ozon API: остатки FBS", "Нет", "offer_id", null, "warehouse_name",
        {{"Опубликовано FBS", "free_stock"}}, null, null)
in
    Итог;

shared #"ист YM FBY" = let
    Кампания = Text.From(Ключи[ym_campaign_id]),
    Стр = (Токен as nullable text) as record =>
        let
            Q = if Токен = null or Токен = "" then [limit = "100"] else [limit = "100", pageToken = Токен],
            Р = fnYM("v2/campaigns/" & Кампания & "/offers/stocks", Q, [archived = false, withTurnover = false])[result]
        in
            [W = try Р[warehouses] otherwise {}, Next = try Р[paging][nextPageToken] otherwise null],
    Страницы = List.Generate(() => Стр(null), each _ <> null,
        each if [Next] = null or [Next] = "" then null else Стр([Next]), each [W]),
    Склады = Json.Document(Web.Contents("https://api.partner.market.yandex.ru", [
        RelativePath = "v2/warehouses", Query = [campaignId = Кампания],
        Headers = [#"Api-Key" = Text.From(Ключи[ym_api_key]), #"Content-Type" = "application/json"]]))[result][warehouses],
    Имена = Record.FromList(List.Transform(Склады, each Text.From(_[name])), List.Transform(Склады, each Text.From(_[id]))),
    Строки = List.Combine(List.Transform(List.Combine(Страницы), (w) =>
        List.Combine(List.Transform(try w[offers] otherwise {}, (o) =>
            List.Transform(List.Select(try o[stocks] otherwise {}, each _[type] = "AVAILABLE"), (s) =>
                [Артикул = o[offerId], Склад = Record.FieldOrDefault(Имена, Text.From(w[warehouseId]), Text.From(w[warehouseId])), Доступно = s[count]]))))),
    Таблица = Table.FromRecords(Строки, {"Артикул", "Склад", "Доступно"}, MissingField.UseNull),
    Итог = fnСток(Таблица, "ЯМ", "FBY", "ЯМ API: остатки FBY", "Да", "Артикул", "Склад", "Склад", {{"Доступно", "Доступно"}}, null, null)
in
    Итог;

shared #"ист YM FBS" = let
    Бизнес = Text.From(Ключи[ym_business_id]),
    СкладID = fnЧисло(П[#"ЯМ: ID склада FBS"]),
    Стр = (Токен as nullable text) as record =>
        let
            Q = if Токен = null or Токен = "" then [limit = "100"] else [limit = "100", pageToken = Токен],
            Р = fnYM("v3/businesses/" & Бизнес & "/offers/stocks", Q, [partnerWarehouseId = СкладID, archived = false])[result]
        in
            [O = try Р[offers] otherwise {}, Next = try Р[paging][nextPageToken] otherwise null],
    Страницы = List.Generate(() => Стр(null), each _ <> null,
        each if [Next] = null or [Next] = "" then null else Стр([Next]), each [O]),
    Строки = List.Combine(List.Transform(List.Combine(Страницы), (o) =>
        List.Transform(List.Select(try o[stocks] otherwise {}, each _[type] = "FIT"), (s) => [Артикул = o[offerId], Остаток = s[count]]))),
    Таблица = Table.FromRecords(Строки, {"Артикул", "Остаток"}, MissingField.UseNull),
    Итог = fnСток(Таблица, "ЯМ", "FBS", "ЯМ API: остатки FBS", "Нет", "Артикул", null, null, {{"Опубликовано FBS", "Остаток"}}, null, "Склад FBS")
in
    Итог;

shared #"ист WB FBO" = let
    Данные = Odbc.Query("dsn=" & Text.From(П[#"DSN БД"]), "
        SELECT g.article_seller, s.warehouse_name, SUM(s.quantity) AS quantity
        FROM wb.stock s
        LEFT JOIN (
            SELECT DISTINCT ON (article_platform) article_platform, article_seller
            FROM wb.goods
            ORDER BY article_platform, article_seller
        ) g ON g.article_platform = s.article_platform
        GROUP BY g.article_seller, s.warehouse_name
        HAVING SUM(s.quantity) <> 0"),
    Итог = fnСток(Данные, "WB", "FBO", "БД: wb.stock", "Да", "article_seller", null, "warehouse_name", {{"Доступно", "quantity"}}, null, null)
in
    Итог;

shared #"ист WB РБ" = let
    Т = fnФайлExcel(Text.From(П[#"Папка выгрузок МП"]) & "\ВБ_сток_FBO.xlsx", "Sheet1", null),
    Колонки = Table.ColumnNames(Т),
    КолА = List.First(List.Intersect({{"Артикул продавца", "Артикул поставщика", "Артикул"}, Колонки}), null),
    КолК = List.First(List.Intersect({{"Текущий остаток, шт.", "Текущий остаток", "Остаток", "Количество"}, Колонки}), null),
    Проверка = if КолА = null or КолК = null then error "ВБ_сток_FBO.xlsx: не найдены столбцы артикула/остатка" else Т,
    Итог = fnСток(Проверка, "WB", "FBO", "Файл: ВБ_сток_FBO (РБ)", "Да", КолА, null, null, {{"Доступно", КолК}}, null, "WB РБ")
in
    Итог;

shared #"ист WB FBS" = let
    ИзФайла = () =>
        let Т = fnФайлExcel(Text.From(П[#"Папка выгрузок МП"]) & "\WB_stock_FBS.xlsx", "Sheet1", null)
        in fnСток(Т, "WB", "FBS", "Файл: WB_stock_FBS", "Нет", "Артикул продавца", null, null, {{"Опубликовано FBS", "Количество"}}, null, "Мой склад"),
    ИзБД = () =>
        let Д = Odbc.Query("dsn=" & Text.From(П[#"DSN БД"]), "
            SELECT g.article_seller, f.warehouse_name, SUM(f.amount) AS amount
            FROM wb.stock_fbs f
            LEFT JOIN (
                SELECT DISTINCT ON (barcode) barcode, article_seller
                FROM wb.goods
                ORDER BY barcode, article_seller
            ) g ON g.barcode = f.barcode
            GROUP BY g.article_seller, f.warehouse_name")
        in fnСток(Д, "WB", "FBS", "БД: wb.stock_fbs", "Нет", "article_seller", null, "warehouse_name", {{"Опубликовано FBS", "amount"}}, null, null)
in
    if Text.From(П[#"Источник WB FBS"]) = "БД" then ИзБД() else ИзФайла();

shared #"ист ФФ" = let
    Папка = Text.From(П[#"Папка остатков ФФ"]) & "\",
    Казань = fnФайлExcel(Папка & "Остатки_ФФ_Казань.xlsx", "Остатки", null),
    Питер = fnФайлExcel(Папка & "Остатки_ФФ_Питер.xlsx", "Worksheet", null),
    Краснодар = fnФайлExcel(Папка & "Остатки_ФФ_Краснодар.xlsx", "Остатки", null),
    Екб0 = fnФайлExcel(Папка & "Остатки_ФФ_Екатеринбург.xlsx", "Sheet1", null),
    // в WMS24 артикул хранится с префиксом владельца: берём последние 7 символов
    Екб = Table.AddColumn(Екб0, "Артикул продавца", each try Text.End(Text.From([Артикул]), 7) otherwise null),
    Итог = Table.Combine({
        fnСток(Казань, "ФФ", "ФФ", "Файл: Остатки_ФФ_Казань", "Да", "Артикул", null, null, {{"Доступно", "Кол-во"}}, "ФФ Казань", "ФФ Казань"),
        fnСток(Питер, "ФФ", "ФФ", "Файл: Остатки_ФФ_Питер", "Да", "Артикул", null, null, {{"Доступно", "Остаток свободный"}}, "ФФ Питер", "ФФ Питер"),
        fnСток(Краснодар, "ФФ", "ФФ", "Файл: Остатки_ФФ_Краснодар", "Да", "Артикул", null, null, {{"Доступно", "Свободно"}}, "ФФ Краснодар", "ФФ Краснодар"),
        fnСток(Екб, "ФФ", "ФФ", "Файл: Остатки_ФФ_Екатеринбург", "Да", "Артикул продавца", null, null, {{"Доступно", "Доступный остаток"}}, "ФФ Екатеринбург", "ФФ Екатеринбург")})
in
    Итог;

shared #"ист ЦС" = let
    Csv0 = Csv.Document(File.Contents(Text.From(П[#"Папка выгрузок 1С"]) & "\Отчет по обеспечению.csv"),
        [Delimiter = ";", Encoding = 65001, QuoteStyle = QuoteStyle.None]),
    Т = Table.PromoteHeaders(Csv0, [PromoteAllScalars = true]),
    Итог = fnСток(Т, "ЦС", "ЦС", "Файл 1С: Отчет по обеспечению", "Да", "Артикул", null, null,
        {{"Доступно", "Свободно"}, {"Резерв", "Остатки по заказам"}}, "ДМД", "Домодедово")
in
    Итог;

shared #"ист СОХ" = let
    Книга = Excel.Workbook(File.Contents(Text.From(П[#"Папка выгрузок МП"]) & "\Склад_Отв_хранение.xlsx"), null, true),
    Лист = Книга{[Item = "Лист1", Kind = "Sheet"]}[Data],
    // отчёт 1С «Товары на складах»: шапка во второй значимой строке
    Т1 = Table.PromoteHeaders(Лист, [PromoteAllScalars = true]),
    Т2 = Table.SelectRows(Т1, each [Column3] <> null),
    Т3 = Table.PromoteHeaders(Table.Skip(Т2, 1), [PromoteAllScalars = true]),
    КолА = List.First(List.Select(Table.ColumnNames(Т3), each Text.StartsWith(Text.Trim(_), "Номенклатура.Артикул")), "Номенклатура.Артикул "),
    Т = Table.SelectRows(Т3, each not Text.Contains(Text.From(Record.FieldOrDefault(_, КолА, "")), "Склад")),
    Итог = fnСток(Т, "ЦС", "СОХ", "Файл 1С: Склад_Отв_хранение", "Да", КолА, null, null, {{"Доступно", "Конечный остаток"}}, "СОХ", "Ответственное хранение")
in
    Итог;

shared #"ист Не забронировано" = let
    Csv0 = Csv.Document(File.Contents(Text.From(П[#"Папка выгрузок 1С"]) & "\Отчет по сборке.csv"),
        [Delimiter = ";", Encoding = 65001, QuoteStyle = QuoteStyle.None]),
    Т = Table.PromoteHeaders(Csv0, [PromoteAllScalars = true]),
    КолКл = if List.Contains(Table.ColumnNames(Т), "Кластер источник") then "Кластер источник" else null,
    // площадка определяется позже по таблице «Клиенты 1С»: здесь клиент пишется в «Склад»
    Итог = fnСток(Т, "1С", "Не забронировано", "Файл 1С: Отчет по сборке", "Да", "Артикул", КолКл, "Клиент", {{"К отгрузке", "Количество"}}, null, null)
in
    Итог;

shared #"ист Ozon поставки" = let
    Т = fnФайлExcel(Text.From(П[#"Папка выгрузок МП"]) & "\Оз_ Товары в поставках.xlsx", "Chart data", null),
    Время = DateTime.LocalNow(),
    Строки = Table.FromRecords(List.Transform(Table.ToRecords(Т), (r) => [
        Площадка = "Ozon",
        Номер = fnТекст(r[#"Номер поставки"]),
        #"Статус источника" = fnТекст(r[#"Статус поставки"]),
        Локация = fnТекст(r[#"Макролокальный кластер размещения"]),
        Склад = null,
        Дата = try Date.From(r[#"Дата таймслота"]) otherwise null,
        Артикул = fnАрт(r[Артикул]),
        Количество = fnЧисло(r[#"Кол-во (из отчёта Поставки)"]),
        Осталось = fnЧисло(Record.FieldOrDefault(r, "Кол-во в заявках на поставку (из отчёта Остатки)", 0))
                 + fnЧисло(Record.FieldOrDefault(r, "Кол-во в поставках в пути (из отчёта Остатки)", 0)),
        Загружено = Время]))
in
    Строки;

shared #"ист WB поставки" = let
    Время = DateTime.LocalNow(),
    ИзФайла = () =>
        let Т = fnФайлExcel(Text.From(П[#"Папка выгрузок МП"]) & "\ВБ_ Товары в поставках.xlsx", "Chart data", null)
        in Table.FromRecords(List.Transform(Table.ToRecords(Т), (r) => [
            Площадка = "WB", Номер = fnТекст(r[#"Номер поставки"]), #"Статус источника" = fnТекст(r[Статус]),
            Локация = null, Склад = fnТекст(r[Склад]), Дата = try Date.From(r[#"Плановая дата поставки"]) otherwise null,
            Артикул = fnАрт(r[Артикул]), Количество = fnЧисло(r[#"Добавлено в поставку, шт"]),
            Осталось = List.Max({0, fnЧисло(r[#"Добавлено в поставку, шт"]) - fnЧисло(r[#"Поступило в продажу, шт"])}),
            Загружено = Время])),
    ИзБД = () =>
        let Д = Odbc.Query("dsn=" & Text.From(П[#"DSN БД"]), "
            SELECT g.supply_id, i.status, i.warehouse_name, i.supply_date, g.article_seller,
                   SUM(g.quantity) AS quantity, SUM(g.ready_for_sale_quantity) AS ready_for_sale_quantity
            FROM wb.supplies_goods g
            JOIN wb.supplies_info i ON i.supply_id = g.supply_id
            WHERE i.status <> 'Принято'
            GROUP BY g.supply_id, i.status, i.warehouse_name, i.supply_date, g.article_seller")
        in Table.FromRecords(List.Transform(Table.ToRecords(Д), (r) => [
            Площадка = "WB", Номер = fnТекст(r[supply_id]), #"Статус источника" = fnТекст(r[status]),
            Локация = null, Склад = fnТекст(r[warehouse_name]), Дата = try Date.From(r[supply_date]) otherwise null,
            Артикул = fnАрт(r[article_seller]), Количество = fnЧисло(r[quantity]),
            Осталось = List.Max({0, fnЧисло(r[quantity]) - fnЧисло(r[ready_for_sale_quantity])}),
            Загружено = Время]))
in
    if Text.From(П[#"Источник WB поставок"]) = "БД" then ИзБД() else ИзФайла();

shared #"ист YM поставки" = let
    Кампания = Text.From(Ключи[ym_campaign_id]),
    Время = DateTime.LocalNow(),
    СтрЗаявок = (Токен as nullable text) as record =>
        let
            Q = if Токен = null or Токен = "" then [limit = "100"] else [limit = "100", pageToken = Токен],
            Р = fnYM("v2/campaigns/" & Кампания & "/supply-requests", Q, [requestTypes = {"SUPPLY"}])[result]
        in
            [R = try Р[requests] otherwise {}, Next = try Р[paging][nextPageToken] otherwise null],
    Заявки0 = List.Combine(List.Generate(() => СтрЗаявок(null), each _ <> null,
        each if [Next] = null or [Next] = "" then null else СтрЗаявок([Next]), each [R])),
    Активные = List.Select(Заявки0, each _[type] = "SUPPLY" and not List.Contains({"FINISHED", "CANCELLED", "INVALID"}, _[status])),
    Группа = (С as text) as text =>
        if List.Contains({"CREATED", "VALIDATED", "PUBLISHED", "ACCEPTED_BY_WAREHOUSE_SYSTEM", "REGISTERED_IN_ELECTRONIC_QUEUE", "CANCELLATION_REJECTED"}, С) then "Запланировано"
        else if List.Contains({"ARRIVED_TO_SERVICE", "ARRIVED_TO_XDOC_SERVICE", "SHIPPED_TO_SERVICE"}, С) then "В пути"
        else if List.Contains({"WAREHOUSE_HANDLING", "WAREHOUSE_SIGNED_ACT"}, С) then "На приемке"
        else С,
    Товары = (ID as number) as list =>
        let
            Стр = (Токен as nullable text) as record =>
                let
                    Q = if Токен = null or Токен = "" then [limit = "500"] else [limit = "500", pageToken = Токен],
                    Р = fnYM("v2/campaigns/" & Кампания & "/supply-requests/items", Q, [requestId = ID])[result]
                in
                    [I = try Р[items] otherwise {}, Next = try Р[paging][nextPageToken] otherwise null]
        in
            List.Combine(List.Generate(() => Стр(null), each _ <> null,
                each if [Next] = null or [Next] = "" then null else Стр([Next]), each [I])),
    Строки = List.Combine(List.Transform(Активные, (з) =>
        let
            Ид = з[id],
            Склад = try з[targetLocation][name] otherwise null,
            Дата = try Date.From(DateTimeZone.From(з[targetLocation][requestedDate])) otherwise null
        in
            List.Transform(Товары(Number.From(Ид[id])), (t) =>
                let
                    План = fnЧисло(try t[counters][planCount] otherwise 0),
                    Факт = fnЧисло(try t[counters][factCount] otherwise 0)
                in [
                    Площадка = "ЯМ", Номер = Text.From(Ид[marketplaceRequestId]), #"Статус источника" = Группа(з[status]),
                    Локация = null, Склад = Склад, Дата = Дата, Артикул = fnАрт(t[offerId]),
                    Количество = План, Осталось = List.Max({0, План - Факт}), Загружено = Время]))),
    Итог = Table.FromRecords(Строки, type table [Площадка = text, Номер = nullable text, #"Статус источника" = nullable text,
        Локация = nullable text, Склад = nullable text, Дата = nullable date, Артикул = nullable text,
        Количество = number, Осталось = number, Загружено = datetime])
in
    Итог;

shared #"ист Справочник" = let
    Книга = Excel.Workbook(File.Contents(Text.From(П[#"Файл справочника"])), null, true),
    Лист = Книга{[Item = "Артикулы МП", Kind = "Sheet"]}[Data],
    Т = Table.PromoteHeaders(Table.Skip(Лист, 1), [PromoteAllScalars = true]),
    Строки = Table.FromRecords(List.Transform(Table.ToRecords(Т), (r) => [
        Артикул = fnАрт(r[#"Артикул МП"]),
        Наименование = fnТекст(r[Номенклатура]),
        Бренд = fnТекст(r[Бренд]),
        Серия = fnТекст(r[Серия]),
        #"Категория товара" = fnТекст(Record.FieldOrDefault(r, "Категория для сезонности", null)),
        Тип = fnТекст(Record.FieldOrDefault(r, "Заведено", null)),
        Штрихкод = let ш = Record.FieldOrDefault(r, "Штрихкод МП правильный", null)
                   in if ш = null then null else if Value.Is(ш, type number) then Number.ToText(ш, "0") else Text.Trim(Text.From(ш)),
        #"Категория Ozon" = fnТекст(r[#"Категория Озон"]),
        #"Категория WB" = fnТекст(r[#"Категория ВБ"]),
        #"Категория ЯМ" = fnТекст(r[#"Категория ЯМ"]),
        #"ABC Ozon" = let x = fnТекст(r[#"ABC Озон"]) in if x = null then "Без ABC" else x,
        #"ABC WB" = let x = fnТекст(r[#"ABC ВБ"]) in if x = null then "Без ABC" else x,
        #"ABC ЯМ" = let x = fnТекст(r[#"ABC ЯМ"]) in if x = null then "Без ABC" else x])),
    Итог = Table.Distinct(Table.SelectRows(Строки, each [Артикул] <> null), {"Артикул"})
in
    Итог;

shared #"ист Статусы 1С" = let
    ИзФайла = () =>
        let Т = fnФайлExcel(Text.From(П[#"Папка выгрузок МП"]) & "\Статусы_1С.xlsx", "Лист1", null)
        in Table.SelectRows(Table.FromRecords(List.Transform(Table.ToRecords(Т), (r) => [
            Артикул = fnАрт(r[Артикул]), Свойство = fnТекст(r[Свойство]), Значение = fnТекст(r[Значение])])),
            each [Артикул] <> null and [Свойство] = "МК_Статус"),
    ИзБД = () =>
        let Д = Odbc.Query("dsn=" & Text.From(П[#"DSN БД"]), "
            SELECT n.article AS article, v.value_text AS value_text
            FROM onec.nomenclature_property_values v
            JOIN onec.properties p ON p.id = v.property_id
            JOIN onec.nomenclature n ON n.id = v.nomenclature_id
            WHERE p.name = 'МК_Статус'
              AND NOT COALESCE(n.is_deleted::boolean, false)
              AND n.article LIKE 'M%'")
        in Table.SelectRows(Table.FromRecords(List.Transform(Table.ToRecords(Д), (r) => [
            Артикул = fnАрт(r[article]), Свойство = "МК_Статус", Значение = fnТекст(r[value_text])])), each [Артикул] <> null),
    Данные = if Text.From(П[#"Источник статусов 1С"]) = "БД" then ИзБД() else ИзФайла(),
    Итог = Table.Group(Данные, {"Артикул"}, {{"Статус 1С", each Text.Combine(List.Sort(List.Distinct(List.RemoveNulls([Значение]))), " / "), type text}})
in
    Итог;

shared #"ист Логистика" = let
    Книга = Excel.Workbook(File.Contents(Text.From(П[#"Папка выгрузок МП"]) & "\Логистические параметры_1С.xlsx"), null, true),
    Лист = Книга{[Item = "Лист1", Kind = "Sheet"]}[Data],
    Т = Table.PromoteHeaders(Table.Skip(Лист, 4), [PromoteAllScalars = true]),
    КолА = List.First(List.Select(Table.ColumnNames(Т), each Text.Trim(_) = "Артикул"), "Артикул "),
    Строки = Table.FromRecords(List.Transform(Table.ToRecords(Т), (r) => [
        Артикул = fnАрт(Record.Field(r, КолА)),
        Коробка = fnТекст(Record.FieldOrDefault(r, "Коробка для заказа", null)),
        Кратность = fnЧисло(Record.FieldOrDefault(r, "Количество штук в коробке", null))])),
    Сорт = Table.Buffer(Table.Sort(Table.SelectRows(Строки, each [Артикул] <> null), {{"Артикул", Order.Ascending}, {"Коробка", Order.Descending}})),
    Итог = Table.Distinct(Table.SelectColumns(Сорт, {"Артикул", "Кратность"}), {"Артикул"})
in
    Итог;

shared #"ист Факт продаж" = let
    Т = fnФайлExcel(Text.From(П[#"Папка выгрузок МП"]) & "\Среднедневные продажи_МП.xlsx", "среднедневные продажи", null),
    Строки = Table.FromRecords(List.Transform(Table.ToRecords(Т), (r) => [
        Артикул = fnАрт(r[Артикул]),
        #"Факт Ozon" = fnЧисло(Record.FieldOrDefault(r, "Ozon усеченное 10%", null)),
        #"Факт WB" = fnЧисло(Record.FieldOrDefault(r, "WB усеченное 10%", null)),
        #"Факт ЯМ" = fnЧисло(Record.FieldOrDefault(r, "YM усеченное 10%", null))])),
    Итог = Table.Group(Table.SelectRows(Строки, each [Артикул] <> null), {"Артикул"}, {
        {"Факт Ozon", each List.Sum([Факт Ozon]), type number},
        {"Факт WB", each List.Sum([Факт WB]), type number},
        {"Факт ЯМ", each List.Sum([Факт ЯМ]), type number}})
in
    Итог;

shared #"ист Производство" = let
    Csv0 = Csv.Document(File.Contents(Text.From(П[#"Папка выгрузок 1С"]) & "\Остатки по заказам на производство.csv"),
        [Delimiter = ";", Encoding = 65001, QuoteStyle = QuoteStyle.None]),
    Т = Table.PromoteHeaders(Csv0, [PromoteAllScalars = true]),
    Строки = Table.FromRecords(List.Transform(Table.ToRecords(Т), (r) => [
        Артикул = fnАрт(r[Артикул]), Количество = fnЧисло(r[КоличествоОстаток])])),
    Итог = Table.Group(Table.SelectRows(Строки, each [Артикул] <> null), {"Артикул"}, {{"В производстве", each List.Sum([Количество]), type number}})
in
    Итог;

// =====================================================================
// ЭТАП 1 — загрузка источников в книгу (листы «и_…»)
// =====================================================================

shared #"1 Остатки" = let
    Части = {
        try Table.Buffer(#"ист Ozon FBO") otherwise null, try Table.Buffer(#"ист Ozon FBS") otherwise null,
        try Table.Buffer(#"ист YM FBY") otherwise null, try Table.Buffer(#"ист YM FBS") otherwise null,
        try Table.Buffer(#"ист WB FBO") otherwise null, try Table.Buffer(#"ист WB РБ") otherwise null, try Table.Buffer(#"ист WB FBS") otherwise null,
        try Table.Buffer(#"ист ФФ") otherwise null, try Table.Buffer(#"ист ЦС") otherwise null, try Table.Buffer(#"ист СОХ") otherwise null,
        try Table.Buffer(#"ист Не забронировано") otherwise null},
    // источник с ошибкой не роняет обновление: его строки отсутствуют, «Контроль» покажет «Нет данных»
    Итог = Table.Combine(List.RemoveNulls(Части))
in
    Итог;

shared #"1 Поставки" = let
    Склады = fnТаблица("tblСклады"),
    Статусы = fnТаблица("tblСтатусы"),
    Все = Table.Combine(List.RemoveNulls({try Table.Buffer(#"ист Ozon поставки") otherwise null, try Table.Buffer(#"ист WB поставки") otherwise null, try Table.Buffer(#"ист YM поставки") otherwise null})),
    КлючСклада = Table.AddColumn(Все, "К", each [Площадка] & "|" & (if [Площадка] = "ЯМ" then "FBY" else "FBO") & "|" & (if [Склад] = null then "" else [Склад])),
    Справ = Table.AddColumn(Склады, "К", each Text.From([Площадка]) & "|" & Text.From([Канал]) & "|" & Text.From([Склад источника])),
    СЛок = Table.NestedJoin(КлючСклада, {"К"}, Справ, {"К"}, "С", JoinKind.LeftOuter),
    Лок = Table.AddColumn(СЛок, "Лок", each
        if not Table.IsEmpty([С]) then [С]{0}[Локация]
        else if [Локация] <> null then [Локация]
        else if [Площадка] = "WB" then "РФ" else "Не сопоставлено", type text),
    СтКлюч = Table.AddColumn(Статусы, "КС", each Text.From([Площадка]) & "|" & Text.From([Статус источника])),
    Л2 = Table.AddColumn(Лок, "КС", each [Площадка] & "|" & (if [Статус источника] = null then "" else [Статус источника])),
    СЭтап = Table.NestedJoin(Л2, {"КС"}, СтКлюч, {"КС"}, "Э", JoinKind.LeftOuter),
    Этап = Table.AddColumn(СЭтап, "Этап", each if Table.IsEmpty([Э]) then "Неизвестно" else [Э]{0}[Этап], type text),
    Итог = Table.SelectColumns(Table.RenameColumns(Table.RemoveColumns(Этап, {"Локация"}), {{"Лок", "Локация"}}),
        {"Площадка", "Номер", "Статус источника", "Этап", "Локация", "Склад", "Дата", "Артикул", "Количество", "Осталось", "Загружено"}),
    Типы = Table.TransformColumnTypes(Итог, {{"Дата", type date}, {"Количество", type number}, {"Осталось", type number}, {"Загружено", type datetime}}),
    Возраст = Table.AddColumn(Типы, "Возраст, дн", each if [Дата] = null then null else Duration.Days(Date.From(DateTime.LocalNow()) - [Дата]), type nullable number)
in
    Возраст;

shared #"1 Справочник SKU" = let
    Справ = #"ист Справочник",
    Ст = try Table.Buffer(#"ист Статусы 1С") otherwise #table(type table [Артикул = text, #"Статус 1С" = text], {}),
    Лог = try Table.Buffer(#"ист Логистика") otherwise #table(type table [Артикул = text, Кратность = number], {}),
    Факт = try Table.Buffer(#"ист Факт продаж") otherwise #table(type table [Артикул = text, #"Факт Ozon" = number, #"Факт WB" = number, #"Факт ЯМ" = number], {}),
    Пр = try Table.Buffer(#"ист Производство") otherwise #table(type table [Артикул = text, #"В производстве" = number], {}),
    Ш1 = Table.ExpandTableColumn(Table.NestedJoin(Справ, {"Артикул"}, Ст, {"Артикул"}, "Ст", JoinKind.LeftOuter), "Ст", {"Статус 1С"}),
    Ш2 = Table.ExpandTableColumn(Table.NestedJoin(Ш1, {"Артикул"}, Лог, {"Артикул"}, "Лог", JoinKind.LeftOuter), "Лог", {"Кратность"}),
    Ш3 = Table.ExpandTableColumn(Table.NestedJoin(Ш2, {"Артикул"}, Факт, {"Артикул"}, "Ф", JoinKind.LeftOuter), "Ф", {"Факт Ozon", "Факт WB", "Факт ЯМ"}),
    Ш4 = Table.ExpandTableColumn(Table.NestedJoin(Ш3, {"Артикул"}, Пр, {"Артикул"}, "П", JoinKind.LeftOuter), "П", {"В производстве"}),
    Заполнить = Table.TransformColumns(Ш4, {
        {"Статус 1С", each if _ = null then "Нет статуса" else _, type text},
        {"Кратность", each if _ = null or _ <= 0 then 1 else _, type number},
        {"Факт Ozon", each if _ = null then 0 else _, type number},
        {"Факт WB", each if _ = null then 0 else _, type number},
        {"Факт ЯМ", each if _ = null then 0 else _, type number},
        {"В производстве", each if _ = null then 0 else _, type number}}),
    Итог = Table.AddColumn(Заполнить, "Загружено", each DateTime.LocalNow(), type datetime)
in
    Итог;

shared #"1 Доли каналов БД" = let
    Пусто = #table(type table [Площадка = text, Артикул = text, Склад = text, Шт = number], {}),
    Дней = Text.From(Number.RoundDown(fnЧисло(П[#"Окно факта, дней"]))),
    Запрос = () =>
        let
            Д = Odbc.Query("dsn=" & Text.From(П[#"DSN БД"]), "
                SELECT 'Ozon' AS mp, article_seller,
                       CASE WHEN delivery_schema = 'FBO' THEN 'FBO' ELSE COALESCE(shipment_warehouse, 'FBS') END AS wh,
                       SUM(pcs) AS pcs
                FROM ozon.orders
                WHERE date >= CURRENT_DATE - " & Дней & "
                GROUP BY 1, 2, 3
                UNION ALL
                SELECT 'WB' AS mp, article_seller,
                       CASE WHEN warehouse_type = 'Склад WB' THEN 'FBO' ELSE COALESCE(warehouse, 'FBS') END AS wh,
                       COUNT(*) AS pcs
                FROM wb.orders
                WHERE date >= CURRENT_DATE - " & Дней & "
                GROUP BY 1, 2, 3"),
            Строки = Table.FromRecords(List.Transform(Table.ToRecords(Д), (r) => [
                Площадка = Text.From(r[mp]), Артикул = fnАрт(r[article_seller]), Склад = Text.From(r[wh]), Шт = fnЧисло(r[pcs])]),
                type table [Площадка = text, Артикул = nullable text, Склад = text, Шт = number])
        in
            Table.SelectRows(Строки, each [Артикул] <> null)
in
    if Text.From(П[#"Доли каналов из БД"]) = "Да" then Запрос() else Пусто;

// =====================================================================
// ЭТАП 2 — модель (читает только таблицы этой книги, без API)
// =====================================================================

shared SKU = let
    Т = fnТаблица("и_SKU"),
    Типы = Table.TransformColumnTypes(Т, {{"Артикул", type text}, {"Кратность", type number}, {"Факт Ozon", type number},
        {"Факт WB", type number}, {"Факт ЯМ", type number}, {"В производстве", type number}})
in
    Table.Buffer(Типы);

shared #"2 Сток" = let
    О0 = fnТаблица("и_Остатки"),
    О = Table.TransformColumnTypes(О0, {{"Количество", type number}, {"Загружено", type datetime}}),
    // поступления WB и ЯМ — из реестра поставок; у Ozon заявки и транзит приходят в API остатков
    П0 = Table.TransformColumnTypes(fnТаблица("и_Поставки"), {{"Осталось", type number}, {"Загружено", type datetime}}),
    Пайп = Table.FromRecords(List.Transform(Table.ToRecords(Table.SelectRows(П0, each List.Contains({"WB", "ЯМ"}, [Площадка]) and [Осталось] > 0 and [Этап] <> "Неизвестно")), (r) => [
        Площадка = r[Площадка], Канал = if r[Площадка] = "ЯМ" then "FBY" else "FBO", Локация = r[Локация], Склад = r[Склад],
        Артикул = r[Артикул], Показатель = if r[Этап] = "Заявка" then "Заявки" else "В пути", Количество = r[Осталось],
        Физический = "Да", Источник = "Поставки " & r[Площадка], Загружено = r[Загружено]]),
        type table [Площадка = text, Канал = text, Локация = nullable text, Склад = nullable text, Артикул = nullable text,
            Показатель = text, Количество = number, Физический = text, Источник = text, Загружено = datetime]),
    Все = Table.Combine({О, Пайп}),
    // «Не забронировано»: клиент 1С -> площадка/канал/локация
    Кл = fnТаблица("tblКлиенты"),
    Кл2 = Table.AddColumn(Кл, "Ключ", each Text.Trim(Text.From([#"Клиент 1С"]))),
    Ал = Table.AddColumn(fnТаблица("tblКластеры"), "Ключ", each Text.From([Площадка]) & "|" & Text.From([Кластер источника])),
    СКл = Table.NestedJoin(Table.AddColumn(Все, "КК", each if [Площадка] = "1С" then Text.Trim(if [Склад] = null then "" else [Склад]) else null),
        {"КК"}, Кл2, {"Ключ"}, "Кл", JoinKind.LeftOuter),
    Клиенты = Table.FromRecords(List.Transform(Table.ToRecords(СКл), (r) =>
        if r[Площадка] <> "1С" then Record.RemoveFields(r, {"КК", "Кл"})
        else if Table.IsEmpty(r[Кл]) then Record.RemoveFields(r & [Площадка = "1С", Канал = "Клиент не сопоставлен"], {"КК", "Кл"})
        else
            let к = r[Кл]{0},
                пл = Text.From(к[Площадка]),
                лок = if к[Локация] <> null then Text.From(к[Локация])
                      else if пл = "Ozon" then
                          let а = Table.SelectRows(Ал, each [Ключ] = "Ozon|" & (if r[Локация] = null then "" else r[Локация]))
                          in if Table.IsEmpty(а) then r[Локация] else Text.From(а{0}[Локация])
                      else "РФ"
            in Record.RemoveFields(r & [Площадка = пл, Канал = Text.From(к[Канал]), Локация = лок, Склад = "Отгрузка с ЦС (без брони)"], {"КК", "Кл"}))),
    // склад -> локация по таблице «Склады»
    Ск = Table.AddColumn(fnТаблица("tblСклады"), "Ключ", each Text.From([Площадка]) & "|" & Text.From([Канал]) & "|" & Text.From([Склад источника])),
    СС = Table.NestedJoin(Table.AddColumn(Клиенты, "КС", each [Площадка] & "|" & [Канал] & "|" & (if [Склад] = null then "" else [Склад])),
        {"КС"}, Ск, {"Ключ"}, "Ск", JoinKind.LeftOuter),
    Лок = Table.FromRecords(List.Transform(Table.ToRecords(СС), (r) =>
        let
            найдено = not Table.IsEmpty(r[Ск]),
            лок = if найдено then Text.From(r[Ск]{0}[Локация])
                  else if r[Канал] = "FBS" then "Не сопоставлено"
                  else if r[Площадка] = "WB" and r[Канал] = "FBO" then "РФ"
                  else if r[Локация] = null then "Не сопоставлено"
                  else r[Локация],
            исключ = найдено and Text.From(r[Ск]{0}[Учитывать]) = "Нет"
        in
            Record.RemoveFields(r & [Локация = лок, Показатель = if исключ then "Исключено" else r[Показатель]], {"КС", "Ск"}))),
    // атрибуты SKU
    СSKU = Table.ExpandTableColumn(Table.NestedJoin(Лок, {"Артикул"}, SKU, {"Артикул"}, "S", JoinKind.LeftOuter), "S",
        {"Наименование", "Статус 1С", "ABC Ozon", "ABC WB", "ABC ЯМ"}),
    СABC = Table.AddColumn(СSKU, "ABC", each
        if [Площадка] = "Ozon" then [ABC Ozon] else if [Площадка] = "WB" then [ABC WB] else if [Площадка] = "ЯМ" then [ABC ЯМ]
        else if [Площадка] = "ФФ" then List.Min(List.RemoveNulls({[ABC Ozon], [ABC WB]}), "Без ABC") else null, type text),
    Группа = Table.Group(СABC, {"Площадка", "Канал", "Локация", "Склад", "Артикул", "Наименование", "ABC", "Статус 1С", "Показатель", "Физический", "Источник"}, {
        {"Количество", each List.Sum([Количество]), type number},
        {"Загружено", each List.Max([Загружено]), type datetime}}),
    Итог = Table.TransformColumns(Группа, {{"Наименование", each if _ = null then "Нет в справочнике" else _, type text},
        {"Статус 1С", each if _ = null then "Нет в справочнике" else _, type text}})
in
    Table.Buffer(Итог);

shared #"3 Расчёт" = let
    С = #"2 Сток",
    Норм = Table.Buffer(fnТаблица("tblНормативы")),
    МинСпрос = fnЧисло(П[#"Мин. спрос в локации, шт/день"]),
    ПорогОкр = fnЧисло(П[#"Порог округления до короба"]),
    СОХвРесурсе = Text.From(П[#"Учитывать СОХ в ресурсе ЦС"]) = "Да",
    Месяц = Date.From(П[#"Месяц плана"]),
    Дней = Date.DaysInMonth(Месяц),
    // ----- план
    Спрос0 = fnТаблица("tblСпрос"),
    ИмяМес = Date.ToText(Месяц, "yyyy-MM"),
    КолМес = List.First(List.Select(Table.ColumnNames(Спрос0), each Text.StartsWith(Text.Trim(_), ИмяМес)), null),
    ПланСтроки = if КолМес = null then error "На листе «Спрос» нет столбца " & ИмяМес else
        Table.FromRecords(List.Transform(Table.ToRecords(Спрос0), (r) => [
            Площадка = fnПлощадка(r[Маркетплейс]), Артикул = fnАрт(r[Артикул]), План = fnЧисло(Record.Field(r, КолМес))]),
            type table [Площадка = nullable text, Артикул = nullable text, План = number]),
    План = Table.Group(Table.SelectRows(ПланСтроки, each [Площадка] <> null and [Артикул] <> null), {"Площадка", "Артикул"},
        {{"План", each List.Sum([План]), type number}}),
    // ----- доли каналов: SKU из БД (>=30 шт), иначе уровень площадки из БД, иначе таблица «Доли каналов»
    ДК = Table.TransformColumns(fnТаблица("tblДолиКаналов"), {{"Доля", fnЧисло, type number}, {"Площадка", Text.From}, {"Канал", Text.From}}),
    Склады = fnТаблица("tblСклады"),
    ДБ0 = Table.TransformColumnTypes(fnТаблица("и_ДолиКаналов"), {{"Шт", type number}}),
    ИспБД = Text.From(П[#"Доли каналов из БД"]) = "Да" and not Table.IsEmpty(ДБ0),
    ФФСклады = Table.SelectRows(Склады, each Text.From([Канал]) = "FBS" and Text.StartsWith(Text.From([Локация]), "ФФ")),
    ДБ1 = Table.AddColumn(ДБ0, "Канал", each
        if [Склад] = "FBO" then "FBO"
        else if not Table.IsEmpty(Table.SelectRows(ФФСклады, (s) => Text.From(s[Площадка]) = [Площадка] and Text.From(s[#"Склад источника"]) = [Склад])) then "ФФ"
        else "FBO", type text),   // FBS с ЦС — подстраховка FBO, относим к FBO
    ДБ = Table.Group(ДБ1, {"Площадка", "Артикул", "Канал"}, {{"Шт", each List.Sum([Шт]), type number}}),
    ДБИт = Table.Group(ДБ, {"Площадка", "Артикул"}, {{"Итого", each List.Sum([Шт]), type number}}),
    ДолиSKU = Table.SelectRows(Table.ExpandTableColumn(Table.NestedJoin(ДБ, {"Площадка", "Артикул"}, ДБИт, {"Площадка", "Артикул"}, "И", JoinKind.Inner), "И", {"Итого"}), each [Итого] >= 30),
    ДолиSKU2 = Table.AddColumn(ДолиSKU, "Доля", each [Шт] / [Итого], type number),
    ДБМП = Table.Group(ДБ, {"Площадка", "Канал"}, {{"Шт", each List.Sum([Шт]), type number}}),
    ДолиМП = Table.AddColumn(ДБМП, "Доля", each [Шт] / List.Sum(Table.SelectRows(ДБМП, (x) => x[Площадка] = [Площадка])[Шт]), type number),
    СДолями = Table.AddColumn(План, "Каналы", each
        let
            пл = [Площадка], а = [Артикул],
            s = if ИспБД then Table.SelectRows(ДолиSKU2, (x) => x[Площадка] = пл and x[Артикул] = а) else #table({"Канал", "Доля"}, {}),
            m = if ИспБД then Table.SelectRows(ДолиМП, (x) => x[Площадка] = пл) else #table({"Канал", "Доля"}, {}),
            b = Table.SelectRows(ДК, (x) => x[Площадка] = пл)
        in
            Table.SelectColumns(if not Table.IsEmpty(s) then s else if not Table.IsEmpty(m) then m else b, {"Канал", "Доля"})),
    ПланКан = Table.ExpandTableColumn(СДолями, "Каналы", {"Канал", "Доля"}, {"Канал", "ДоляК"}),
    СФактом = Table.ExpandTableColumn(Table.NestedJoin(ПланКан, {"Артикул"}, SKU, {"Артикул"}, "S", JoinKind.LeftOuter), "S", {"Факт Ozon", "Факт WB", "Факт ЯМ"}),
    СФакт2 = Table.AddColumn(СФактом, "ФактМП", each
        let ф = if [Площадка] = "Ozon" then [Факт Ozon] else if [Площадка] = "WB" then [Факт WB] else [Факт ЯМ] in if ф = null then 0 else ф, type number),
    ПланКан2 = Table.AddColumn(СФакт2, "Цель", each if [Канал] = "ФФ" then "ФФ" else [Площадка], type text),
    // ----- доли локаций (нормируются среди «Обслуживается = Да»)
    ДЛ0 = Table.SelectRows(Table.TransformColumns(fnТаблица("tblДолиЛокаций"), {{"Доля", fnЧисло, type number}}), each Text.From([Обслуживается]) = "Да"),
    ДЛСум = Table.Group(ДЛ0, {"Площадка", "Канал"}, {{"Сумма", each List.Sum([Доля]), type number}}),
    ДЛ = Table.AddColumn(Table.ExpandTableColumn(Table.NestedJoin(ДЛ0, {"Площадка", "Канал"}, ДЛСум, {"Площадка", "Канал"}, "С", JoinKind.LeftOuter), "С", {"Сумма"}),
        "ДоляЛ", each if [Сумма] > 0 then [Доля] / [Сумма] else 0, type number),
    ЕстьЛок = List.Distinct(List.Transform(Table.ToRecords(ДЛ), each Text.From(_[Площадка]) & "|" & Text.From(_[Канал]))),
    СЛок = Table.NestedJoin(ПланКан2, {"Цель", "Канал"}, Table.SelectColumns(ДЛ, {"Площадка", "Канал", "Локация", "ДоляЛ"}), {"Площадка", "Канал"}, "Л", JoinKind.LeftOuter),
    СЛок2 = Table.ExpandTableColumn(СЛок, "Л", {"Локация", "ДоляЛ"}),
    Спрос = Table.FromRecords(List.Transform(Table.ToRecords(СЛок2), (r) =>
        let дл = if r[ДоляЛ] = null then 1 else r[ДоляЛ] in [
            Площадка = r[Цель], Канал = r[Канал], Локация = if r[Локация] = null then "Всего" else r[Локация], Артикул = r[Артикул],
            Спрос_мес = r[План] * r[ДоляК] * дл, Факт_день = r[ФактМП] * r[ДоляК] * дл,
            Доступно = null, #"В пути" = null, Заявки = null, #"К отгрузке" = null]),
        type table [Площадка = text, Канал = text, Локация = text, Артикул = text, Спрос_мес = number, Факт_день = number,
            Доступно = nullable number, #"В пути" = nullable number, Заявки = nullable number, #"К отгрузке" = nullable number]),
    // ----- остатки в разрезе расчёта
    Внеш = Table.SelectRows(С, each List.Contains({"Ozon", "WB", "ЯМ", "ФФ"}, [Площадка]) and List.Contains({"FBO", "FBY", "ФФ"}, [Канал])
        and List.Contains({"Доступно", "В пути", "Заявки", "К отгрузке"}, [Показатель])),
    ВнешЛ = Table.TransformColumns(Table.AddColumn(Внеш, "ЛокР", each if List.Contains(ЕстьЛок, [Площадка] & "|" & [Канал]) then [Локация] else "Всего", type text), {}),
    СтокАгр0 = Table.Group(ВнешЛ, {"Площадка", "Канал", "ЛокР", "Артикул", "Показатель"}, {{"Q", each List.Sum([Количество]), type number}}),
    СтокАгр = Table.RenameColumns(Table.Pivot(СтокАгр0, {"Доступно", "В пути", "Заявки", "К отгрузке"}, "Показатель", "Q", List.Sum), {{"ЛокР", "Локация"}}),
    СтокАгр2 = Table.AddColumn(Table.AddColumn(СтокАгр, "Спрос_мес", each null, type nullable number), "Факт_день", each null, type nullable number),
    Объед = Table.Combine({Спрос, Table.SelectColumns(СтокАгр2, Table.ColumnNames(Спрос), MissingField.UseNull)}),
    Сумм = Table.Group(Объед, {"Площадка", "Канал", "Локация", "Артикул"}, {
        {"Доступно", each List.Sum(List.RemoveNulls([Доступно]) & {0}), type number},
        {"В пути", each List.Sum(List.RemoveNulls([#"В пути"]) & {0}), type number},
        {"Заявки", each List.Sum(List.RemoveNulls([Заявки]) & {0}), type number},
        {"К отгрузке", each List.Sum(List.RemoveNulls([#"К отгрузке"]) & {0}), type number},
        {"Спрос_мес", each List.Sum(List.RemoveNulls([Спрос_мес]) & {0}), type number},
        {"Факт_день", each List.Sum(List.RemoveNulls([Факт_день]) & {0}), type number}}),
    Значимые = Table.SelectRows(Сумм, each [Доступно] + [#"В пути"] + [Заявки] + [#"К отгрузке"] + [Спрос_мес] > 0),
    // ----- атрибуты и нормативы
    САтр = Table.ExpandTableColumn(Table.NestedJoin(Значимые, {"Артикул"}, SKU, {"Артикул"}, "S", JoinKind.LeftOuter), "S",
        {"Наименование", "Категория товара", "Статус 1С", "ABC Ozon", "ABC WB", "ABC ЯМ", "Категория Ozon", "Категория WB", "Категория ЯМ", "Кратность"}),
    Вывод = {"На вывод", "Закрыт"},
    СКлассом = Table.FromRecords(List.Transform(Table.ToRecords(САтр), (r) =>
        let
            пл = r[Площадка],
            abc = if r[Наименование] = null then "Без ABC"
                  else if пл = "Ozon" then r[ABC Ozon] else if пл = "WB" then r[ABC WB] else if пл = "ЯМ" then r[ABC ЯМ]
                  else List.Min(List.RemoveNulls({r[ABC Ozon], r[ABC WB]}), "Без ABC"),
            кат = if r[Наименование] = null then "Нет в справочнике"
                  else if пл = "Ozon" then r[Категория Ozon] else if пл = "WB" then r[Категория WB] else if пл = "ЯМ" then r[Категория ЯМ]
                  else if r[Категория Ozon] = r[Категория WB] then r[Категория Ozon] else Text.From(r[Категория Ozon]) & " / " & Text.From(r[Категория WB]),
            выв = if r[Наименование] = null then false
                  else if пл = "ФФ" then List.Contains(Вывод, r[Категория Ozon]) and List.Contains(Вывод, r[Категория WB])
                  else List.Contains(Вывод, кат)
        in
            Record.RemoveFields(r, {"ABC Ozon", "ABC WB", "ABC ЯМ", "Категория Ozon", "Категория WB", "Категория ЯМ"}) &
            [ABC = abc, #"Категория МП" = кат, Вывод = выв,
             Наименование = if r[Наименование] = null then "Нет в справочнике" else r[Наименование],
             #"Статус 1С" = if r[#"Статус 1С"] = null then "Нет в справочнике" else r[#"Статус 1С"],
             Кратность = if r[Кратность] = null then 1 else r[Кратность]])),
    СНорм = Table.ExpandTableColumn(Table.NestedJoin(СКлассом, {"Площадка", "Канал", "ABC"}, Норм, {"Площадка", "Канал", "ABC"}, "Н", JoinKind.LeftOuter), "Н",
        {"Цель DOS", "Порог риска DOS", "Порог оверстока DOS"}, {"Цель_DOS", "Порог_риска", "Порог_оверстока"}),
    // ----- показатели
    Расч = Table.FromRecords(List.Transform(Table.ToRecords(СНорм), (r) =>
        let
            цель = fnЧисло(r[Цель_DOS]), риск = fnЧисло(r[Порог_риска]), овер = fnЧисло(r[Порог_оверстока]),
            сд = r[Спрос_мес] / Дней,
            запас = r[Доступно] + r[#"В пути"] + r[Заявки] + r[#"К отгрузке"],
            цз = сд * цель,
            dos = if сд > 0 then Number.Round(r[Доступно] / сд, 1) else null,
            dos2 = if сд > 0 then Number.Round(запас / сд, 1) else null,
            мало = сд > 0 and сд < МинСпрос,
            потр = if r[Вывод] or мало then 0 else Number.RoundUp(List.Max({0, цз - запас}) - 0.000001),
            кр = r[Кратность],
            потрОкр = if потр > 0 then Number.RoundDown(потр / кр + (1 - ПорогОкр)) * кр else 0,
            статус = if сд <= 0 then "0. Нет спроса"
                     else if мало then "0. Мало спроса"
                     else if r[Доступно] <= 0 then "1. Нет в наличии"
                     else if dos < риск then "2. Риск"
                     else if dos2 < цель then "3. Ниже цели"
                     else if dos > овер then "5. Оверсток"
                     else "4. Норма",
            действие = if r[Вывод] then "Не пополнять (вывод)"
                       else if потрОкр > 0 then "Допоставить"
                       else if статус = "1. Нет в наличии" or статус = "2. Риск" then "Ждать поставку"
                       else if статус = "5. Оверсток" then "Излишек"
                       else "—"
        in
            r & [Цель_DOS = цель, Порог_риска = риск, Порог_оверстока = овер, Спрос_день = Number.Round(сд, 2),
                 Факт_день = Number.Round(r[Факт_день], 2), Спрос_мес = Number.Round(r[Спрос_мес], 2),
                 Запас_с_поступлениями = запас, Целевой_запас = Number.Round(цз, 2), DOS_тек = dos, DOS_с_пост = dos2,
                 Статус = статус, Действие = действие, Потребность = потр, Потребность_окр = потрОкр])),
    // ----- распределение свободного ЦС пропорционально потребности (без двойного распределения)
    ЦС = Table.Group(Table.SelectRows(С, each [Площадка] = "ЦС" and [Показатель] = "Доступно" and ([Канал] = "ЦС" or (СОХвРесурсе and [Канал] = "СОХ"))),
        {"Артикул"}, {{"Ресурс", each List.Sum([Количество]), type number}}),
    ПотрSKU = Table.Group(Расч, {"Артикул"}, {{"ПотрВсего", each List.Sum([Потребность_окр]), type number}}),
    К = Table.ExpandTableColumn(Table.NestedJoin(ПотрSKU, {"Артикул"}, ЦС, {"Артикул"}, "Ц", JoinKind.LeftOuter), "Ц", {"Ресурс"}),
    К2 = Table.AddColumn(К, "Коэф", each if [ПотрВсего] > 0 then List.Min({1, (if [Ресурс] = null then 0 else [Ресурс]) / [ПотрВсего]}) else 1, type number),
    СК = Table.ExpandTableColumn(Table.NestedJoin(Расч, {"Артикул"}, К2, {"Артикул"}, "К", JoinKind.LeftOuter), "К", {"Коэф"}),
    СЦС = Table.AddColumn(СК, "Можно_с_ЦС", each if [Потребность_окр] > 0 then Number.RoundDown([Потребность_окр] * [Коэф] / [Кратность]) * [Кратность] else 0, type number),
    Огр = Table.AddColumn(СЦС, "Ограничено_ЦС", each if [Потребность_окр] > 0 and [Можно_с_ЦС] < [Потребность_окр] then "Да" else "Нет", type text),
    Ключ = Table.AddColumn(Огр, "Ключ", each [Площадка] & "|" & [Канал] & "|" & [Локация] & "|" & [Артикул], type text),
    Итог = Table.SelectColumns(Ключ, {"Ключ", "Площадка", "Канал", "Локация", "Артикул", "Наименование", "Категория товара", "ABC", "Статус 1С", "Категория МП",
        "Доступно", "В пути", "Заявки", "К отгрузке", "Запас_с_поступлениями", "Спрос_мес", "Спрос_день", "Факт_день",
        "Цель_DOS", "Порог_риска", "Порог_оверстока", "Целевой_запас", "DOS_тек", "DOS_с_пост", "Статус", "Действие",
        "Потребность", "Кратность", "Потребность_окр", "Можно_с_ЦС", "Ограничено_ЦС"}),
    Типы = Table.TransformColumnTypes(Итог, {{"Доступно", type number}, {"В пути", type number}, {"Заявки", type number}, {"К отгрузке", type number},
        {"Запас_с_поступлениями", type number}, {"Спрос_мес", type number}, {"Спрос_день", type number}, {"Факт_день", type number},
        {"Цель_DOS", type number}, {"Порог_риска", type number}, {"Порог_оверстока", type number}, {"Целевой_запас", type number},
        {"DOS_тек", type number}, {"DOS_с_пост", type number}, {"Потребность", type number}, {"Кратность", type number},
        {"Потребность_окр", type number}, {"Можно_с_ЦС", type number}}),
    Сорт = Table.Sort(Типы, {{"Площадка", Order.Ascending}, {"Канал", Order.Ascending}, {"Локация", Order.Ascending}, {"Артикул", Order.Ascending}})
in
    Table.Buffer(Сорт);

shared #"4 ЦС баланс" = let
    Р = #"3 Расчёт",
    С = #"2 Сток",
    СОХвРесурсе = Text.From(П[#"Учитывать СОХ в ресурсе ЦС"]) = "Да",
    Сум = (Т as table, Ключ as text, Поле as text, Имя as text) as table => Table.Group(Т, {Ключ}, {{Имя, each List.Sum(Table.Column(_, Поле)), type number}}),
    ЦС = Сум(Table.SelectRows(С, each [Площадка] = "ЦС" and [Канал] = "ЦС" and [Показатель] = "Доступно"), "Артикул", "Количество", "ЦС_свободно"),
    Рез = Сум(Table.SelectRows(С, each [Площадка] = "ЦС" and [Показатель] = "Резерв"), "Артикул", "Количество", "ЦС_резерв"),
    Сох = Сум(Table.SelectRows(С, each [Канал] = "СОХ" and [Показатель] = "Доступно"), "Артикул", "Количество", "СОХ"),
    Пуб = Table.SelectRows(С, each [Показатель] = "Опубликовано FBS" and [Локация] = "ЦС ДМД"),
    ПубOz = Сум(Table.SelectRows(Пуб, each [Площадка] = "Ozon"), "Артикул", "Количество", "FBS_ДМД_Ozon"),
    ПубWB = Сум(Table.SelectRows(Пуб, each [Площадка] = "WB"), "Артикул", "Количество", "FBS_ДМД_WB"),
    ПубYM = Сум(Table.SelectRows(Пуб, each [Площадка] = "ЯМ"), "Артикул", "Количество", "FBS_ДМД_ЯМ"),
    Потр = Table.Pivot(Table.Group(Р, {"Артикул", "Площадка"}, {{"П", each List.Sum([Потребность_окр]), type number}}), {"Ozon", "WB", "ЯМ", "ФФ"}, "Площадка", "П", List.Sum),
    Потр2 = Table.RenameColumns(Потр, {{"Ozon", "Потребность_Ozon"}, {"WB", "Потребность_WB"}, {"ЯМ", "Потребность_ЯМ"}, {"ФФ", "Потребность_ФФ"}}),
    Сеть = Table.Group(Р, {"Артикул"}, {{"Сеть_доступно", each List.Sum([Доступно]), type number},
        {"Сеть_с_поступлениями", each List.Sum([Запас_с_поступлениями]), type number}, {"Спрос_день_всего", each List.Sum([Спрос_день]), type number}}),
    Ключи = Table.Distinct(Table.Combine({Table.SelectColumns(ЦС, {"Артикул"}), Table.SelectColumns(Потр2, {"Артикул"}), Table.SelectColumns(Пуб, {"Артикул"}), Table.SelectColumns(Сеть, {"Артикул"})})),
    Шаг = List.Accumulate({{ЦС, {"ЦС_свободно"}}, {Рез, {"ЦС_резерв"}}, {Сох, {"СОХ"}}, {ПубOz, {"FBS_ДМД_Ozon"}}, {ПубWB, {"FBS_ДМД_WB"}}, {ПубYM, {"FBS_ДМД_ЯМ"}},
            {Потр2, {"Потребность_Ozon", "Потребность_WB", "Потребность_ЯМ", "Потребность_ФФ"}}, {Сеть, {"Сеть_доступно", "Сеть_с_поступлениями", "Спрос_день_всего"}}},
        Ключи, (acc, p) => Table.ExpandTableColumn(Table.NestedJoin(acc, {"Артикул"}, p{0}, {"Артикул"}, "J", JoinKind.LeftOuter), "J", p{1})),
    Числа = {"ЦС_свободно", "ЦС_резерв", "СОХ", "FBS_ДМД_Ozon", "FBS_ДМД_WB", "FBS_ДМД_ЯМ", "Потребность_Ozon", "Потребность_WB", "Потребность_ЯМ", "Потребность_ФФ",
        "Сеть_доступно", "Сеть_с_поступлениями", "Спрос_день_всего"},
    Нули = Table.TransformColumns(Шаг, List.Transform(Числа, (c) => {c, each if _ = null then 0 else _, type number})),
    СSKU = Table.ExpandTableColumn(Table.NestedJoin(Нули, {"Артикул"}, SKU, {"Артикул"}, "S", JoinKind.LeftOuter), "S",
        {"Наименование", "Статус 1С", "ABC Ozon", "ABC WB", "ABC ЯМ", "В производстве"}),
    Расч = Table.FromRecords(List.Transform(Table.ToRecords(СSKU), (r) =>
        let
            ресурс = r[ЦС_свободно] + (if СОХвРесурсе then r[СОХ] else 0),
            потр = r[Потребность_Ozon] + r[Потребность_WB] + r[Потребность_ЯМ] + r[Потребность_ФФ],
            деф = List.Max({0, потр - ресурс}),
            ст = if потр > 0 and ресурс <= 0 then "1. Нет на ЦС" else if деф > 0 then "2. ЦС не хватает" else if потр > 0 then "3. Покрываем" else "4. Потребности нет"
        in
            r & [Наименование = if r[Наименование] = null then "Нет в справочнике" else r[Наименование],
                 #"Статус 1С" = if r[#"Статус 1С"] = null then "Нет в справочнике" else r[#"Статус 1С"],
                 #"В производстве" = if r[#"В производстве"] = null then 0 else r[#"В производстве"],
                 Ресурс_ЦС = ресурс, Потребность_всего = потр, Дефицит_ЦС = деф, Остаток_ЦС_после = ресурс - List.Min({ресурс, потр}),
                 Спрос_день_всего = Number.Round(r[Спрос_день_всего], 2), Запас_всего = r[Сеть_с_поступлениями] + ресурс, Статус_ЦС = ст])),
    Значимые = Table.SelectRows(Расч, each [ЦС_свободно] + [Потребность_всего] + [FBS_ДМД_Ozon] + [FBS_ДМД_WB] + [FBS_ДМД_ЯМ] + [Сеть_доступно] > 0),
    Итог = Table.SelectColumns(Значимые, {"Артикул", "Наименование", "Статус 1С", "ABC Ozon", "ABC WB", "ABC ЯМ", "ЦС_свободно", "ЦС_резерв", "СОХ", "В производстве",
        "Ресурс_ЦС", "FBS_ДМД_Ozon", "FBS_ДМД_WB", "FBS_ДМД_ЯМ", "Потребность_Ozon", "Потребность_WB", "Потребность_ЯМ", "Потребность_ФФ",
        "Потребность_всего", "Дефицит_ЦС", "Остаток_ЦС_после", "Сеть_доступно", "Сеть_с_поступлениями", "Спрос_день_всего", "Запас_всего", "Статус_ЦС"}),
    Типы = Table.TransformColumnTypes(Итог, List.Transform(List.Skip(Table.ColumnNames(Итог), 6), (c) => {c, if c = "Статус_ЦС" then type text else type number}))
in
    Table.Sort(Типы, {{"Статус_ЦС", Order.Ascending}, {"Дефицит_ЦС", Order.Descending}});

shared #"4 FBS" = let
    Р = #"3 Расчёт",
    С = #"2 Сток",
    Норм = fnТаблица("tblНормативы"),
    Месяц = Date.From(П[#"Месяц плана"]),
    Дней = Date.DaysInMonth(Месяц),
    Основной = [Ozon = "FBO", WB = "FBO", ЯМ = "FBY"],
    Нац = Table.Group(Р, {"Площадка", "Канал", "Артикул"}, {{"Дост", each List.Sum([Доступно]), type number}, {"СД", each List.Sum([Спрос_день]), type number}}),
    Пуб = Table.SelectRows(С, each [Показатель] = "Опубликовано FBS"),
    ПубДМД = Table.Group(Table.SelectRows(Пуб, each [Локация] = "ЦС ДМД"), {"Площадка", "Артикул"}, {{"FBS_ДМД", each List.Sum([Количество]), type number}}),
    ПубФФ = Table.Group(Table.SelectRows(Пуб, each Text.StartsWith([Локация], "ФФ")), {"Площадка", "Артикул"}, {{"FBS_ФФ", each List.Sum([Количество]), type number}}),
    ЦС = Table.Group(Table.SelectRows(С, each [Площадка] = "ЦС" and [Канал] = "ЦС" and [Показатель] = "Доступно"), {"Артикул"}, {{"ЦС_свободно", each List.Sum([Количество]), type number}}),
    // план площадки целиком (до разделения по каналам)
    Спрос0 = fnТаблица("tblСпрос"),
    КолМес = List.First(List.Select(Table.ColumnNames(Спрос0), each Text.StartsWith(Text.Trim(_), Date.ToText(Месяц, "yyyy-MM"))), null),
    План = Table.Group(Table.SelectRows(Table.FromRecords(List.Transform(Table.ToRecords(Спрос0), (r) => [
            Площадка = fnПлощадка(r[Маркетплейс]), Артикул = fnАрт(r[Артикул]), План = fnЧисло(Record.Field(r, КолМес))]),
            type table [Площадка = nullable text, Артикул = nullable text, План = number]), each [Площадка] <> null and [Артикул] <> null),
        {"Площадка", "Артикул"}, {{"План", each List.Sum([План]), type number}}),
    Ключи = Table.Distinct(Table.Combine({Table.SelectColumns(Table.SelectRows(План, each [План] > 0), {"Площадка", "Артикул"}), Table.SelectColumns(ПубДМД, {"Площадка", "Артикул"})})),
    Ш1 = Table.ExpandTableColumn(Table.NestedJoin(Ключи, {"Площадка", "Артикул"}, План, {"Площадка", "Артикул"}, "П", JoinKind.LeftOuter), "П", {"План"}),
    Ш2 = Table.ExpandTableColumn(Table.NestedJoin(Ш1, {"Площадка", "Артикул"}, ПубДМД, {"Площадка", "Артикул"}, "Д", JoinKind.LeftOuter), "Д", {"FBS_ДМД"}),
    Ш3 = Table.ExpandTableColumn(Table.NestedJoin(Ш2, {"Площадка", "Артикул"}, ПубФФ, {"Площадка", "Артикул"}, "Ф", JoinKind.LeftOuter), "Ф", {"FBS_ФФ"}),
    Ш4 = Table.ExpandTableColumn(Table.NestedJoin(Ш3, {"Артикул"}, ЦС, {"Артикул"}, "Ц", JoinKind.LeftOuter), "Ц", {"ЦС_свободно"}),
    Ш5 = Table.ExpandTableColumn(Table.NestedJoin(Ш4, {"Артикул"}, SKU, {"Артикул"}, "S", JoinKind.Inner), "S",
        {"Наименование", "Статус 1С", "ABC Ozon", "ABC WB", "ABC ЯМ", "Категория Ozon", "Категория WB", "Категория ЯМ", "Факт Ozon", "Факт WB", "Факт ЯМ", "Штрихкод"}),
    НацБуф = Table.Buffer(Нац),
    НормБуф = Table.Buffer(Норм),
    Строки = Table.FromRecords(List.Transform(Table.ToRecords(Ш5), (r) =>
        let
            пл = r[Площадка], а = r[Артикул], z = (x) => if x = null then 0 else x,
            осн = Table.SelectRows(НацБуф, each [Площадка] = пл and [Канал] = Record.Field(Основной, пл) and [Артикул] = а),
            фф = if пл = "ЯМ" then #table({"Дост", "СД"}, {}) else Table.SelectRows(НацБуф, each [Площадка] = "ФФ" and [Артикул] = а),
            дОсн = List.Sum(осн[Дост] & {0}), сОсн = List.Sum(осн[СД] & {0}),
            дФФ = List.Sum(фф[Дост] & {0}), сФФ = List.Sum(фф[СД] & {0}),
            abc = if пл = "Ozon" then r[ABC Ozon] else if пл = "WB" then r[ABC WB] else r[ABC ЯМ],
            кат = if пл = "Ozon" then r[Категория Ozon] else if пл = "WB" then r[Категория WB] else r[Категория ЯМ],
            факт = if пл = "Ozon" then r[Факт Ozon] else if пл = "WB" then r[Факт WB] else r[Факт ЯМ],
            нр = Table.SelectRows(НормБуф, each [Площадка] = пл and [Канал] = Record.Field(Основной, пл) and [ABC] = abc),
            порог = if Table.IsEmpty(нр) then 14 else fnЧисло(нр{0}[Порог риска DOS]),
            сд = z(r[План]) / Дней,
            dosОсн = if сОсн > 0 then Number.Round(дОсн / сОсн, 1) else null,
            dosФФ = if сФФ > 0 then Number.Round(дФФ / сФФ, 1) else null,
            опубл = z(r[FBS_ДМД]), цс = z(r[ЦС_свободно]),
            сигнал = if опубл > 0 then "3. Опубликован" else if цс > 0 then "1. Закончился, есть на ЦС" else "2. Закончился, нет на ЦС",
            нужна = if (dosОсн <> null and dosОсн < порог) or (dosОсн = null and сд > 0) then "Да" else "Нет"
        in [
            Ключ = пл & "|" & а, Площадка = пл, Артикул = а, Наименование = r[Наименование], ABC = abc,
            #"Статус 1С" = r[#"Статус 1С"], #"Категория МП" = кат, FBS_ДМД = опубл, FBS_ФФ = z(r[FBS_ФФ]), ЦС_свободно = цс,
            Спрос_день = Number.Round(сд, 2), Факт_день = Number.Round(z(факт), 2),
            Доступно_основной = дОсн, Спрос_основной = Number.Round(сОсн, 2), DOS_основной = dosОсн,
            Доступно_ФФ = дФФ, Спрос_ФФ = Number.Round(сФФ, 2), DOS_ФФ = dosФФ,
            Сигнал = сигнал, Нужна_подстраховка = нужна, Справочно_7дн = Number.RoundUp(сд * 7), Штрихкод = r[Штрихкод]]),
        type table [Ключ = text, Площадка = text, Артикул = text, Наименование = text, ABC = text, #"Статус 1С" = text, #"Категория МП" = nullable text,
            FBS_ДМД = number, FBS_ФФ = number, ЦС_свободно = number, Спрос_день = number, Факт_день = number,
            Доступно_основной = number, Спрос_основной = number, DOS_основной = nullable number,
            Доступно_ФФ = number, Спрос_ФФ = number, DOS_ФФ = nullable number,
            Сигнал = text, Нужна_подстраховка = text, Справочно_7дн = number, Штрихкод = nullable text]),
    ПорядокABC = Table.AddColumn(Строки, "_п", each if [ABC] = "A" then 1 else if [ABC] = "B" then 2 else if [ABC] = "C" then 3 else 4),
    Сорт = Table.RemoveColumns(Table.Sort(ПорядокABC, {{"Сигнал", Order.Ascending}, {"Нужна_подстраховка", Order.Descending}, {"_п", Order.Ascending}, {"Площадка", Order.Ascending}, {"Артикул", Order.Ascending}}), {"_п"})
in
    Сорт;

// =====================================================================
// ЭТАП 3 — решения, выгрузки, контроль
// =====================================================================

shared #"Решения FBS" = let
    Т = fnТаблица("tblРешения_FBS"),
    Строки = Table.FromRecords(List.Transform(Table.ToRecords(Т), (r) => [
        Площадка = fnПлощадка(r[Площадка]), Артикул = fnАрт(r[Артикул]), Добавить = fnЧисло(r[#"Добавить, шт"])]),
        type table [Площадка = nullable text, Артикул = nullable text, Добавить = number])
in
    Table.Group(Table.SelectRows(Строки, each [Площадка] <> null and [Артикул] <> null and [Добавить] <> 0), {"Площадка", "Артикул"}, {{"Добавить", each List.Sum([Добавить]), type number}});

shared #"Решения пополнение" = let
    Т = fnТаблица("tblРешения_Пополнение"),
    Строки = Table.FromRecords(List.Transform(Table.ToRecords(Т), (r) => [
        Площадка = fnТекст(r[Площадка]), Канал = fnТекст(r[Канал]), Локация = fnТекст(r[Локация]), Артикул = fnАрт(r[Артикул]),
        Количество = fnЧисло(r[#"Кол-во, шт"]), Комментарий = fnТекст(r[Комментарий])]),
        type table [Площадка = nullable text, Канал = nullable text, Локация = nullable text, Артикул = nullable text, Количество = number, Комментарий = nullable text])
in
    Table.SelectRows(Строки, each [Артикул] <> null and [Количество] > 0);

shared #"Решения FBS с остатком" = let
    Р = #"Решения FBS",
    Ф = Table.SelectColumns(#"4 FBS", {"Площадка", "Артикул", "FBS_ДМД", "Штрихкод"}),
    Ш = Table.ExpandTableColumn(Table.NestedJoin(Р, {"Площадка", "Артикул"}, Ф, {"Площадка", "Артикул"}, "Ф", JoinKind.LeftOuter), "Ф", {"FBS_ДМД", "Штрихкод"}),
    ШК = Table.ExpandTableColumn(Table.NestedJoin(Ш, {"Артикул"}, SKU, {"Артикул"}, "S", JoinKind.LeftOuter), "S", {"Штрихкод"}, {"ШК"}),
    Итог = Table.AddColumn(Table.AddColumn(ШК, "Новый остаток", each (if [FBS_ДМД] = null then 0 else [FBS_ДМД]) + [Добавить], type number),
        "Штрихкод итог", each if [Штрихкод] <> null then [Штрихкод] else [ШК], type text)
in
    Итог;

shared #"5 Выгрузка WB FBS" = let
    Р = Table.SelectRows(#"Решения FBS с остатком", each [Площадка] = "WB")
in
    Table.RenameColumns(Table.SelectColumns(Р, {"Штрихкод итог", "Новый остаток"}), {{"Штрихкод итог", "Баркод"}, {"Новый остаток", "Количество"}});

shared #"5 Выгрузка Ozon FBS" = let
    Р = Table.SelectRows(#"Решения FBS с остатком", each [Площадка] = "Ozon"),
    Склад = Table.AddColumn(Р, "Склад", each Text.From(П[#"Ozon: склад FBS ЦС"]), type text)
in
    Table.RenameColumns(Table.SelectColumns(Склад, {"Склад", "Артикул", "Новый остаток"}), {{"Новый остаток", "Количество"}});

shared #"5 Выгрузка ЯМ FBS" = let
    Р = Table.SelectRows(#"Решения FBS с остатком", each [Площадка] = "ЯМ")
in
    Table.RenameColumns(Table.SelectColumns(Р, {"Артикул", "Новый остаток"}), {{"Артикул", "Ваш SKU"}, {"Новый остаток", "Доступное количество"}});

shared #"5 Заявка пополнение" = let
    Р = #"Решения пополнение",
    Ш = Table.ExpandTableColumn(Table.NestedJoin(Р, {"Артикул"}, SKU, {"Артикул"}, "S", JoinKind.LeftOuter), "S", {"Наименование", "Кратность"}),
    Кор = Table.AddColumn(Ш, "Коробов", each Number.RoundUp([Количество] / (if [Кратность] = null or [Кратность] <= 0 then 1 else [Кратность])), type number),
    Итог = Table.SelectColumns(Table.RenameColumns(Кор, {{"Количество", "Кол-во, шт"}}),
        {"Площадка", "Канал", "Локация", "Артикул", "Наименование", "Кол-во, шт", "Кратность", "Коробов", "Комментарий"})
in
    Table.Sort(Итог, {{"Площадка", Order.Ascending}, {"Локация", Order.Ascending}, {"Артикул", Order.Ascending}});

shared #"5 Проверка решений" = let
    Ф = Table.Group(#"Решения FBS", {"Артикул"}, {{"Добавляем на FBS", each List.Sum([Добавить]), type number}}),
    Р = Table.Group(#"Решения пополнение", {"Артикул"}, {{"В заявках пополнения", each List.Sum([Количество]), type number}}),
    Ц = Table.SelectColumns(#"4 ЦС баланс", {"Артикул", "ЦС_свободно", "FBS_ДМД_Ozon", "FBS_ДМД_WB", "FBS_ДМД_ЯМ"}),
    Ключи = Table.Distinct(Table.Combine({Table.SelectColumns(Ф, {"Артикул"}), Table.SelectColumns(Р, {"Артикул"})})),
    Ш1 = Table.ExpandTableColumn(Table.NestedJoin(Ключи, {"Артикул"}, Ф, {"Артикул"}, "Ф", JoinKind.LeftOuter), "Ф", {"Добавляем на FBS"}),
    Ш2 = Table.ExpandTableColumn(Table.NestedJoin(Ш1, {"Артикул"}, Р, {"Артикул"}, "Р", JoinKind.LeftOuter), "Р", {"В заявках пополнения"}),
    Ш3 = Table.ExpandTableColumn(Table.NestedJoin(Ш2, {"Артикул"}, Ц, {"Артикул"}, "Ц", JoinKind.LeftOuter), "Ц", {"ЦС_свободно", "FBS_ДМД_Ozon", "FBS_ДМД_WB", "FBS_ДМД_ЯМ"}),
    Ш4 = Table.ExpandTableColumn(Table.NestedJoin(Ш3, {"Артикул"}, SKU, {"Артикул"}, "S", JoinKind.LeftOuter), "S", {"Наименование"}),
    z = (x) => if x = null then 0 else x,
    Итог = Table.FromRecords(List.Transform(Table.ToRecords(Ш4), (r) =>
        let
            уже = z(r[FBS_ДМД_Ozon]) + z(r[FBS_ДМД_WB]) + z(r[FBS_ДМД_ЯМ]),
            ост = z(r[ЦС_свободно]) - z(r[Добавляем на FBS]) - уже - z(r[В заявках пополнения])
        in [Артикул = r[Артикул], Наименование = r[Наименование], #"Добавляем на FBS" = z(r[Добавляем на FBS]), #"Уже на FBS ДМД" = уже,
            #"В заявках пополнения" = z(r[В заявках пополнения]), #"ЦС свободно" = z(r[ЦС_свободно]), #"Остаток ЦС после" = ост,
            Проверка = if ост < 0 then "Превышает ЦС" else "OK"]),
        type table [Артикул = text, Наименование = nullable text, #"Добавляем на FBS" = number, #"Уже на FBS ДМД" = number,
            #"В заявках пополнения" = number, #"ЦС свободно" = number, #"Остаток ЦС после" = number, Проверка = text])
in
    Table.Sort(Итог, {{"Проверка", Order.Descending}, {"Артикул", Order.Ascending}});

shared #"5 Контроль" = let
    О = Table.TransformColumnTypes(fnТаблица("и_Остатки"), {{"Количество", type number}, {"Загружено", type datetime}}),
    Ожидаемые = {"Ozon API: остатки FBO", "Ozon API: остатки FBS", "ЯМ API: остатки FBY", "ЯМ API: остатки FBS", "БД: wb.stock",
        "Файл: ВБ_сток_FBO (РБ)", if Text.From(П[#"Источник WB FBS"]) = "БД" then "БД: wb.stock_fbs" else "Файл: WB_stock_FBS",
        "Файл: Остатки_ФФ_Казань", "Файл: Остатки_ФФ_Питер", "Файл: Остатки_ФФ_Краснодар", "Файл: Остатки_ФФ_Екатеринбург",
        "Файл 1С: Отчет по обеспечению", "Файл 1С: Склад_Отв_хранение", "Файл 1С: Отчет по сборке"},
    Ист = Table.FromRecords(List.Transform(Ожидаемые, (и) =>
        let т = Table.SelectRows(О, each [Источник] = и) in [
            Проверка = и, Строк = Table.RowCount(т), Сумма = List.Sum(т[Количество] & {0}),
            Загружено = List.Max(т[Загружено]), Состояние = if Table.IsEmpty(т) then "Нет данных — проверьте файл/доступ" else "OK"])),
    Пост = fnТаблица("и_Поставки"),
    ПостИт = Table.FromRecords(List.Transform({"Ozon", "WB", "ЯМ"}, (п) =>
        let т = Table.SelectRows(Пост, each [Площадка] = п) in [
            Проверка = "Поставки " & п, Строк = Table.RowCount(т), Сумма = List.Sum(List.Transform(т[Осталось], fnЧисло) & {0}),
            Загружено = List.Max(т[Загружено]), Состояние = if Table.IsEmpty(т) then "Нет данных" else "OK"])),
    С = #"2 Сток",
    НетSKU = List.Distinct(Table.SelectRows(С, each [Наименование] = "Нет в справочнике")[Артикул]),
    НеСопост = List.Distinct(Table.SelectRows(С, each [Локация] = "Не сопоставлено" or [Канал] = "Клиент не сопоставлен")[Склад]),
    НеизвСт = List.Distinct(List.RemoveNulls(Table.SelectRows(Пост, each [Этап] = "Неизвестно")[Статус источника])),
    Ц = #"4 ЦС баланс",
    Доп = #table(type table [Проверка = text, Строк = number, Сумма = number, Загружено = nullable datetime, Состояние = text], {
        {"Артикулы без справочника", List.Count(НетSKU), 0, null, if List.IsEmpty(НетSKU) then "OK" else "Проверить: " & Text.Combine(List.FirstN(НетSKU, 10), ", ")},
        {"Склады/клиенты без сопоставления", List.Count(НеСопост), 0, null, if List.IsEmpty(НеСопост) then "OK" else "Добавить в «Склады»/«Клиенты»: " & Text.Combine(List.Transform(НеСопост, Text.From), ", ")},
        {"Статусы поставок без этапа", List.Count(НеизвСт), 0, null, if List.IsEmpty(НеизвСт) then "OK" else "Добавить в «Статусы поставок»: " & Text.Combine(НеизвСт, ", ")},
        {"SKU, где ЦС не хватает", Table.RowCount(Table.SelectRows(Ц, each [Статус_ЦС] = "2. ЦС не хватает" or [Статус_ЦС] = "1. Нет на ЦС")), List.Sum(Ц[Дефицит_ЦС] & {0}), null, "Информация"},
        {"Расчёт построен на срезе", Table.RowCount(С), List.Sum(С[Количество] & {0}), List.Max(С[Загружено]), "Время последней загрузки источников"}})
in
    Table.Combine({Ист, ПостИт, Доп});
