import { Accordion, Alert, Badge, Button, FileButton, Group, Select, Stack, Text, TextInput, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useState } from "react";

import { ApiError, api, post } from "../api/client";
import { useControl, useInvalidateAll } from "../api/queries";
import type { Row } from "../api/types";
import { SimpleTable } from "../components/SimpleTable";
import { StatusText } from "../components/StatusText";
import { LIGHT_COLOR, fmtDateTime, fmtInt } from "../lib/format";
import { useAuth } from "../state/auth";
import { useUrlState } from "../state/filters";

const SEV = { error: { color: "red", label: "Ошибка" }, warning: { color: "yellow", label: "Предупреждение" }, info: { color: "gray", label: "Инфо" } };
const SRC = { ok: "teal", stale: "yellow", no_data: "red", error: "red" } as const;
const SRC_RU = { ok: "OK", stale: "Устарел", no_data: "Нет данных", error: "Ошибка" } as const;
const FILE_EXT: Record<string, string> = { CS: ".csv", UNBOOKED: ".csv", PROD: ".csv" };

function Upload({ code }: { code: string }) {
  const invalidate = useInvalidateAll();
  const [busy, setBusy] = useState(false);
  async function send(file: File | null) {
    if (!file) return;
    setBusy(true);
    try {
      const form = new FormData();
      form.append("file", file);
      const r = await api<{ snapshot_id: number }>("POST", `/files/upload/${code}`, { form });
      notifications.show({ color: "teal", title: "Файл загружен", message: `Запущено обновление, снапшот ${r.snapshot_id}` });
      setTimeout(() => void invalidate(), 4000);
    } catch (e) {
      notifications.show({ color: "red", title: "Файл не загружен", message: e instanceof ApiError ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }
  return (
    <FileButton onChange={send} accept={FILE_EXT[code] ?? ".xlsx"}>
      {(props) => (
        <Button {...props} size="compact-xs" variant="subtle" loading={busy}>
          Загрузить файл
        </Button>
      )}
    </FileButton>
  );
}

/** «Контроль»: источники снапшота, проверки качества, блокировки и их снятие, журнал запусков. */
export function ControlPage() {
  const { snapshot } = useUrlState();
  const { data, error } = useControl(snapshot);
  const { can } = useAuth();
  const invalidate = useInvalidateAll();
  const [block, setBlock] = useState<string | null>(null);
  const [comment, setComment] = useState("");

  if (error) return <Alert color="red">{error.message}</Alert>;
  if (!data) return <Text c="dimmed">Загрузка…</Text>;
  const fileSources = new Set(["WB_FBS", "WB_RB", "SOH", "WB_SUP", "OZ_SUP", "SKU_STATUS", "SKU_LOGISTICS", "FACT", "CS", "UNBOOKED", "PROD", "FF_KZN", "FF_SPB", "FF_KRD", "FF_EKB", "SKU_REF"]);
  const rawBlocks = [...new Set(data.checks.filter((c) => c.severity !== "info").flatMap((c) => c.blocks))];

  async function refreshSource(code: string) {
    try {
      const r = await post<{ snapshot_id: number }>("/refresh", { sources: [code] });
      notifications.show({ color: "teal", title: "Обновление запущено", message: `Снапшот ${r.snapshot_id}` });
      setTimeout(() => void invalidate(), 4000);
    } catch (e) {
      notifications.show({ color: "red", title: "Не запущено", message: e instanceof ApiError ? e.message : String(e) });
    }
  }

  async function override() {
    try {
      await post("/control/override", { block, comment }, { snapshot });
      setComment("");
      setBlock(null);
      await invalidate();
    } catch (e) {
      notifications.show({ color: "red", title: "Блокировка не снята", message: e instanceof ApiError ? e.message : String(e) });
    }
  }

  return (
    <Stack gap="md">
      <Group justify="space-between">
        <Title order={4}>Контроль · снапшот {data.snapshot_id}</Title>
        <Badge size="lg" color={LIGHT_COLOR[data.light]}>
          {data.light === "green" ? "Всё в порядке" : data.light === "yellow" ? "Есть предупреждения" : "Есть ошибки"}
        </Badge>
      </Group>
      {data.blocked.length > 0 && (
        <Alert color="red" title="Заблокированы выгрузки и утверждение решений">
          {data.blocked.join(", ")}. Исправьте источник или снимите блокировку с комментарием (пишется в журнал).
          {can("planner") && (
            <Group mt="xs" gap="xs" align="end">
              <Select size="xs" label="Направление" data={data.blocked} value={block} onChange={setBlock} w={160} />
              <TextInput size="xs" label="Комментарий" value={comment} onChange={(e) => setComment(e.currentTarget.value)} w={420} />
              <Button size="xs" color="red" variant="light" disabled={!block || comment.trim().length < 5} onClick={override}>
                Снять блокировку
              </Button>
            </Group>
          )}
        </Alert>
      )}
      {data.overrides.length > 0 && (
        <Alert color="gray" title="Снятые вручную блокировки">
          {data.overrides.map((o) => (
            <Text key={o.block} size="sm">
              {o.block} — {o.comment} ({o.created_by}, {fmtDateTime(o.created_at)})
            </Text>
          ))}
        </Alert>
      )}
      <div>
        <Title order={6} mb="xs">
          Проверки качества {rawBlocks.length === 0 && data.checks.length === 0 && "— замечаний нет"}
        </Title>
        <Accordion variant="separated" multiple>
          {data.checks.map((c, i) => (
            <Accordion.Item key={i} value={String(i)}>
              <Accordion.Control>
                <Group gap="xs">
                  <Badge color={SEV[c.severity].color} variant="light">
                    {SEV[c.severity].label}
                  </Badge>
                  <Text size="sm" fw={600}>
                    {c.title}
                  </Text>
                  <Text size="sm" c="dimmed">
                    {c.message}
                  </Text>
                  {c.blocks.map((b) => (
                    <Badge key={b} size="xs" color="red" variant="outline">
                      блокирует {b}
                    </Badge>
                  ))}
                </Group>
              </Accordion.Control>
              <Accordion.Panel>
                {c.details.length > 0 ? (
                  <Text size="xs" style={{ whiteSpace: "pre-wrap" }}>
                    {c.details.join("\n")}
                  </Text>
                ) : (
                  <Text size="xs" c="dimmed">
                    Подробностей нет
                  </Text>
                )}
                {c.code === "unmapped_warehouse" && (
                  <Text size="xs" mt={4}>
                    Добавить в справочник: «Настройки» → «Справочники» → «Склады» или «Клиенты 1С».
                  </Text>
                )}
              </Accordion.Panel>
            </Accordion.Item>
          ))}
        </Accordion>
      </div>
      <div>
        <Title order={6} mb="xs">
          Источники снапшота
        </Title>
        <SimpleTable
          rows={data.sources as unknown as Row[]}
          columns={[
            { key: "title", title: "Источник" },
            { key: "status", title: "Статус", render: (r) => <StatusText value={SRC_RU[r.status as keyof typeof SRC_RU]} color={SRC[r.status as keyof typeof SRC]} /> },
            { key: "rows", title: "Строк", kind: "int" },
            { key: "qty_sum", title: "Сумма, шт", kind: "int" },
            { key: "source_ts", title: "Данные на", render: (r) => fmtDateTime(r.source_ts) },
            { key: "file_name", title: "Файл" },
            { key: "copied_from_snapshot_id", title: "Из снапшота", render: (r) => (r.copied_from_snapshot_id ? String(r.copied_from_snapshot_id) : "") },
            { key: "duration_ms", title: "мс", kind: "int" },
            { key: "error_text", title: "Ошибка / замечание" },
            {
              key: "_act",
              title: "",
              render: (r) =>
                can("planner") ? (
                  <Group gap={2} wrap="nowrap">
                    <Button size="compact-xs" variant="subtle" onClick={() => refreshSource(String(r.source_code))}>
                      Обновить
                    </Button>
                    {fileSources.has(String(r.source_code)) && <Upload code={String(r.source_code)} />}
                  </Group>
                ) : null,
            },
          ]}
        />
      </div>
      <div>
        <Title order={6} mb="xs">
          Журнал запусков
        </Title>
        <SimpleTable
          rows={data.runs as unknown as Row[]}
          columns={[
            { key: "id", title: "Снапшот" },
            { key: "started_at", title: "Начало", render: (r) => fmtDateTime(r.started_at) },
            { key: "finished_at", title: "Конец", render: (r) => fmtDateTime(r.finished_at) },
            { key: "status", title: "Статус" },
            { key: "trigger", title: "Запуск" },
            { key: "created_by", title: "Кто" },
            { key: "error_text", title: "Ошибка" },
          ]}
        />
      </div>
      <Text size="xs" c="dimmed">
        Строк в источниках всего: {fmtInt(data.sources.reduce((s, x) => s + x.rows, 0))}
      </Text>
    </Stack>
  );
}
