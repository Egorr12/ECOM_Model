// Экраны из ТЗ (раздел «Фронтенд») + «Сток» (переход с пульта «Сеть: сток площадка × показатель»).
export interface Screen {
  path: string;
  title: string;
  filters: boolean; // показывать глобальные фильтры
}

export const SCREENS: Screen[] = [
  { path: "/", title: "Пульт", filters: false },
  { path: "/details", title: "Детализация", filters: true },
  { path: "/locations", title: "Локации", filters: true },
  { path: "/fbs", title: "FBS", filters: true },
  { path: "/replenishment", title: "Пополнение", filters: true },
  { path: "/cs", title: "ЦС", filters: true },
  { path: "/supplies", title: "Поставки", filters: true },
  { path: "/stock", title: "Сток", filters: true },
  { path: "/decisions", title: "Решения и выгрузки", filters: false },
  { path: "/control", title: "Контроль", filters: false },
  { path: "/settings", title: "Настройки", filters: false },
];
