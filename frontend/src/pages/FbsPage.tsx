import { Alert, Badge, Button, Group, NumberInput, Stack, Text, Title, Tooltip } from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { useQuery } from "@tanstack/react-query";
import { useCallback, useMemo, useState } from "react";

import { ApiError, post } from "../api/client";
import type { CsCheck, Decision, Row } from "../api/types";
import { DataTable, type Col } from "../components/DataTable";
import { UrlMultiSelect } from "../components/UrlMultiSelect";
import { useApprove } from "../hooks/useApprove";
import { FBS_COLUMNS, FBS_FILTERS } from "../lib/columns";
import { fmtInt } from "../lib/format";
import { useAuth } from "../state/auth";
import { useUrlState } from "../state/filters";

const SIGNALS = ["1. Закончился, есть на ЦС", "2. Закончился, нет на ЦС", "3. Опубликован"];
const key = (r: Row) => `${r.platform}|${r.article}`;

/** Очередь FBS: количество вводит человек (автоправила объёма нет), живая проверка по ЦС, утверждение по площадке. */
export function FbsPage() {
  const { filters, setParam } = useUrlState();
  const { can } = useAuth();
  const [qty, setQty] = useState<Record<string, number>>({});
  const [rows, setRows] = useState<Row[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const { approve, modal } = useApprove();
  const onRows = useCallback((r: Row[]) => setRows(r), []);

  const items = useMemo(
    () =>
      Object.entries(qty)
        .filter(([, v]) => v > 0)
        .map(([k, v]) => ({ kind: "fbs" as const, article: k.split("|")[1], platform: k.split("|")[0], qty: v })),
    [qty],
  );
  const [debounced] = useDebouncedValue(items, 400);
  const check = useQuery({
    queryKey: ["fbs-check", debounced],
    queryFn: () => post<CsCheck[]>("/decisions/check", { items: debounced.map(({ kind, article, qty: q }) => ({ kind, article, qty: q })) }),
    enabled: debounced.length > 0,
  });
  const checkBy = useMemo(() => new Map((check.data ?? []).map((c) => [c.article, c])), [check.data]);
  const byPlatform = useMemo(() => {
    const m = new Map<string, { n: number; sum: number }>();
    items.forEach((i) => m.set(i.platform, { n: (m.get(i.platform)?.n ?? 0) + 1, sum: (m.get(i.platform)?.sum ?? 0) + i.qty }));
    return m;
  }, [items]);
  const over = (check.data ?? []).filter((c) => c.check !== "OK" && items.some((i) => i.article === c.article));

  function focusNext(index: number) {
    const el = document.querySelector<HTMLInputElement>(`[data-fbs-input="${index + 1}"]`);
    el?.focus();
    el?.select();
  }

  const inputCol: Col = {
    key: "_add",
    title: "Добавить, шт",
    width: 110,
    render: (r, i) =>
      can("planner") ? (
        <NumberInput
          size="xs"
          min={0}
          allowDecimal={false}
          hideControls
          thousandSeparator=" "
          value={qty[key(r)] ?? ""}
          data-fbs-input={i}
          aria-label={`Добавить ${r.platform} ${r.article}`}
          onClick={(e) => e.stopPropagation()}
          onChange={(v) => setQty((q) => ({ ...q, [key(r)]: typeof v === "number" ? v : 0 }))}
          onKeyDown={(e) => e.key === "Enter" && focusNext(i)}
        />
      ) : (
        "—"
      ),
  };
  const checkCol: Col = {
    key: "_cs_left",
    title: "ЦС после",
    kind: "int",
    width: 85,
    render: (r) => {
      const c = checkBy.get(String(r.article));
      if (!c || !qty[key(r)]) return "";
      return (
        <Text span size="sm" c={c.cs_left < 0 ? "red" : "teal"} fw={600}>
          {fmtInt(c.cs_left)}
        </Text>
      );
    },
  };

  async function approvePlatform(platform: string) {
    const mine = items.filter((i) => i.platform === platform);
    setBusy(platform);
    try {
      const r = await post<{ created: Decision[]; warnings: string[] }>("/decisions/batch", { items: mine });
      if (r.warnings.length) notifications.show({ color: "yellow", title: "Предупреждения", message: r.warnings.slice(0, 5).join("; ") });
      if (await approve(r.created.map((d) => d.id))) {
        setQty((q) => Object.fromEntries(Object.entries(q).filter(([k]) => !k.startsWith(`${platform}|`))));
      }
    } catch (e) {
      notifications.show({ color: "red", title: "Не сохранено", message: e instanceof ApiError ? e.message : String(e) });
    } finally {
      setBusy(null);
    }
  }

  const signal = filters.signal ?? [SIGNALS[0]];
  return (
    <Stack gap="xs">
      {modal}
      <Group justify="space-between">
        <Title order={4}>Очередь FBS</Title>
        {can("planner") && (
          <Group gap="xs">
            {[...byPlatform.entries()].map(([p, s]) => (
              <Button key={p} size="xs" color="teal" loading={busy === p} onClick={() => approvePlatform(p)}>
                Утвердить {p}: {s.n} SKU, {fmtInt(s.sum)} шт
              </Button>
            ))}
            {items.length > 0 && (
              <Button size="xs" variant="subtle" color="gray" onClick={() => setQty({})}>
                Очистить ввод
              </Button>
            )}
          </Group>
        )}
      </Group>
      {over.length > 0 && (
        <Alert color="red" py={6}>
          Превышение свободного ЦС по {over.length} SKU (с учётом уже сохранённых решений): {over.slice(0, 6).map((o) => o.article).join(", ")}
          {over.length > 6 ? "…" : ""}
        </Alert>
      )}
      <Text size="xs" c="dimmed">
        Количество — добавка к текущей публикации; в файл для кабинета уйдёт «опубликовано + добавка». Enter — следующая строка.{" "}
        Снятые с производства и «На вывод» не исключаются: их можно выставить на распродажу.
      </Text>
      <DataTable
        id="fbs"
        endpoint="fbs"
        columns={[...FBS_COLUMNS, inputCol, checkCol]}
        allowedFilters={FBS_FILTERS}
        groupOptions={[{ value: "platform", label: "Площадка" }, { value: "signal", label: "Сигнал" }, { value: "abc", label: "ABC" }, { value: "needs_cover", label: "Подстраховка" }]}
        fixedParams={filters.signal ? undefined : { signal: SIGNALS[0] }}
        rowKey={key}
        onRows={onRows}
        onRowClick={(r) => setParam("sku", String(r.article))}
        rowStyle={(r) => (r.needs_cover ? { background: "var(--mantine-color-orange-0)" } : undefined)}
        toolbarExtra={
          <>
            <UrlMultiSelect name="signal" label={`Сигнал: ${signal.join(", ")}`} data={SIGNALS} w={260} />
            <Tooltip label="Строки, где DOS основного канала ниже порога риска или основного запаса нет при спросе">
              <Badge variant="light" color="orange">
                подстраховка: {rows.filter((r) => r.needs_cover).length}
              </Badge>
            </Tooltip>
          </>
        }
        countLabel="строк"
      />
    </Stack>
  );
}
