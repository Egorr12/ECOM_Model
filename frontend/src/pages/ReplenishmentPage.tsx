import { Alert, Button, Group, NumberInput, Stack, Text, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useCallback, useMemo, useState } from "react";

import { ApiError, post } from "../api/client";
import type { Decision, Row } from "../api/types";
import { DataTable, type Col } from "../components/DataTable";
import { useApprove } from "../hooks/useApprove";
import { CALC_COLUMNS, CALC_FILTERS, CALC_GROUPS } from "../lib/columns";
import { fmtInt, fmtNum } from "../lib/format";
import { useAuth } from "../state/auth";
import { useUrlState } from "../state/filters";

const COLS = CALC_COLUMNS.filter((c) =>
  ["platform", "channel", "location", "article", "name", "abc", "available", "stock_with_inbound", "demand_day", "dos_now", "dos_inbound", "need_rounded", "boxes_need", "can_from_cs", "boxes_can", "cs_limited", "pack_qty"].includes(c.key),
).map((c) => (["pack_qty", "boxes_need", "boxes_can"].includes(c.key) ? { ...c, hidden: false } : c));

/** Пополнение: строки «Допоставить»; «К отгрузке» предзаполнено «можно с ЦС», человек меняет; проверка кратности. */
export function ReplenishmentPage() {
  const { setParam } = useUrlState();
  const { can } = useAuth();
  const [edits, setEdits] = useState<Record<string, number>>({});
  const [rows, setRows] = useState<Row[]>([]);
  const [busy, setBusy] = useState(false);
  const { approve, modal } = useApprove();
  const onRows = useCallback((r: Row[]) => setRows(r), []);
  const qtyOf = useCallback((r: Row) => edits[String(r.key)] ?? Number(r.can_from_cs ?? 0), [edits]);

  const plan = useMemo(() => rows.map((r) => ({ r, q: qtyOf(r) })).filter((x) => x.q > 0), [rows, qtyOf]);
  const notMultiple = plan.filter((x) => x.q % Number(x.r.pack_qty || 1) !== 0);
  const total = plan.reduce((s, x) => s + x.q, 0);

  const qtyCol: Col = {
    key: "_qty",
    title: "К отгрузке, шт",
    width: 120,
    render: (r) =>
      can("planner") ? (
        <NumberInput
          size="xs"
          min={0}
          hideControls
          allowDecimal={false}
          thousandSeparator=" "
          value={qtyOf(r)}
          error={qtyOf(r) % Number(r.pack_qty || 1) !== 0}
          aria-label={`К отгрузке ${r.key}`}
          onClick={(e) => e.stopPropagation()}
          onChange={(v) => setEdits((e) => ({ ...e, [String(r.key)]: typeof v === "number" ? v : 0 }))}
        />
      ) : (
        fmtInt(r.can_from_cs)
      ),
  };
  const boxesCol: Col = {
    key: "_boxes",
    title: "Коробов",
    kind: "num",
    width: 75,
    render: (r) => fmtNum(qtyOf(r) / Number(r.pack_qty || 1)),
  };

  async function approveAll() {
    setBusy(true);
    try {
      const items = plan.map(({ r, q }) => ({ kind: "replenishment", platform: r.platform, channel: r.channel, location: r.location, article: r.article, qty: q }));
      const res = await post<{ created: Decision[]; warnings: string[] }>("/decisions/batch", { items });
      if (await approve(res.created.map((d) => d.id))) setEdits({});
    } catch (e) {
      notifications.show({ color: "red", title: "Не сохранено", message: e instanceof ApiError ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Stack gap="xs">
      {modal}
      <Group justify="space-between">
        <Title order={4}>Пополнение</Title>
        {can("planner") && (
          <Button size="xs" color="teal" disabled={plan.length === 0} loading={busy} onClick={approveAll}>
            Утвердить показанные: {fmtInt(plan.length)} строк, {fmtInt(total)} шт
          </Button>
        )}
      </Group>
      {notMultiple.length > 0 && (
        <Alert color="yellow" py={6}>
          Не кратно коробу: {notMultiple.length} строк (подсвечены). Утвердить можно, но проверьте количество.
        </Alert>
      )}
      <Text size="xs" c="dimmed">
        Сгруппируйте по площадке → локации, чтобы увидеть итоги по направлениям; без группировки — строки с вводом количества.
        «Утвердить» берёт строки, которые сейчас показаны (с учётом фильтров), с количеством больше нуля.
      </Text>
      <DataTable
        id="replenishment"
        endpoint="calc"
        columns={[...COLS, qtyCol, boxesCol]}
        allowedFilters={CALC_FILTERS}
        groupOptions={CALC_GROUPS}
        defaultGroupBy={["platform", "location"]}
        fixedParams={{ action: "Допоставить" }}
        defaultSort="platform,location,article"
        rowKey={(r) => String(r.key)}
        onRows={onRows}
        onRowClick={(r) => setParam("sku", String(r.article))}
      />
    </Stack>
  );
}
