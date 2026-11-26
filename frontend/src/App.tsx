import { AppShell, Group, NavLink, Title } from "@mantine/core";
import { Link, Route, Routes, useLocation } from "react-router-dom";

import { FreshnessIndicator } from "./components/FreshnessIndicator";
import { PlaceholderPage } from "./pages/PlaceholderPage";
import { SCREENS } from "./screens";

export function App() {
  const { pathname } = useLocation();
  return (
    <AppShell header={{ height: 56 }} navbar={{ width: 220, breakpoint: 0 }} padding="md">
      <AppShell.Header>
        <Group h="100%" px="md" justify="space-between">
          <Title order={4}>ECOM Control Tower</Title>
          <FreshnessIndicator />
        </Group>
      </AppShell.Header>
      <AppShell.Navbar p="xs">
        {SCREENS.map((s) => (
          <NavLink key={s.path} component={Link} to={s.path} label={s.title} active={pathname === s.path} />
        ))}
      </AppShell.Navbar>
      <AppShell.Main>
        <Routes>
          {SCREENS.map((s) => (
            <Route key={s.path} path={s.path} element={<PlaceholderPage screen={s} />} />
          ))}
        </Routes>
      </AppShell.Main>
    </AppShell>
  );
}
