import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, get, type Params } from "./client";
import type {
  ExportBatch,
  ExportPending,
  Control,
  Dashboard,
  Decision,
  Me,
  PlanVersion,
  RefInfo,
  Row,
  SettingItem,
  SkuCard,
  Snapshot,
  TableResponse,
  User,
} from "./types";
import { DEFAULT_DOS, type DosThresholds } from "../lib/format";

export const useMe = () =>
  useQuery({ queryKey: ["me"], queryFn: () => get<Me>("/auth/me"), retry: false, staleTime: 60_000 });

export const useSnapshots = () =>
  useQuery({ queryKey: ["snapshots"], queryFn: () => get<Snapshot[]>("/snapshots", { limit: 50 }), refetchInterval: 60_000 });

export const useDashboard = (snapshot?: number) =>
  useQuery({ queryKey: ["dashboard", snapshot], queryFn: () => get<Dashboard>("/dashboard", { snapshot }) });

export const useControl = (snapshot?: number) =>
  useQuery({ queryKey: ["control", snapshot], queryFn: () => get<Control>("/control", { snapshot }) });

export const useTable = (endpoint: string, params: Params, enabled = true) =>
  useQuery({
    queryKey: ["table", endpoint, params],
    queryFn: () => get<TableResponse>(`/${endpoint}`, params),
    placeholderData: keepPreviousData,
    enabled,
  });

export const useSku = (article?: string, snapshot?: number) =>
  useQuery({
    queryKey: ["sku", article, snapshot],
    queryFn: () => get<SkuCard>(`/sku/${encodeURIComponent(article ?? "")}`, { snapshot }),
    enabled: !!article,
  });

export const useSkuSearch = (q: string, snapshot?: number) =>
  useQuery({
    queryKey: ["sku-search", q, snapshot],
    queryFn: () => get<Row[]>("/sku", { q, snapshot, limit: 15 }),
    enabled: q.trim().length >= 2,
  });

export const useSettings = () => useQuery({ queryKey: ["settings"], queryFn: () => get<SettingItem[]>("/settings") });

/** Пороги подсветки DOS из настроек (правило 10: пороги — только из параметров). */
export function useDosThresholds(): DosThresholds {
  const { data } = useSettings();
  if (!data) return DEFAULT_DOS;
  const v = (k: string, d: number) => {
    const x = data.find((s) => s.key === k)?.value;
    return typeof x === "number" ? x : d;
  };
  return { red: v("dos_red_below", DEFAULT_DOS.red), yellow: v("dos_yellow_below", DEFAULT_DOS.yellow), blue: v("dos_blue_above", DEFAULT_DOS.blue) };
}

export const useRefs = () => useQuery({ queryKey: ["refs"], queryFn: () => get<RefInfo[]>("/refs") });
export const useRefRows = (name?: string) =>
  useQuery({ queryKey: ["ref", name], queryFn: () => get<Row[]>(`/refs/${name}`), enabled: !!name });
export const usePlanVersions = () => useQuery({ queryKey: ["plan"], queryFn: () => get<PlanVersion[]>("/plan/versions") });
export const useUsers = (enabled: boolean) => useQuery({ queryKey: ["users"], queryFn: () => get<User[]>("/users"), enabled });
export const useDecisions = (params: Params) =>
  useQuery({ queryKey: ["decisions", params], queryFn: () => get<Decision[]>("/decisions", params) });
export const useExportPending = () => useQuery({ queryKey: ["exports", "pending"], queryFn: () => get<ExportPending[]>("/exports/pending") });
export const useExports = () => useQuery({ queryKey: ["exports", "list"], queryFn: () => get<ExportBatch[]>("/exports", { limit: 100 }) });
export const useExport = (id: number | null) =>
  useQuery({ queryKey: ["exports", "one", id], queryFn: () => get<ExportBatch>(`/exports/${id}`), enabled: id !== null });

/** После изменения данных — перечитать всё зависящее от снапшота. */
export function useInvalidateAll() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "me" });
}

export function useApiMutation<TIn, TOut>(fn: (input: TIn) => Promise<TOut>, invalidate = true) {
  const inv = useInvalidateAll();
  return useMutation({ mutationFn: fn, onSuccess: () => (invalidate ? inv() : undefined) });
}

export { api };
