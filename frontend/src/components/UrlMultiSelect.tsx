import { MultiSelect } from "@mantine/core";

import { useUrlState } from "../state/filters";

/** Фильтр экрана, хранящийся в URL (статус, действие, сигнал, этап…). */
export function UrlMultiSelect({ name, label, data, w = 220 }: { name: string; label: string; data: string[]; w?: number }) {
  const { filters, setParam } = useUrlState();
  return (
    <MultiSelect size="xs" w={w} placeholder={label} aria-label={label} data={data} value={filters[name] ?? []} onChange={(v) => setParam(name, v)} clearable />
  );
}
