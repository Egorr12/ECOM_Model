import { Group, SegmentedControl, Table, Text } from "@mantine/core";
import { useState } from "react";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import type { Row } from "../api/types";
import { PAIR_ORDER, SERIES, fmtDate, fmtDos } from "../lib/format";

/**
 * Тренд DOS по каналам. Цвета — категориальная палитра в фиксированном порядке (Ozon, WB, ЯМ, ФФ),
 * одна ось, тонкие линии, подсказка по наведению, легенда и табличный вид (у части цветов контраст < 3:1).
 */
export function DosTrend({ rows, metric = "dos_now", height = 220 }: { rows: Row[]; metric?: "dos_now" | "dos_inbound"; height?: number }) {
  const [view, setView] = useState("chart");
  const byDate = new Map<string, Record<string, number | string | null>>();
  for (const r of rows) {
    const date = String(r.date);
    const pair = `${String(r.platform)} · ${String(r.channel)}`;
    const point = byDate.get(date) ?? { date };
    point[pair] = typeof r[metric] === "number" ? (r[metric] as number) : null;
    byDate.set(date, point);
  }
  const data = [...byDate.values()].sort((a, b) => String(a.date).localeCompare(String(b.date)));
  const pairs = PAIR_ORDER.filter((p) => data.some((d) => d[p] != null));
  if (data.length === 0)
    return (
      <Text size="sm" c="dimmed">
        Истории пока нет: тренд строится по одному снапшоту в день.
      </Text>
    );
  return (
    <div>
      <Group justify="flex-end" mb={4}>
        <SegmentedControl size="xs" value={view} onChange={setView} data={[{ value: "chart", label: "График" }, { value: "table", label: "Таблица" }]} />
      </Group>
      {view === "chart" ? (
        <ResponsiveContainer width="100%" height={height}>
          <LineChart data={data} margin={{ top: 8, right: 16, bottom: 0, left: -8 }}>
            <CartesianGrid stroke="#eee" vertical={false} />
            <XAxis dataKey="date" tickFormatter={(d: string) => fmtDate(d).slice(0, 5)} tick={{ fontSize: 11, fill: "#666" }} stroke="#ccc" />
            <YAxis tick={{ fontSize: 11, fill: "#666" }} stroke="#ccc" width={44} />
            <Tooltip formatter={(v: number) => fmtDos(v)} labelFormatter={(d: string) => fmtDate(d)} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            {pairs.map((p) => (
              <Line key={p} dataKey={p} name={p} stroke={SERIES[PAIR_ORDER.indexOf(p)]} strokeWidth={2} dot={data.length < 15 ? { r: 3 } : false} connectNulls />
            ))}
          </LineChart>
        </ResponsiveContainer>
      ) : (
        <Table striped fz="xs" withTableBorder>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Дата</Table.Th>
              {pairs.map((p) => (
                <Table.Th key={p} ta="right">
                  {p}
                </Table.Th>
              ))}
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {data.map((d) => (
              <Table.Tr key={String(d.date)}>
                <Table.Td>{fmtDate(d.date)}</Table.Td>
                {pairs.map((p) => (
                  <Table.Td key={p} ta="right">
                    {fmtDos(d[p])}
                  </Table.Td>
                ))}
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
    </div>
  );
}
