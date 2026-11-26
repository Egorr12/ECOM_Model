import { Badge, Tooltip } from "@mantine/core";

import { useHealth } from "../hooks/useHealth";

// Индикатор свежести: зелёный / жёлтый / красный. Пока (этап 0) — по /api/health.
export function FreshnessIndicator() {
  const { data, isError, isLoading } = useHealth();
  if (isLoading) return <Badge color="gray">Проверка…</Badge>;
  if (isError || !data) {
    return (
      <Tooltip label="Сервер не отвечает">
        <Badge color="red">Нет связи с сервером</Badge>
      </Tooltip>
    );
  }
  const ok = data.status === "ok";
  return (
    <Tooltip label={`Версия ${data.version}, режим источников: ${data.connectors_mode}`}>
      <Badge color={ok ? "green" : "yellow"}>{ok ? "Сервер доступен" : "Есть проблемы"}</Badge>
    </Tooltip>
  );
}
