import { Button } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useState } from "react";

import { ApiError, get, post } from "../api/client";
import { useInvalidateAll } from "../api/queries";
import type { Snapshot } from "../api/types";

/** «Обновить»: запуск обновления и ожидание результата с прогрессом. */
export function RefreshButton({ sources, recalcOnly, label = "Обновить" }: { sources?: string[]; recalcOnly?: boolean; label?: string }) {
  const [busy, setBusy] = useState(false);
  const invalidate = useInvalidateAll();
  async function run() {
    setBusy(true);
    try {
      const { snapshot_id } = await post<{ snapshot_id: number }>("/refresh", { sources, recalc_only: !!recalcOnly });
      notifications.show({ id: `refresh-${snapshot_id}`, loading: true, title: "Обновление", message: `Снапшот ${snapshot_id} считается…`, autoClose: false });
      for (;;) {
        await new Promise((r) => setTimeout(r, 2000));
        const s = await get<Snapshot>(`/snapshots/${snapshot_id}`);
        if (s.status !== "running") {
          notifications.update({
            id: `refresh-${snapshot_id}`,
            loading: false,
            color: s.status === "ok" ? "teal" : s.status === "partial" ? "yellow" : "red",
            title: s.status === "ok" ? "Обновлено" : s.status === "partial" ? "Обновлено с замечаниями" : "Ошибка обновления",
            message: s.error_text ?? (s.warnings.length ? s.warnings.slice(0, 3).join("; ") : `Снапшот ${snapshot_id}`),
            autoClose: 8000,
          });
          break;
        }
      }
      await invalidate();
    } catch (e) {
      notifications.show({ color: "red", title: "Обновление не запущено", message: e instanceof ApiError ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }
  return (
    <Button size="xs" onClick={run} loading={busy}>
      {label}
    </Button>
  );
}
