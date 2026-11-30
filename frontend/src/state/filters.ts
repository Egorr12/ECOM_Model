import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router-dom";

// Глобальные фильтры и выбранный снапшот живут в URL: ссылкой можно поделиться.
export const GLOBAL_FILTERS = ["platform", "channel", "abc", "product_category", "status_1c"] as const;
export type GlobalFilter = (typeof GLOBAL_FILTERS)[number];

export function useUrlState() {
  const [sp, setSp] = useSearchParams();
  const snapshot = sp.get("snapshot") ? Number(sp.get("snapshot")) : undefined;

  const filters = useMemo(() => {
    const out: Record<string, string[]> = {};
    for (const key of new Set(sp.keys())) {
      if (key === "snapshot" || key === "sku") continue;
      out[key] = sp.getAll(key);
    }
    return out;
  }, [sp]);

  const setParam = useCallback(
    (key: string, values: string[] | string | null) => {
      setSp(
        (prev) => {
          const next = new URLSearchParams(prev);
          next.delete(key);
          const list = values === null ? [] : Array.isArray(values) ? values : [values];
          list.filter((v) => v !== "").forEach((v) => next.append(key, v));
          return next;
        },
        { replace: true },
      );
    },
    [setSp],
  );

  const setMany = useCallback(
    (values: Record<string, string[] | string | null>) => {
      setSp((prev) => {
        const next = new URLSearchParams(prev);
        for (const [key, v] of Object.entries(values)) {
          next.delete(key);
          const list = v === null ? [] : Array.isArray(v) ? v : [v];
          list.filter((x) => x !== "").forEach((x) => next.append(key, x));
        }
        return next;
      });
    },
    [setSp],
  );

  const sku = sp.get("sku") ?? undefined;
  return { snapshot, filters, setParam, setMany, sku, searchParams: sp };
}

/** Только те фильтры из URL, которые поддерживает эндпоинт (иначе сервер вернёт 422). */
export function pickFilters(filters: Record<string, string[]>, allowed: readonly string[]): Record<string, string[]> {
  const out: Record<string, string[]> = {};
  for (const k of allowed) if (filters[k]?.length) out[k] = filters[k];
  return out;
}
