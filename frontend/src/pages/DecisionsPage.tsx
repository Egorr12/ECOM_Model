import { Alert, Button, Group, Menu, SegmentedControl, Stack, Text, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useState } from "react";

import { ApiError, api } from "../api/client";
import { useDecisions, useInvalidateAll } from "../api/queries";
import type { Decision, Row } from "../api/types";
import { SimpleTable } from "../components/SimpleTable";
import { useApprove } from "../hooks/useApprove";
import { fmtDateTime } from "../lib/format";
import { useAuth } from "../state/auth";
import { useUrlState } from "../state/filters";

const STATUS_RU: Record<string, string> = {
  draft: "черновик",
  approved: "утверждено",
  exported: "выгружено",
  done: "загружено в кабинет",
  cancelled: "отменено",
};
const NEXT: Record<string, { to: string; label: string }[]> = {
  draft: [{ to: "cancelled", label: "Отменить" }],
  approved: [
    { to: "draft", label: "Вернуть в черновик" },
    { to: "cancelled", label: "Отменить" },
  ],
  exported: [
    { to: "done", label: "Отметить «Загружено в кабинет»" },
    { to: "cancelled", label: "Отменить" },
  ],
};

/** История решений. Формирование файлов для кабинетов и заявок — этап 6. */
export function DecisionsPage() {
  const [status, setStatus] = useState("draft,approved,exported");
  const { data, error } = useDecisions({ status: status || undefined, limit: 2000 });
  const { can } = useAuth();
  const { setParam } = useUrlState();
  const invalidate = useInvalidateAll();
  const { approve, modal } = useApprove();
  const drafts = (data ?? []).filter((d) => d.status === "draft");

  async function move(d: Decision, to: string) {
    try {
      await api("PATCH", `/decisions/${d.id}`, { body: { status: to } });
      await invalidate();
    } catch (e) {
      notifications.show({ color: "red", title: "Не изменено", message: e instanceof ApiError ? e.message : String(e) });
    }
  }

  return (
    <Stack gap="xs">
      {modal}
      <Group justify="space-between">
        <Title order={4}>Решения и выгрузки</Title>
        <Group gap="xs">
          <SegmentedControl
            size="xs"
            value={status}
            onChange={setStatus}
            data={[
              { value: "draft,approved,exported", label: "В работе" },
              { value: "draft", label: "Черновики" },
              { value: "approved", label: "Утверждённые" },
              { value: "done", label: "Загружены" },
              { value: "cancelled", label: "Отменённые" },
              { value: "", label: "Все" },
            ]}
          />
          {can("planner") && drafts.length > 0 && (
            <Button size="xs" color="teal" onClick={() => approve(drafts.map((d) => d.id))}>
              Утвердить все черновики ({drafts.length})
            </Button>
          )}
        </Group>
      </Group>
      <Alert color="blue" py={6}>
        Файлы для кабинетов WB / Ozon / ЯМ и заявки на пополнение по утверждённым решениям появятся на этапе 6 (нужны актуальные шаблоны кабинетов).
      </Alert>
      {error && <Text c="red">{error.message}</Text>}
      <SimpleTable
        rows={(data ?? []) as unknown as Row[]}
        onRowClick={(r) => setParam("sku", String(r.article))}
        columns={[
          { key: "id", title: "№" },
          { key: "kind", title: "Тип", render: (r) => (r.kind === "fbs" ? "FBS" : "Пополнение") },
          { key: "platform", title: "Площадка" },
          { key: "channel", title: "Канал" },
          { key: "location", title: "Локация" },
          { key: "article", title: "Артикул" },
          { key: "qty", title: "Кол-во", kind: "int" },
          { key: "status", title: "Статус", render: (r) => STATUS_RU[String(r.status)] ?? String(r.status) },
          { key: "comment", title: "Комментарий" },
          { key: "created_by", title: "Автор" },
          { key: "created_at", title: "Создано", render: (r) => fmtDateTime(r.created_at) },
          { key: "approved_by", title: "Утвердил" },
          { key: "snapshot_id", title: "Снапшот" },
          {
            key: "_actions",
            title: "",
            render: (r) =>
              can("planner") && NEXT[String(r.status)] ? (
                <Menu>
                  <Menu.Target>
                    <Button size="compact-xs" variant="subtle" onClick={(e) => e.stopPropagation()}>
                      …
                    </Button>
                  </Menu.Target>
                  <Menu.Dropdown onClick={(e) => e.stopPropagation()}>
                    {NEXT[String(r.status)].map((n) => (
                      <Menu.Item key={n.to} onClick={() => move(r as unknown as Decision, n.to)}>
                        {n.label}
                      </Menu.Item>
                    ))}
                  </Menu.Dropdown>
                </Menu>
              ) : null,
          },
        ]}
        empty="Решений нет"
      />
    </Stack>
  );
}
