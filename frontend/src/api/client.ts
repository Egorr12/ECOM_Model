// Единая точка обращения к REST API. Фронтенд ничего не считает сам — только показывает то, что посчитал сервер.

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public detail?: unknown,
  ) {
    super(message);
  }
}

export type Params = Record<string, string | number | boolean | null | undefined | (string | number)[]>;

export function csrfToken(): string | undefined {
  const m = document.cookie.match(/(?:^|; )ecom_csrf=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : undefined;
}

export function buildQuery(params?: Params): string {
  if (!params) return "";
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    if (Array.isArray(v)) v.forEach((x) => q.append(k, String(x)));
    else q.append(k, String(v));
  }
  const s = q.toString();
  return s ? `?${s}` : "";
}

function messageOf(status: number, body: unknown): string {
  if (body && typeof body === "object" && "detail" in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === "string") return d;
    if (d && typeof d === "object" && "message" in d) return String((d as { message: unknown }).message);
    if (Array.isArray(d)) return d.map((x) => (x && typeof x === "object" && "msg" in x ? String(x.msg) : String(x))).join("; ");
  }
  return `Ошибка сервера ${status}`;
}

export async function api<T>(
  method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE",
  path: string,
  opts: { params?: Params; body?: unknown; form?: FormData } = {},
): Promise<T> {
  const headers: Record<string, string> = {};
  if (method !== "GET") {
    const t = csrfToken();
    if (t) headers["X-CSRF-Token"] = t;
  }
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  const r = await fetch(`/api${path}${buildQuery(opts.params)}`, { method, headers, body, credentials: "include" });
  if (r.status === 204) return undefined as T;
  const ct = r.headers.get("content-type") ?? "";
  const data: unknown = ct.includes("application/json") ? await r.json() : await r.text();
  if (!r.ok) {
    if (r.status === 401) window.dispatchEvent(new Event("ecom:unauthorized"));
    throw new ApiError(r.status, messageOf(r.status, data), data && typeof data === "object" ? (data as { detail?: unknown }).detail : data);
  }
  return data as T;
}

export const get = <T>(path: string, params?: Params) => api<T>("GET", path, { params });
export const post = <T>(path: string, body?: unknown, params?: Params) => api<T>("POST", path, { body, params });

/** Скачать файл (xlsx) по GET — через ссылку, чтобы браузер сам сохранил с именем из Content-Disposition. */
export function download(path: string, params?: Params): void {
  const a = document.createElement("a");
  a.href = `/api${path}${buildQuery(params)}`;
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  a.remove();
}
