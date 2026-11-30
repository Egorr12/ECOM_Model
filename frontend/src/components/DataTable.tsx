import {
  ActionIcon,
  Box,
  Button,
  Checkbox,
  Group,
  Loader,
  Menu,
  MultiSelect,
  Popover,
  Stack,
  Text,
  TextInput,
  Tooltip,
} from "@mantine/core";
import { useDebouncedValue, useLocalStorage } from "@mantine/hooks";
import { useVirtualizer } from "@tanstack/react-virtual";
import { useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";

import { download, type Params } from "../api/client";
import { useDosThresholds, useTable } from "../api/queries";
import type { Row } from "../api/types";
import {
  CS_STATUS_COLOR,
  SIGNAL_COLOR,
  STATUS_COLOR,
  dosColor,
  fmtBool,
  fmtDate,
  fmtDos,
  fmtInt,
  fmtNum,
  type DosThresholds,
} from "../lib/format";
import { pickFilters, useUrlState } from "../state/filters";
import { StatusText } from "./StatusText";

export type Kind = "text" | "int" | "num" | "dos" | "bool" | "status" | "signal" | "cs_status" | "date";

export interface Col {
  key: string;
  title: string;
  kind?: Kind;
  width?: number;
  /** есть итог с сервера (показывается в строках групп и «Итого») */
  agg?: boolean;
  hidden?: boolean;
  render?: (row: Row, index: number) => ReactNode;
}

export type TableEndpoint = "calc" | "stock" | "fbs" | "cs" | "supplies";

export interface DataTableProps {
  id: string;
  endpoint: TableEndpoint;
  columns: Col[];
  allowedFilters: readonly string[];
  groupOptions?: { value: string; label: string }[];
  defaultGroupBy?: string[];
  fixedParams?: Params;
  defaultSort?: string;
  rowKey: (row: Row) => string;
  onRowClick?: (row: Row) => void;
  onRows?: (rows: Row[]) => void;
  rowStyle?: (row: Row) => CSSProperties | undefined;
  toolbarExtra?: ReactNode;
  height?: number | string;
  countLabel?: string;
}

const ROW_H = 30;
const BADGE: Partial<Record<Kind, Record<string, string>>> = { status: STATUS_COLOR, signal: SIGNAL_COLOR, cs_status: CS_STATUS_COLOR };

export function cellValue(col: Col, row: Row, t: DosThresholds, index = 0): ReactNode {
  if (col.render) return col.render(row, index);
  const v = row[col.key];
  switch (col.kind) {
    case "int":
      return fmtInt(v);
    case "num":
      return fmtNum(v);
    case "dos": {
      const c = dosColor(v, t);
      return (
        <Text span size="sm" c={c} fw={c ? 600 : undefined}>
          {fmtDos(v)}
        </Text>
      );
    }
    case "bool":
      return fmtBool(v);
    case "date":
      return fmtDate(v);
    case "status":
    case "signal":
    case "cs_status":
      return v == null ? "—" : <StatusText value={String(v)} color={BADGE[col.kind]?.[String(v)]} />;
    default:
      return v == null || v === "" ? "—" : String(v);
  }
}

const isNumeric = (k?: Kind) => k === "int" || k === "num" || k === "dos";

export function DataTable(props: DataTableProps) {
  const { id, endpoint, columns, allowedFilters, groupOptions = [], fixedParams, rowKey, onRowClick, onRows, rowStyle } = props;
  const t = useDosThresholds();
  const { snapshot, filters, setMany } = useUrlState();
  const [groupBy, setGroupBy] = useLocalStorage<string[]>({ key: `ecom.${id}.group`, defaultValue: props.defaultGroupBy ?? [] });
  const [hidden, setHidden] = useLocalStorage<string[]>({
    key: `ecom.${id}.hidden`,
    defaultValue: columns.filter((c) => c.hidden).map((c) => c.key),
  });
  const [views, setViews] = useLocalStorage<{ name: string; groupBy: string[]; hidden: string[]; search: string }[]>({
    key: `ecom.${id}.views`,
    defaultValue: [],
  });
  const [sort, setSort] = useState<string | undefined>(props.defaultSort);
  const [search, setSearch] = useState("");
  const [q] = useDebouncedValue(search, 300);
  const [viewName, setViewName] = useState("");

  const urlFilters = useMemo(() => pickFilters(filters, allowedFilters), [filters, allowedFilters]);
  const grouped = groupBy.length > 0;
  const params: Params = {
    ...urlFilters,
    ...fixedParams,
    snapshot,
    q: q || undefined,
    sort: grouped ? undefined : sort,
    group_by: grouped ? groupBy.join(",") : undefined,
    limit: grouped ? 1 : 20000,
  };
  const { data, isFetching, error } = useTable(endpoint, params);
  const visible = columns.filter((c) => !hidden.includes(c.key));
  const rows = useMemo(() => (grouped ? [] : (data?.rows ?? [])), [grouped, data]);

  useEffect(() => {
    onRows?.(rows);
  }, [rows, onRows]);

  const parentRef = useRef<HTMLDivElement>(null);
  const groupCols: Col[] = groupBy.map((g) => ({ key: g, title: groupOptions.find((o) => o.value === g)?.label ?? g, width: 200 }));
  const shownCols = grouped
    ? [...groupCols, { key: "rows", title: "Позиций", kind: "int" as Kind, width: 90 }, ...visible.filter((c) => c.agg)]
    : visible;
  const body = grouped ? (data?.groups ?? []) : rows;
  const virt = useVirtualizer({ count: body.length, getScrollElement: () => parentRef.current, estimateSize: () => ROW_H, overscan: 20 });
  const width = shownCols.reduce((s, c) => s + (c.width ?? 120), 0);

  function drill(g: Row) {
    const next: Record<string, string[]> = {};
    groupBy.forEach((k) => (next[k] = [String(g[k] ?? "")]));
    if (groupBy.length > 1) setGroupBy(groupBy.slice(1));
    else setGroupBy([]);
    setMany(Object.fromEntries(Object.entries(next).filter(([k]) => allowedFilters.includes(k))));
  }

  function toggleSort(key: string) {
    if (grouped) return;
    setSort(sort === key ? `-${key}` : sort === `-${key}` ? undefined : key);
  }

  const totals = data?.totals ?? {};
  const cell = (c: Col): CSSProperties => ({
    width: c.width ?? 120,
    minWidth: c.width ?? 120,
    padding: "4px 8px",
    textAlign: isNumeric(c.kind) ? "right" : "left",
    overflow: "hidden",
    textOverflow: "ellipsis",
    whiteSpace: "nowrap",
  });

  return (
    <Stack gap="xs">
      <Group justify="space-between" wrap="wrap" gap="xs">
        <Group gap="xs" wrap="wrap">
          {groupOptions.length > 0 && (
            <MultiSelect
              size="xs"
              w={360}
              placeholder="Группировка (до 3 уровней)"
              data={groupOptions}
              value={groupBy}
              onChange={(v) => setGroupBy(v.slice(0, 3))}
              maxValues={3}
              clearable
              aria-label="Группировка"
            />
          )}
          <TextInput size="xs" w={220} placeholder="Поиск: артикул, название" value={search} onChange={(e) => setSearch(e.currentTarget.value)} />
          {props.toolbarExtra}
        </Group>
        <Group gap="xs" wrap="wrap">
          {isFetching && <Loader size="xs" />}
          <Text size="xs" c="dimmed">
            {fmtInt(data?.total_rows)} {props.countLabel ?? "позиций"}
            {typeof totals.skus === "number" ? ` · ${fmtInt(totals.skus)} уникальных SKU` : ""}
          </Text>
          <Menu shadow="md" closeOnItemClick={false}>
            <Menu.Target>
              <Button size="xs" variant="default">
                Колонки
              </Button>
            </Menu.Target>
            <Menu.Dropdown mah={420} style={{ overflowY: "auto" }}>
              {columns.map((c) => (
                <Menu.Item key={c.key}>
                  <Checkbox
                    size="xs"
                    label={c.title}
                    checked={!hidden.includes(c.key)}
                    onChange={(e) => setHidden(e.currentTarget.checked ? hidden.filter((h) => h !== c.key) : [...hidden, c.key])}
                  />
                </Menu.Item>
              ))}
            </Menu.Dropdown>
          </Menu>
          <Menu shadow="md">
            <Menu.Target>
              <Button size="xs" variant="default">
                Виды
              </Button>
            </Menu.Target>
            <Menu.Dropdown>
              {views.length === 0 && <Menu.Label>Сохранённых видов нет</Menu.Label>}
              {views.map((v) => (
                <Menu.Item
                  key={v.name}
                  onClick={() => {
                    setGroupBy(v.groupBy);
                    setHidden(v.hidden);
                    setSearch(v.search);
                  }}
                  rightSection={
                    <ActionIcon size="xs" variant="subtle" color="red" onClick={(e) => (e.stopPropagation(), setViews(views.filter((x) => x.name !== v.name)))}>
                      ×
                    </ActionIcon>
                  }
                >
                  {v.name}
                </Menu.Item>
              ))}
            </Menu.Dropdown>
          </Menu>
          <Popover position="bottom-end" withArrow>
            <Popover.Target>
              <Button size="xs" variant="default">
                Сохранить вид
              </Button>
            </Popover.Target>
            <Popover.Dropdown>
              <Group gap="xs">
                <TextInput size="xs" placeholder="Название вида" value={viewName} onChange={(e) => setViewName(e.currentTarget.value)} />
                <Button
                  size="xs"
                  disabled={!viewName.trim()}
                  onClick={() => {
                    setViews([...views.filter((v) => v.name !== viewName.trim()), { name: viewName.trim(), groupBy, hidden, search }]);
                    setViewName("");
                  }}
                >
                  OK
                </Button>
              </Group>
            </Popover.Dropdown>
          </Popover>
          <Tooltip label="Текущая таблица с теми же фильтрами">
            <Button
              size="xs"
              variant="light"
              onClick={() => download("/export/table", { view: endpoint, ...urlFilters, ...fixedParams, snapshot, sort, q: q || undefined })}
            >
              В Excel
            </Button>
          </Tooltip>
        </Group>
      </Group>
      {error && (
        <Text c="red" size="sm">
          {error.message}
        </Text>
      )}
      <Box
        ref={parentRef}
        style={{ height: props.height ?? "calc(100vh - 230px)", overflow: "auto", border: "1px solid var(--mantine-color-gray-3)", borderRadius: 4 }}
        role="table"
        aria-label={id}
      >
        <div style={{ width, minWidth: "100%" }}>
          <div style={{ display: "flex", position: "sticky", top: 0, zIndex: 2, background: "var(--mantine-color-gray-1)", fontWeight: 600, fontSize: 12 }} role="row">
            {shownCols.map((c) => (
              <div key={c.key} style={{ ...cell(c), cursor: grouped ? undefined : "pointer", whiteSpace: "normal", lineHeight: 1.2 }} onClick={() => toggleSort(c.key)} role="columnheader">
                {c.title}
                {sort === c.key ? " ▲" : sort === `-${c.key}` ? " ▼" : ""}
              </div>
            ))}
          </div>
          <div style={{ display: "flex", position: "sticky", top: 32, zIndex: 2, background: "var(--mantine-color-blue-0)", fontSize: 13, fontWeight: 600 }} role="row">
            {shownCols.map((c, i) => (
              <div key={c.key} style={cell(c)}>
                {i === 0 ? "Итого" : c.key === "rows" ? fmtInt(totals.rows) : c.agg && c.key in totals ? cellValue({ ...c, render: undefined }, totals, t) : ""}
              </div>
            ))}
          </div>
          <div style={{ height: virt.getTotalSize(), position: "relative" }}>
            {virt.getVirtualItems().map((vi) => {
              const r = body[vi.index];
              return (
                <div
                  key={grouped ? `g${vi.index}` : rowKey(r)}
                  role="row"
                  style={{
                    position: "absolute",
                    top: 0,
                    transform: `translateY(${vi.start}px)`,
                    height: ROW_H,
                    display: "flex",
                    width: "100%",
                    fontSize: 13,
                    alignItems: "center",
                    borderBottom: "1px solid var(--mantine-color-gray-2)",
                    cursor: grouped || onRowClick ? "pointer" : undefined,
                    ...(grouped ? {} : rowStyle?.(r)),
                  }}
                  onClick={() => (grouped ? drill(r) : onRowClick?.(r))}
                >
                  {shownCols.map((c) => (
                    <div key={c.key} style={cell(c)}>
                      {grouped ? cellValue({ ...c, render: undefined }, r, t) : cellValue(c, r, t, vi.index)}
                    </div>
                  ))}
                </div>
              );
            })}
          </div>
          {!isFetching && body.length === 0 && (
            <Text c="dimmed" size="sm" p="md">
              Нет строк по выбранным фильтрам
            </Text>
          )}
        </div>
      </Box>
    </Stack>
  );
}
