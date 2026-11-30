import { Button, Group, Modal, Stack, Text } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useState, type ReactNode } from "react";

import { ApiError, post } from "../api/client";
import { useInvalidateAll } from "../api/queries";
import type { CsCheck, Decision } from "../api/types";
import { fmtInt } from "../lib/format";

/** Утверждение решений: при превышении ЦС сервер требует явного подтверждения — показываем, что превышено. */
export function useApprove(): { approve: (ids: number[]) => Promise<boolean>; modal: ReactNode } {
  const invalidate = useInvalidateAll();
  const [pending, setPending] = useState<{ ids: number[]; over: CsCheck[]; resolve: (ok: boolean) => void } | null>(null);

  async function send(ids: number[], confirm: boolean): Promise<"ok" | "over" | "error"> {
    try {
      const r = await post<{ approved: Decision[] }>("/decisions/approve", { ids, confirm_over_cs: confirm });
      notifications.show({ color: "teal", title: "Утверждено", message: `Решений: ${r.approved.length}. Файл для кабинета — на экране «Решения и выгрузки» (этап 6).` });
      await invalidate();
      return "ok";
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && e.detail && typeof e.detail === "object" && "over" in e.detail) {
        return "over";
      }
      notifications.show({ color: "red", title: "Не утверждено", message: e instanceof ApiError ? e.message : String(e), autoClose: 10000 });
      return "error";
    }
  }

  async function approve(ids: number[]): Promise<boolean> {
    const res = await send(ids, false);
    if (res !== "over") return res === "ok";
    const over = await post<CsCheck[]>("/decisions/check", { items: [] });
    return new Promise((resolve) => setPending({ ids, over: over.filter((o) => o.check !== "OK"), resolve }));
  }

  const modal = (
    <Modal opened={!!pending} onClose={() => (pending?.resolve(false), setPending(null))} title="Решения превышают свободный остаток ЦС" size="lg">
      <Stack>
        <Text size="sm">Подтвердите, что утверждаете решения сверх свободного остатка центрального склада:</Text>
        {pending?.over.slice(0, 15).map((o) => (
          <Text key={o.article} size="sm">
            <b>{o.article}</b> — свободно {fmtInt(o.cs_free)}, на FBS уже {fmtInt(o.fbs_already)}, добавки FBS {fmtInt(o.fbs_add)}, пополнение{" "}
            {fmtInt(o.replenishment)} → <Text span c="red" fw={700}>{fmtInt(o.cs_left)}</Text>
          </Text>
        ))}
        <Group justify="flex-end">
          <Button variant="default" onClick={() => (pending?.resolve(false), setPending(null))}>
            Отмена
          </Button>
          <Button
            color="red"
            onClick={async () => {
              const p = pending;
              setPending(null);
              if (p) p.resolve((await send(p.ids, true)) === "ok");
            }}
          >
            Утвердить с превышением
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
  return { approve, modal };
}
