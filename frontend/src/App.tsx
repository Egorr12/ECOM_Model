import { AppShell, Badge, Button, Group, Kbd, Menu, NavLink, Select, Text, Title, Tooltip } from "@mantine/core";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, Route, Routes, useLocation } from "react-router-dom";

import { post } from "./api/client";
import { useControl, useSnapshots } from "./api/queries";
import { GlobalFilters } from "./components/GlobalFilters";
import { RefreshButton } from "./components/RefreshButton";
import { SkuDrawer } from "./components/SkuDrawer";
import { SkuSearch } from "./components/SkuSearch";
import { LIGHT_COLOR, fmtDateTime } from "./lib/format";
import { ControlPage } from "./pages/ControlPage";
import { Dashboard } from "./pages/Dashboard";
import { DecisionsPage } from "./pages/DecisionsPage";
import { FbsPage } from "./pages/FbsPage";
import { ReplenishmentPage } from "./pages/ReplenishmentPage";
import { SettingsPage } from "./pages/SettingsPage";
import { CsPage, DetailsPage, LocationsPage, StockPage, SuppliesPage } from "./pages/TablePages";
import { SCREENS } from "./screens";
import { useAuth } from "./state/auth";
import { useUrlState } from "./state/filters";

const STATUS_RU: Record<string, string> = { ok: "OK", partial: "с замечаниями", failed: "ошибка", running: "считается" };
const LIGHT_RU = { green: "Источники в порядке", yellow: "Есть предупреждения", red: "Есть ошибки" };

function Header({ onSearch }: { onSearch: () => void }) {
  const { me, can } = useAuth();
  const { snapshot, setParam, searchParams } = useUrlState();
  const snaps = useSnapshots();
  const control = useControl(snapshot);
  const qc = useQueryClient();
  const current = snaps.data?.find((s) => s.id === (snapshot ?? control.data?.snapshot_id));
  const keep = searchParams.get("snapshot") ? `?snapshot=${searchParams.get("snapshot")}` : "";
  return (
    <Group h="100%" px="md" justify="space-between" wrap="nowrap">
      <Group gap="md" wrap="nowrap">
        <Title order={4}>ECOM Control Tower</Title>
        <Select
          size="xs"
          w={300}
          aria-label="Снапшот"
          placeholder="Последний снапшот"
          data={(snaps.data ?? [])
            .filter((s) => s.status !== "running")
            .map((s) => ({ value: String(s.id), label: `№${s.id} · ${fmtDateTime(s.started_at)} · ${STATUS_RU[s.status] ?? s.status}` }))}
          value={snapshot ? String(snapshot) : null}
          onChange={(v) => setParam("snapshot", v)}
          clearable
        />
        {current && (
          <Text size="xs" c="dimmed">
            срез {fmtDateTime(current.started_at)}
          </Text>
        )}
        {control.data && (
          <Tooltip label={control.data.blocked.length ? `Заблокировано: ${control.data.blocked.join(", ")}` : "Открыть «Контроль»"}>
            <Badge component={Link} to={`/control${keep}`} color={LIGHT_COLOR[control.data.light]} variant="dot" style={{ cursor: "pointer" }}>
              {LIGHT_RU[control.data.light]}
            </Badge>
          </Tooltip>
        )}
      </Group>
      <Group gap="xs" wrap="nowrap">
        <Button size="xs" variant="default" onClick={onSearch} rightSection={<Kbd size="xs">Ctrl K</Kbd>}>
          Найти SKU
        </Button>
        {can("planner") && <RefreshButton />}
        <Menu>
          <Menu.Target>
            <Button size="xs" variant="subtle">
              {me.name ?? me.login} · {me.role}
            </Button>
          </Menu.Target>
          <Menu.Dropdown>
            <Menu.Item
              onClick={async () => {
                await post("/auth/logout");
                qc.clear();
                qc.setQueryData(["me"], null);
              }}
            >
              Выйти
            </Menu.Item>
          </Menu.Dropdown>
        </Menu>
      </Group>
    </Group>
  );
}

export function App() {
  const { pathname, search } = useLocation();
  const [searchOpen, setSearchOpen] = useState(false);
  const screen = SCREENS.find((s) => s.path === pathname);
  const snap = new URLSearchParams(search).get("snapshot");
  return (
    <AppShell header={{ height: 52 }} navbar={{ width: 190, breakpoint: 0 }} padding="md">
      <AppShell.Header>
        <Header onSearch={() => setSearchOpen(true)} />
      </AppShell.Header>
      <AppShell.Navbar p="xs">
        {SCREENS.map((s) => (
          <NavLink key={s.path} component={Link} to={`${s.path}${snap ? `?snapshot=${snap}` : ""}`} label={s.title} active={pathname === s.path} />
        ))}
      </AppShell.Navbar>
      <AppShell.Main>
        {screen?.filters && (
          <div style={{ margin: "-16px -16px 12px" }}>
            <GlobalFilters />
          </div>
        )}
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/details" element={<DetailsPage />} />
          <Route path="/locations" element={<LocationsPage />} />
          <Route path="/fbs" element={<FbsPage />} />
          <Route path="/replenishment" element={<ReplenishmentPage />} />
          <Route path="/cs" element={<CsPage />} />
          <Route path="/supplies" element={<SuppliesPage />} />
          <Route path="/stock" element={<StockPage />} />
          <Route path="/decisions" element={<DecisionsPage />} />
          <Route path="/control" element={<ControlPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<Text c="dimmed">Экран не найден</Text>} />
        </Routes>
        <SkuDrawer />
        <SkuSearch opened={searchOpen} setOpened={setSearchOpen} />
      </AppShell.Main>
    </AppShell>
  );
}
