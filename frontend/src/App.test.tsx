import { MantineProvider } from "@mantine/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import { SCREENS } from "./screens";

function renderApp(path = "/") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MantineProvider>
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
          <App />
        </MemoryRouter>
      </QueryClientProvider>
    </MantineProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("каркас приложения", () => {
  it("показывает все экраны из ТЗ в навигации", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    renderApp();
    for (const s of SCREENS) {
      expect(screen.getAllByText(s.title).length).toBeGreaterThan(0);
    }
  });

  it("показывает статус сервера из /api/health", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ status: "ok", version: "0.0.1", connectors_mode: "fixtures" }))),
    );
    renderApp("/fbs");
    expect(await screen.findByText("Сервер доступен")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "FBS" })).toBeInTheDocument();
  });

  it("явно показывает недоступность сервера", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("", { status: 500 })));
    renderApp();
    expect(await screen.findByText("Нет связи с сервером")).toBeInTheDocument();
  });
});
