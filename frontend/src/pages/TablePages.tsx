import { Group, SegmentedControl, Stack, Text, Title } from "@mantine/core";
import { useMemo } from "react";

import { useDosThresholds, useSettings, useTable } from "../api/queries";
import type { Row } from "../api/types";
import { DataTable } from "../components/DataTable";
import { UrlMultiSelect } from "../components/UrlMultiSelect";
import {
  CALC_COLUMNS,
  CALC_FILTERS,
  CALC_GROUPS,
  CS_COLUMNS,
  CS_FILTERS,
  STOCK_COLUMNS,
  STOCK_FILTERS,
  SUPPLY_COLUMNS,
  SUPPLY_FILTERS,
} from "../lib/columns";
import { dosColor, fmtDos } from "../lib/format";
import { useUrlState } from "../state/filters";

const STATUSES = ["1. Нет в наличии", "2. Риск", "3. Ниже цели", "4. Норма", "5. Оверсток", "0. Мало спроса", "0. Нет спроса"];
const ACTIONS = ["Допоставить", "Ждать поставку", "Излишек", "Не пополнять (вывод)", "—"];

function useOpenSku() {
  const { setParam } = useUrlState();
  return (r: Row) => setParam("sku", String(r.article));
}

export function DetailsPage() {
  const open = useOpenSku();
  return (
    <Stack gap="xs">
      <Title order={4}>Детализация расчёта</Title>
      <DataTable
        id="details"
        endpoint="calc"
        columns={CALC_COLUMNS}
        allowedFilters={CALC_FILTERS}
        groupOptions={CALC_GROUPS}
        defaultGroupBy={["article"]}
        rowKey={(r) => String(r.key)}
        onRowClick={open}
        toolbarExtra={
          <>
            <UrlMultiSelect name="status" label="Статус" data={STATUSES} w={200} />
            <UrlMultiSelect name="action" label="Действие" data={ACTIONS} w={200} />
          </>
        }
      />
    </Stack>
  );
}

export function StockPage() {
  const open = useOpenSku();
  return (
    <Stack gap="xs">
      <Title order={4}>Сток по складам источника</Title>
      <DataTable
        id="stock"
        endpoint="stock"
        columns={STOCK_COLUMNS}
        allowedFilters={STOCK_FILTERS}
        groupOptions={[
          { value: "platform", label: "Площадка" },
          { value: "channel", label: "Канал" },
          { value: "indicator", label: "Показатель" },
          { value: "location", label: "Локация" },
          { value: "warehouse", label: "Склад" },
          { value: "source", label: "Источник" },
          { value: "article", label: "Артикул" },
        ]}
        defaultGroupBy={["platform", "channel", "indicator"]}
        rowKey={(r) => `${r.platform}|${r.channel}|${r.location}|${r.warehouse}|${r.article}|${r.indicator}|${r.source}`}
        onRowClick={open}
        countLabel="строк"
      />
    </Stack>
  );
}

const LOCATED = [
  { value: "Ozon|FBO", label: "Ozon · FBO (кластеры)" },
  { value: "ФФ|ФФ", label: "ФФ (4 склада)" },
];

/** Тепловая карта DOS «артикул × локация»: значения — DOS строк расчёта с сервера, клиент только раскладывает их. */
function Heatmap({ platform, channel }: { platform: string; channel: string }) {
  const { snapshot, setParam } = useUrlState();
  const t = useDosThresholds();
  const top = useTable("calc", { snapshot, platform, channel, group_by: "article", limit: 1 });
  const rows = useTable("calc", { snapshot, platform, channel, limit: 20000 });
  const { articles, locations, grid } = useMemo(() => {
    const groups = [...(top.data?.groups ?? [])].sort((a, b) => Number(b.demand_day ?? 0) - Number(a.demand_day ?? 0)).slice(0, 60);
    const arts = groups.map((g) => String(g.article));
    const locs = [...new Set((rows.data?.rows ?? []).map((r) => String(r.location)))].sort();
    const g = new Map<string, unknown>();
    (rows.data?.rows ?? []).forEach((r) => g.set(`${r.article}|${r.location}`, r.dos_now));
    return { articles: arts, locations: locs, grid: g };
  }, [top.data, rows.data]);
  const bg: Record<string, string> = { red: "#fde2e1", yellow: "#fff3c4", blue: "#dbe9fb" };
  return (
    <div style={{ overflow: "auto", maxHeight: "calc(100vh - 260px)", border: "1px solid var(--mantine-color-gray-3)" }}>
      <table style={{ borderCollapse: "collapse", fontSize: 11 }}>
        <thead>
          <tr>
            <th style={{ position: "sticky", left: 0, top: 0, background: "#f1f3f5", zIndex: 2, padding: 4 }}>Артикул (топ-60 по спросу)</th>
            {locations.map((l) => (
              <th key={l} style={{ position: "sticky", top: 0, background: "#f1f3f5", padding: 4, writingMode: "vertical-rl", whiteSpace: "nowrap" }}>
                {l}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {articles.map((a) => (
            <tr key={a}>
              <td style={{ position: "sticky", left: 0, background: "white", padding: "2px 6px", cursor: "pointer", fontWeight: 600 }} onClick={() => setParam("sku", a)}>
                {a}
              </td>
              {locations.map((l) => {
                const v = grid.get(`${a}|${l}`);
                const c = dosColor(v, t);
                return (
                  <td key={l} title={`${a} · ${l}: DOS ${fmtDos(v)}`} style={{ padding: "2px 6px", textAlign: "right", background: c ? bg[c] : undefined, borderBottom: "1px solid #eee" }}>
                    {fmtDos(v)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function LocationsPage() {
  const { filters, setMany } = useUrlState();
  const open = useOpenSku();
  const cur = filters.platform?.length === 1 && filters.channel?.length === 1 ? `${filters.platform[0]}|${filters.channel[0]}` : "Ozon|FBO";
  const [platform, channel] = cur.split("|");
  const mode = filters.view?.[0] ?? "table";
  return (
    <Stack gap="xs">
      <Group justify="space-between">
        <Title order={4}>Локации</Title>
        <Group gap="xs">
          <SegmentedControl size="xs" data={LOCATED} value={cur} onChange={(v) => setMany({ platform: v.split("|")[0], channel: v.split("|")[1] })} />
          <SegmentedControl size="xs" data={[{ value: "table", label: "Таблица" }, { value: "heat", label: "Тепловая карта DOS" }]} value={mode} onChange={(v) => setMany({ view: v })} />
        </Group>
      </Group>
      {mode === "heat" ? (
        <>
          <Text size="xs" c="dimmed">
            DOS текущий по строкам расчёта; цвета — по порогам из настроек. Клик по артикулу — карточка.
          </Text>
          <Heatmap platform={platform} channel={channel} />
        </>
      ) : (
        <DataTable
          id="locations"
          endpoint="calc"
          columns={CALC_COLUMNS}
          allowedFilters={CALC_FILTERS}
          groupOptions={CALC_GROUPS}
          defaultGroupBy={["location"]}
          rowKey={(r) => String(r.key)}
          onRowClick={open}
        />
      )}
    </Stack>
  );
}

export function CsPage() {
  const open = useOpenSku();
  const { filters } = useUrlState();
  return (
    <Stack gap="xs">
      <Title order={4}>Центральный склад: баланс по SKU</Title>
      <DataTable
        id="cs"
        endpoint="cs"
        columns={CS_COLUMNS}
        allowedFilters={CS_FILTERS}
        groupOptions={[{ value: "cs_status", label: "Статус ЦС" }, { value: "status_1c", label: "Статус 1С" }]}
        fixedParams={filters.cs_status ? undefined : { cs_status: "2. ЦС не хватает" }}
        defaultSort="-cs_deficit"
        rowKey={(r) => String(r.article)}
        onRowClick={open}
        toolbarExtra={<UrlMultiSelect name="cs_status" label="Статус ЦС (по умолчанию «ЦС не хватает»)" data={["1. Нет на ЦС", "2. ЦС не хватает", "3. Покрываем", "4. Потребности нет"]} w={300} />}
        countLabel="SKU"
      />
    </Stack>
  );
}

export function SuppliesPage() {
  const open = useOpenSku();
  const settings = useSettings();
  const stuckDays = Number(settings.data?.find((s) => s.key === "stuck_request_days")?.value ?? 14);
  return (
    <Stack gap="xs">
      <Title order={4}>Поставки в работе</Title>
      <Text size="xs" c="dimmed">
        Зависшие заявки (этап «Заявка», старше {stuckDays} дней) подсвечены. Группировка по номеру поставки — клик раскрывает её до SKU.
      </Text>
      <DataTable
        id="supplies"
        endpoint="supplies"
        columns={SUPPLY_COLUMNS}
        allowedFilters={SUPPLY_FILTERS}
        groupOptions={[
          { value: "platform", label: "Площадка" },
          { value: "stage", label: "Этап" },
          { value: "status_src", label: "Статус источника" },
          { value: "supply_no", label: "Номер поставки" },
          { value: "location", label: "Локация" },
          { value: "warehouse", label: "Склад" },
        ]}
        defaultGroupBy={["platform", "stage"]}
        rowKey={(r) => `${r.platform}|${r.supply_no}|${r.article}|${r.planned_date}|${r.status_src}|${r.warehouse}|${r.location}`}
        onRowClick={open}
        rowStyle={(r) => (r.stage === "Заявка" && Number(r.age_days) > stuckDays ? { background: "var(--mantine-color-yellow-0)" } : undefined)}
        toolbarExtra={<UrlMultiSelect name="stage" label="Этап" data={["Заявка", "В пути", "Приёмка", "Неизвестно"]} w={180} />}
        countLabel="строк"
      />
    </Stack>
  );
}
