import { Alert, Badge, Button, Drawer, Group, NumberInput, Select, SimpleGrid, Stack, Text, TextInput, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useState } from "react";

import { ApiError, post } from "../api/client";
import { useInvalidateAll, useSku } from "../api/queries";
import type { Decision, Row } from "../api/types";
import { CS_STATUS_COLOR, fmtDos, fmtInt } from "../lib/format";
import { useAuth } from "../state/auth";
import { useUrlState } from "../state/filters";
import { DosTrend } from "./DosTrend";
import { SimpleTable } from "./SimpleTable";

const Stat = ({ label, value }: { label: string; value: string }) => (
  <div>
    <Text size="xs" c="dimmed">
      {label}
    </Text>
    <Text fw={600}>{value}</Text>
  </div>
);

function DecisionForm({ article, rows, onDone }: { article: string; rows: Row[]; onDone: () => void }) {
  const [kind, setKind] = useState<string | null>("fbs");
  const [target, setTarget] = useState<string | null>(null);
  const [qty, setQty] = useState<number | string>("");
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const targets =
    kind === "fbs"
      ? ["Ozon", "WB", "ЯМ"].map((p) => ({ value: p, label: `${p} · FBS с ЦС` }))
      : rows
          .filter((r) => r.channel !== undefined)
          .map((r) => ({ value: `${r.platform}|${r.channel}|${r.location}`, label: `${r.platform} · ${r.channel} · ${r.location}` }));
  async function save() {
    if (!target || !qty) return;
    setBusy(true);
    try {
      const [platform, channel, location] = target.split("|");
      const d = await post<Decision>("/decisions", { kind, platform, channel, location, article, qty: Number(qty), comment: comment || null });
      notifications.show({ color: "teal", title: "Черновик решения сохранён", message: d.warnings?.join("; ") || `${d.platform} · ${d.article}: ${d.qty} шт` });
      setQty("");
      onDone();
    } catch (e) {
      notifications.show({ color: "red", title: "Не сохранено", message: e instanceof ApiError ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }
  return (
    <Group align="end" gap="xs">
      <Select size="xs" w={140} label="Решение" data={[{ value: "fbs", label: "FBS" }, { value: "replenishment", label: "Пополнение" }]} value={kind} onChange={(v) => (setKind(v), setTarget(null))} />
      <Select size="xs" w={260} label="Куда" data={targets} value={target} onChange={setTarget} searchable />
      <NumberInput size="xs" w={100} label="Кол-во, шт" min={1} value={qty} onChange={setQty} allowDecimal={false} thousandSeparator=" " />
      <TextInput size="xs" w={180} label="Комментарий" value={comment} onChange={(e) => setComment(e.currentTarget.value)} />
      <Button size="xs" onClick={save} loading={busy} disabled={!target || !qty}>
        В черновик
      </Button>
    </Group>
  );
}

/** Карточка SKU (боковая панель): открывается из любой таблицы и из поиска (Ctrl+K), состояние — в URL (?sku=). */
export function SkuDrawer() {
  const { sku, snapshot, setParam } = useUrlState();
  const { data, error, isLoading } = useSku(sku, snapshot);
  const { can } = useAuth();
  const invalidate = useInvalidateAll();
  const a = data?.attributes;
  return (
    <Drawer opened={!!sku} onClose={() => setParam("sku", null)} position="right" size="xl" title={<Title order={4}>{sku}</Title>}>
      {isLoading && <Text c="dimmed">Загрузка…</Text>}
      {error && <Alert color="red">{error.message}</Alert>}
      {data && (
        <Stack gap="md">
          <div>
            <Text fw={600}>{String(a?.name ?? "Нет в справочнике")}</Text>
            <Group gap="xs" mt={4}>
              <Badge variant="light">{String(a?.status_1c ?? "—")}</Badge>
              <Badge variant="outline">Кратность {fmtInt(a?.pack_qty)}</Badge>
              <Badge variant="outline">ABC Ozon {String(a?.abc_ozon ?? "—")}</Badge>
              <Badge variant="outline">ABC WB {String(a?.abc_wb ?? "—")}</Badge>
              <Badge variant="outline">ABC ЯМ {String(a?.abc_ym ?? "—")}</Badge>
              {data.cs && (
                <Badge color={CS_STATUS_COLOR[String(data.cs.cs_status)] ?? "gray"} variant="light">
                  {String(data.cs.cs_status)}
                </Badge>
              )}
            </Group>
            <Text size="xs" c="dimmed" mt={4}>
              Категории МП: Ozon {String(a?.cat_ozon ?? "—")} · WB {String(a?.cat_wb ?? "—")} · ЯМ {String(a?.cat_ym ?? "—")}
            </Text>
          </div>
          <SimpleGrid cols={5}>
            <Stat label="Доступно в сети" value={fmtInt(data.totals.available)} />
            <Stat label="Спрос в день" value={fmtInt(data.totals.demand_day)} />
            <Stat label="DOS тек / с пост." value={`${fmtDos(data.totals.dos_now)} / ${fmtDos(data.totals.dos_inbound)}`} />
            <Stat label="ЦС свободно" value={fmtInt(data.cs?.cs_free)} />
            <Stat label="В производстве" value={fmtInt(data.cs?.in_production ?? a?.in_production)} />
          </SimpleGrid>
          <div>
            <Title order={6} mb={4}>
              По каналам
            </Title>
            <SimpleTable
              rows={data.by_channel}
              columns={[
                { key: "platform", title: "Площадка" },
                { key: "channel", title: "Канал" },
                { key: "available", title: "Доступно", kind: "int" },
                { key: "stock_with_inbound", title: "С поступл.", kind: "int" },
                { key: "demand_day", title: "Спрос/день", kind: "num" },
                { key: "dos_now", title: "DOS тек", kind: "dos" },
                { key: "dos_inbound", title: "DOS пост", kind: "dos" },
                { key: "need_rounded", title: "Потребность", kind: "int" },
                { key: "can_from_cs", title: "Можно с ЦС", kind: "int" },
              ]}
            />
          </div>
          <div>
            <Title order={6} mb={4}>
              Все локации
            </Title>
            <SimpleTable
              rows={data.calc_rows}
              columns={[
                { key: "platform", title: "Площадка" },
                { key: "channel", title: "Канал" },
                { key: "location", title: "Локация" },
                { key: "available", title: "Доступно", kind: "int" },
                { key: "in_transit", title: "В пути", kind: "int" },
                { key: "requested", title: "Заявки", kind: "int" },
                { key: "demand_day", title: "Спрос/день", kind: "num" },
                { key: "dos_now", title: "DOS тек", kind: "dos" },
                { key: "status", title: "Статус", kind: "status" },
                { key: "need_rounded", title: "Потребность", kind: "int" },
              ]}
            />
          </div>
          <div>
            <Title order={6} mb={4}>
              DOS за 60 дней
            </Title>
            <DosTrend rows={data.history} height={200} />
          </div>
          <div>
            <Title order={6} mb={4}>
              Сток по складам источника
            </Title>
            <SimpleTable
              rows={data.stock_by_warehouse}
              columns={[
                { key: "platform", title: "Площадка" },
                { key: "channel", title: "Канал" },
                { key: "location", title: "Локация" },
                { key: "warehouse", title: "Склад" },
                { key: "indicator", title: "Показатель" },
                { key: "qty", title: "Кол-во", kind: "int" },
              ]}
            />
          </div>
          <SimpleGrid cols={2}>
            <div>
              <Title order={6} mb={4}>
                FBS
              </Title>
              <SimpleTable
                rows={data.fbs}
                columns={[
                  { key: "platform", title: "Площадка" },
                  { key: "fbs_dmd", title: "FBS с ЦС", kind: "int" },
                  { key: "fbs_ff", title: "FBS с ФФ", kind: "int" },
                  { key: "dos_main", title: "DOS осн.", kind: "dos" },
                  { key: "signal", title: "Сигнал", kind: "signal" },
                ]}
                empty="Не в очереди FBS"
              />
            </div>
            <div>
              <Title order={6} mb={4}>
                Поставки в работе
              </Title>
              <SimpleTable
                rows={data.supplies}
                columns={[
                  { key: "platform", title: "Площадка" },
                  { key: "supply_no", title: "Номер" },
                  { key: "stage", title: "Этап" },
                  { key: "planned_date", title: "Дата", kind: "date" },
                  { key: "remaining", title: "Осталось", kind: "int" },
                ]}
                empty="Поставок нет"
              />
            </div>
          </SimpleGrid>
          <div>
            <Title order={6} mb={4}>
              Решения по SKU
            </Title>
            <SimpleTable
              rows={data.decisions as unknown as Row[]}
              columns={[
                { key: "kind", title: "Тип", render: (r) => (r.kind === "fbs" ? "FBS" : "Пополнение") },
                { key: "platform", title: "Площадка" },
                { key: "location", title: "Локация" },
                { key: "qty", title: "Кол-во", kind: "int" },
                { key: "status", title: "Статус" },
                { key: "created_by", title: "Автор" },
              ]}
              empty="Решений нет"
            />
            {can("planner") && (
              <div style={{ marginTop: 8 }}>
                <DecisionForm article={data.article} rows={data.calc_rows} onDone={() => void invalidate()} />
              </div>
            )}
          </div>
        </Stack>
      )}
    </Drawer>
  );
}
