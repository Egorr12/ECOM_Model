// Единые форматы и цвета (ТЗ, «Фронтенд»): штуки — с разделителем тысяч, DOS — один знак, пустой DOS — «—».

const intFmt = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 0 });
const num2Fmt = new Intl.NumberFormat("ru-RU", { minimumFractionDigits: 0, maximumFractionDigits: 2 });
const dosFmt = new Intl.NumberFormat("ru-RU", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

export const fmtInt = (v: unknown): string => (isNum(v) ? intFmt.format(v) : "—");
export const fmtNum = (v: unknown): string => (isNum(v) ? num2Fmt.format(v) : "—");
export const fmtDos = (v: unknown): string => (isNum(v) ? dosFmt.format(v) : "—");
export const fmtBool = (v: unknown): string => (v === true ? "Да" : v === false ? "Нет" : "—");

export function fmtDateTime(v: unknown): string {
  if (typeof v !== "string") return "—";
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return v;
  return d.toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function fmtDate(v: unknown): string {
  if (typeof v !== "string") return "—";
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? v : d.toLocaleDateString("ru-RU");
}

export interface DosThresholds {
  red: number;
  yellow: number;
  blue: number;
}

export const DEFAULT_DOS: DosThresholds = { red: 7, yellow: 20, blue: 90 };

/** Цвет DOS: < красного — красный, < жёлтого — жёлтый, > синего — синий (пороги из настроек). */
export function dosColor(v: unknown, t: DosThresholds): string | undefined {
  if (!isNum(v)) return undefined;
  if (v < t.red) return "red";
  if (v < t.yellow) return "yellow";
  if (v > t.blue) return "blue";
  return undefined;
}

export const STATUS_COLOR: Record<string, string> = {
  "1. Нет в наличии": "red.9",
  "2. Риск": "red",
  "3. Ниже цели": "yellow",
  "4. Норма": "gray",
  "5. Оверсток": "blue",
  "0. Нет спроса": "gray.5",
  "0. Мало спроса": "gray.5",
};

export const SIGNAL_COLOR: Record<string, string> = {
  "1. Закончился, есть на ЦС": "orange",
  "2. Закончился, нет на ЦС": "red",
  "3. Опубликован": "teal",
};

export const CS_STATUS_COLOR: Record<string, string> = {
  "1. Нет на ЦС": "red.9",
  "2. ЦС не хватает": "red",
  "3. Покрываем": "teal",
  "4. Потребности нет": "gray",
};

export const LIGHT_COLOR = { green: "teal", yellow: "yellow", red: "red" } as const;

/** Цвета серий графиков: категориальная палитра в фиксированном порядке (провалидирована, см. отчёт этапа 5). */
export const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"];
export const PAIR_ORDER = ["Ozon · FBO", "WB · FBO", "ЯМ · FBY", "ФФ · ФФ"];
