// Экраны из ТЗ (раздел «Фронтенд»). Содержимое появляется на этапе 5.
export interface Screen {
  path: string;
  title: string;
  description: string;
}

export const SCREENS: Screen[] = [
  { path: "/", title: "Пульт", description: "Карточки по площадкам и ФФ, матрица канал × статус, FBS, ЦС, тренд DOS" },
  { path: "/details", title: "Детализация", description: "Таблица расчёта с группировкой до 3 уровней" },
  { path: "/locations", title: "Локации", description: "Площадка → канал → локация, тепловая карта DOS" },
  { path: "/fbs", title: "FBS", description: "Очередь FBS с вводом количества" },
  { path: "/replenishment", title: "Пополнение", description: "Строки «Допоставить» с полем «К отгрузке, шт»" },
  { path: "/cs", title: "ЦС", description: "Баланс центрального склада по SKU" },
  { path: "/supplies", title: "Поставки", description: "Реестр поставок по этапам" },
  { path: "/decisions", title: "Решения и выгрузки", description: "История решений и файлов" },
  { path: "/control", title: "Контроль", description: "Источники снапшота и проверки качества" },
  { path: "/settings", title: "Настройки", description: "Параметры, нормативы, доли, справочники, план" },
];
