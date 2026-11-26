import { Stack, Text, Title } from "@mantine/core";

import type { Screen } from "../screens";

export function PlaceholderPage({ screen }: { screen: Screen }) {
  return (
    <Stack gap="xs">
      <Title order={2}>{screen.title}</Title>
      <Text c="dimmed">{screen.description}</Text>
      <Text size="sm">Экран появится на этапе 5.</Text>
    </Stack>
  );
}
