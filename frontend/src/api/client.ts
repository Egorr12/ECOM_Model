// Единая точка обращения к REST API. Фронтенд ничего не считает сам — только показывает.

export type CheckStatus = "ok" | "error" | "not_configured";

export interface Check {
  status: CheckStatus;
  detail: string | null;
}

export interface Health {
  status: "ok" | "degraded";
  version: string;
  connectors_mode: string;
  marketplace_write_enabled: boolean;
  database: Check;
  dwh: Check;
  folders: Record<string, Check>;
  last_snapshot_at: string | null;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function apiGet<T>(path: string): Promise<T> {
  const r = await fetch(`/api${path}`, { credentials: "include" });
  if (!r.ok) {
    throw new ApiError(r.status, `Ошибка сервера ${r.status} при запросе ${path}`);
  }
  return (await r.json()) as T;
}

export const getHealth = () => apiGet<Health>("/health");
