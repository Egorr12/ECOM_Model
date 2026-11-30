import { Group, MultiSelect } from "@mantine/core";

import { useTable } from "../api/queries";
import { useUrlState } from "../state/filters";

const PLATFORMS = ["Ozon", "WB", "ЯМ", "ФФ"];
const CHANNELS = ["FBO", "FBY", "ФФ"];
const ABC = ["A", "B", "C", "Без ABC"];

/** Глобальные фильтры (площадка, канал, ABC, категория товара, статус 1С) — в URL, применяются ко всем экранам. */
export function GlobalFilters() {
  const { filters, setParam, snapshot } = useUrlState();
  const cats = useTable("calc", { snapshot, group_by: "product_category", limit: 1 });
  const statuses = useTable("calc", { snapshot, group_by: "status_1c", limit: 1 });
  const opts = (rows: Record<string, unknown>[] | undefined, key: string) =>
    (rows ?? []).map((r) => String(r[key] ?? "")).filter((v) => v && v !== "null");
  const sel = (key: string, label: string, data: string[], w = 170) => (
    <MultiSelect
      key={key}
      size="xs"
      w={w}
      placeholder={label}
      aria-label={label}
      data={data}
      value={filters[key] ?? []}
      onChange={(v) => setParam(key, v)}
      clearable
      searchable
    />
  );
  return (
    <Group gap="xs" px="md" py={6} style={{ borderBottom: "1px solid var(--mantine-color-gray-3)" }}>
      {sel("platform", "Площадка", PLATFORMS, 150)}
      {sel("channel", "Канал", CHANNELS, 130)}
      {sel("abc", "ABC", ABC, 130)}
      {sel("product_category", "Категория товара", opts(cats.data?.groups, "product_category"), 200)}
      {sel("status_1c", "Статус 1С", opts(statuses.data?.groups, "status_1c"), 200)}
    </Group>
  );
}
