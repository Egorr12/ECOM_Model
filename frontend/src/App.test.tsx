import { MantineProvider } from "@mantine/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { LoginPage } from "./pages/LoginPage";
import { AuthGate } from "./state/auth";
import { SCREENS } from "./screens";

function renderGate() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MantineProvider>
      <QueryClientProvider client={client}>
        <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
          <AuthGate login={<LoginPage />}>
            <div>приложение</div>
          </AuthGate>
        </MemoryRouter>
      </QueryClientProvider>
    </MantineProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("вход", () => {
  it("без сессии показывает форму входа", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "Нужно войти" }), { status: 401, headers: { "content-type": "application/json" } })));
    renderGate();
    expect(await screen.findByRole("button", { name: "Войти" })).toBeInTheDocument();
  });

  it("с сессией показывает приложение", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ id: 1, login: "u", name: null, role: "viewer" }), { headers: { "content-type": "application/json" } })));
    renderGate();
    expect(await screen.findByText("приложение")).toBeInTheDocument();
  });
});

describe("экраны из ТЗ", () => {
  it("все разделы на месте", () => {
    const titles = SCREENS.map((s) => s.title);
    for (const t of ["Пульт", "Детализация", "Локации", "FBS", "Пополнение", "ЦС", "Поставки", "Решения и выгрузки", "Контроль", "Настройки"]) {
      expect(titles).toContain(t);
    }
  });
});
