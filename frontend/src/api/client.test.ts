import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, api, buildQuery } from "./client";

afterEach(() => {
  vi.unstubAllGlobals();
  document.cookie = "ecom_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

describe("клиент API", () => {
  it("повторяющиеся параметры фильтров и пропуск пустых", () => {
    expect(buildQuery({ platform: ["Ozon", "WB"], q: "", limit: 10, x: undefined })).toBe("?platform=Ozon&platform=WB&limit=10");
  });

  it("изменяющие запросы несут CSRF-токен из cookie", async () => {
    document.cookie = "ecom_csrf=tok123";
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ ok: 1 }), { headers: { "content-type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);
    await api("PUT", "/settings", { body: { values: {} } });
    const [, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect((init.headers as Record<string, string>)["X-CSRF-Token"]).toBe("tok123");
    expect(init.credentials).toBe("include");
  });

  it("ошибка сервера — текстом из detail, 401 — событие «нужен вход»", async () => {
    const seen = vi.fn();
    window.addEventListener("ecom:unauthorized", seen);
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "Нужно войти в систему" }), { status: 401, headers: { "content-type": "application/json" } })));
    const err = await api("GET", "/calc").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(401);
    expect((err as ApiError).message).toBe("Нужно войти в систему");
    expect(seen).toHaveBeenCalled();
  });
});
