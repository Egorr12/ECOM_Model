import { Alert, Badge, Button, Group, Modal, Paper, Stack, Text, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useState } from "react";

import { ApiError, download, post } from "../api/client";
import { useExport, useExportPending, useExports, useInvalidateAll } from "../api/queries";
import type { ExportBatch, ExportCreated, Row } from "../api/types";
import { fmtDateTime, fmtInt } from "../lib/format";
import { useAuth } from "../state/auth";
import { SimpleTable } from "./SimpleTable";

const KIND_RU: Record<string, string> = {
  wb_fbs: "WB FBS",
  ozon_fbs: "Ozon FBS",
  ym_fbs: "ЯМ FBS",
  replenishment: "Заявка на пополнение",
};

/** Сверка — всегда текстом (цвет только дублирует). */
function ReconcileText({ b }: { b: ExportBatch }) {
  const r = b.reconcile;
  if (r.state === "n/a") return <Text size="xs" c="dimmed">не сверяется</Text>;
  if (r.state === "pending")
    return (
      <Text size="xs" c="dimmed">
        {b.done_at ? "ждёт следующего снапшота" : "ждёт загрузки в кабинет"}
      </Text>
    );
  if (r.state === "ok")
    return (
      <Text size="xs" c="teal.8">
        ✓ совпадает (снапшот {r.snapshot_id})
      </Text>
    );
  return (
    <Text size="xs" c="red.8" fw={600}>
      ✕ расхождений: {r.mismatches} (снапшот {r.snapshot_id})
    </Text>
  );
}

function ExportDetails({ id, onClose }: { id: number | null; onClose: () => void }) {
  const { data } = useExport(id);
  const fbs = data?.kind.endsWith("_fbs");
  return (
    <Modal opened={id !== null} onClose={onClose} size="xl" title={data ? `${KIND_RU[data.kind] ?? data.kind}: ${data.file_name}` : "Выгрузка"}>
      {data && (
        <Stack gap="xs">
          <ReconcileText b={data} />
          {fbs && (
            <Text size="xs" c="dimmed">
              Кабинет заменяет остаток, а не прибавляет: в файле «было опубликовано + добавка». После загрузки в кабинет следующий снапшот показывает, что опубликовано на самом деле.
            </Text>
          )}
          <SimpleTable
            rows={(data.lines ?? []) as unknown as Row[]}
            columns={
              fbs
                ? [
                    { key: "article", title: "Артикул" },
                    { key: "published_before", title: "Было опубликовано", kind: "int" },
                    { key: "add", title: "Добавка", kind: "int" },
                    { key: "expected", title: "Ожидается", kind: "int" },
                    { key: "actual", title: "Факт", kind: "int" },
                    { key: "match", title: "Сверка", render: (r) => (r.match === null || r.match === undefined ? "—" : r.match ? "✓ совпадает" : "✕ расхождение") },
                  ]
                : [
                    { key: "platform", title: "Площадка" },
                    { key: "channel", title: "Канал" },
                    { key: "location", title: "Локация" },
                    { key: "article", title: "Артикул" },
                    { key: "qty", title: "Кол-во", kind: "int" },
                    { key: "pack_qty", title: "Кратность", kind: "int" },
                    { key: "boxes", title: "Коробов", kind: "int" },
                    { key: "comment", title: "Комментарий" },
                  ]
            }
          />
        </Stack>
      )}
    </Modal>
  );
}

/** Файлы для кабинетов и заявки по утверждённым решениям + история выгрузок со сверкой. */
export function ExportsPanel() {
  const { can } = useAuth();
  const pending = useExportPending();
  const list = useExports();
  const invalidate = useInvalidateAll();
  const [busy, setBusy] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [details, setDetails] = useState<number | null>(null);

  async function create(kind: string) {
    setBusy(kind);
    setWarnings([]);
    try {
      const r = await post<ExportCreated>(`/exports/${kind}`);
      download(`/exports/${r.id}/file`);
      notifications.show({ color: "teal", title: "Файл сформирован", message: `${r.file_name}: строк ${fmtInt(r.rows)}, решений ${r.decisions.length}` });
      setWarnings(r.warnings);
      await invalidate();
    } catch (e) {
      notifications.show({ color: "red", title: "Файл не сформирован", message: e instanceof ApiError ? e.message : String(e), autoClose: 15000 });
    } finally {
      setBusy(null);
    }
  }

  async function markDone(b: ExportBatch) {
    try {
      await post(`/exports/${b.id}/done`);
      await invalidate();
    } catch (e) {
      notifications.show({ color: "red", title: "Не отмечено", message: e instanceof ApiError ? e.message : String(e) });
    }
  }

  return (
    <Paper withBorder p="xs">
      <Stack gap="xs">
        <Group justify="space-between">
          <Title order={5}>Выгрузки</Title>
          {can("planner") && (
            <Group gap="xs">
              {(pending.data ?? []).map((p) => (
                <Button
                  key={p.kind}
                  size="xs"
                  variant={p.decisions ? "filled" : "default"}
                  disabled={!p.decisions}
                  loading={busy === p.kind}
                  onClick={() => create(p.kind)}
                >
                  {KIND_RU[p.kind] ?? p.title}
                  <Badge ml={6} size="xs" variant="white" color="dark">
                    {p.kind === "replenishment" ? fmtInt(p.decisions) : `${fmtInt(p.skus)} SKU`}
                  </Badge>
                </Button>
              ))}
            </Group>
          )}
        </Group>
        {warnings.length > 0 && (
          <Alert color="yellow" py={6} withCloseButton onClose={() => setWarnings([])} title="Проверьте заявку">
            {warnings.map((w) => (
              <Text key={w} size="xs">
                {w}
              </Text>
            ))}
          </Alert>
        )}
        <SimpleTable
          rows={(list.data ?? []) as unknown as Row[]}
          onRowClick={(r) => setDetails(Number(r.id))}
          empty="Выгрузок ещё не было"
          columns={[
            { key: "id", title: "№" },
            { key: "kind", title: "Вид", render: (r) => KIND_RU[String(r.kind)] ?? String(r.kind) },
            { key: "file_name", title: "Файл" },
            { key: "rows", title: "Строк", kind: "int" },
            { key: "created_by", title: "Сформировал" },
            { key: "created_at", title: "Когда", render: (r) => fmtDateTime(r.created_at) },
            { key: "done_at", title: "Загружено в кабинет", render: (r) => (r.done_at ? `${fmtDateTime(r.done_at)} · ${r.done_by ?? ""}` : "—") },
            { key: "reconcile", title: "Сверка", render: (r) => <ReconcileText b={r as unknown as ExportBatch} /> },
            {
              key: "_actions",
              title: "",
              render: (r) => (
                <Group gap={4} wrap="nowrap" onClick={(e) => e.stopPropagation()}>
                  <Button size="compact-xs" variant="subtle" onClick={() => download(`/exports/${r.id}/file`)}>
                    Скачать
                  </Button>
                  {can("planner") && !r.done_at && (
                    <Button size="compact-xs" variant="light" onClick={() => markDone(r as unknown as ExportBatch)}>
                      Загружено в кабинет
                    </Button>
                  )}
                </Group>
              ),
            },
          ]}
        />
      </Stack>
      <ExportDetails id={details} onClose={() => setDetails(null)} />
    </Paper>
  );
}
