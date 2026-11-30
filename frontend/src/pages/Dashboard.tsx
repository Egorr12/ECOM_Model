import { Alert, Anchor, Badge, Card, Group, SimpleGrid, Stack, Table, Text, Title, UnstyledButton } from "@mantine/core";
import { Link, useNavigate } from "react-router-dom";

import { useDashboard, useDosThresholds } from "../api/queries";
import { DosTrend } from "../components/DosTrend";
import { StatusText } from "../components/StatusText";
import { CS_STATUS_COLOR, LIGHT_COLOR, SIGNAL_COLOR, STATUS_COLOR, dosColor, fmtDos, fmtInt, fmtNum } from "../lib/format";
import { useUrlState } from "../state/filters";

const STATUSES = ["1. Нет в наличии", "2. Риск", "3. Ниже цели", "4. Норма", "5. Оверсток", "0. Мало спроса", "0. Нет спроса"];

/** Пульт: сверху короткие саммари, любая цифра ведёт к строкам, из которых сложена. */
export function Dashboard() {
  const { snapshot, searchParams } = useUrlState();
  const { data, error } = useDashboard(snapshot);
  const t = useDosThresholds();
  const navigate = useNavigate();
  const go = (path: string, params: Record<string, string>) => {
    const sp = new URLSearchParams();
    if (searchParams.get("snapshot")) sp.set("snapshot", searchParams.get("snapshot")!);
    Object.entries(params).forEach(([k, v]) => sp.append(k, v));
    navigate(`${path}?${sp.toString()}`);
  };
  if (error) return <Alert color="red">{error.message}</Alert>;
  if (!data) return <Text c="dimmed">Загрузка…</Text>;
  const pairs = [...new Set(data.status_matrix.map((m) => m.pair))];
  const cell = (pair: string, st: string) => data.status_matrix.find((m) => m.pair === pair && m.status === st);
  const fbsPlatforms = [...new Set(data.fbs.map((f) => f.platform))];
  const signals = [...new Set(data.fbs.map((f) => f.signal))].sort();
  const indicators = [...new Set(data.network.map((n) => n.indicator))];
  const netPlatforms = [...new Set(data.network.map((n) => n.platform))];

  return (
    <Stack gap="md">
      {data.quality.light !== "green" && (
        <Alert color={LIGHT_COLOR[data.quality.light]} title="Есть замечания к данным">
          Ошибок: {data.quality.errors}, предупреждений: {data.quality.warnings}
          {data.quality.blocked.length > 0 && <> · заблокировано: {data.quality.blocked.join(", ")}</>}.{" "}
          <Anchor component={Link} to={`/control${snapshot ? `?snapshot=${snapshot}` : ""}`}>
            Открыть «Контроль»
          </Anchor>
        </Alert>
      )}
      <SimpleGrid cols={{ base: 2, lg: 4 }}>
        {data.cards.map((c) => {
          const dosC = dosColor(c.dos_now, t);
          return (
            <Card key={`${c.platform}${c.channel}`} withBorder padding="sm">
              <UnstyledButton onClick={() => go("/details", { platform: c.platform, channel: c.channel })} w="100%">
                <Group justify="space-between">
                  <Title order={5}>
                    {c.platform} · {c.channel}
                  </Title>
                  <Text size="xs" c="dimmed">
                    {fmtInt(c.skus)} SKU
                  </Text>
                </Group>
                <SimpleGrid cols={2} spacing={4} mt="xs">
                  <Text size="xs" c="dimmed">Доступно</Text>
                  <Text size="sm" ta="right" fw={600}>{fmtInt(c.available)}</Text>
                  <Text size="xs" c="dimmed">С поступлениями</Text>
                  <Text size="sm" ta="right">{fmtInt(c.stock_with_inbound)}</Text>
                  <Text size="xs" c="dimmed">Спрос в день</Text>
                  <Text size="sm" ta="right">{fmtNum(c.demand_day)}</Text>
                  <Text size="xs" c="dimmed">DOS тек / с пост.</Text>
                  <Text size="sm" ta="right">
                    <Text span c={dosColor(c.dos_now, t)} fw={dosC ? 700 : 600}>{fmtDos(c.dos_now)}</Text> / {fmtDos(c.dos_inbound)}
                  </Text>
                  <Text size="xs" c="dimmed">Цель (взвешенная)</Text>
                  <Text size="sm" ta="right">{fmtDos(c.dos_target)}</Text>
                  <Text size="xs" c="dimmed">Потребность</Text>
                  <Text size="sm" ta="right" fw={600}>{fmtInt(c.need_rounded)}</Text>
                  <Text size="xs" c="dimmed">Можно с ЦС</Text>
                  <Text size="sm" ta="right">{fmtInt(c.can_from_cs)}</Text>
                </SimpleGrid>
              </UnstyledButton>
            </Card>
          );
        })}
      </SimpleGrid>

      <SimpleGrid cols={{ base: 1, xl: 2 }}>
        <Card withBorder padding="sm">
          <Title order={6} mb="xs">
            Канал × статус: позиций SKU × локация (уникальных SKU)
          </Title>
          <Table.ScrollContainer minWidth={760}>
          <Table fz="xs" withTableBorder>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Канал</Table.Th>
                {STATUSES.map((s) => (
                  <Table.Th key={s} ta="right">
                    <StatusText value={s.slice(3)} color={STATUS_COLOR[s]} />
                  </Table.Th>
                ))}
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {pairs.map((p) => {
                const [platform, channel] = p.split(" · ");
                return (
                  <Table.Tr key={p}>
                    <Table.Td fw={600}>{p}</Table.Td>
                    {STATUSES.map((s) => {
                      const v = cell(p, s);
                      return (
                        <Table.Td key={s} ta="right">
                          {v ? (
                            <Anchor size="xs" onClick={() => go("/details", { platform, channel, status: s })}>
                              {fmtInt(v.rows)} ({fmtInt(v.skus)})
                            </Anchor>
                          ) : (
                            "—"
                          )}
                        </Table.Td>
                      );
                    })}
                  </Table.Tr>
                );
              })}
            </Table.Tbody>
          </Table>
          </Table.ScrollContainer>
        </Card>
        <Card withBorder padding="sm">
          <Title order={6} mb="xs">
            Тренд DOS по каналам за 30 дней
          </Title>
          <DosTrend rows={data.dos_trend} />
        </Card>
      </SimpleGrid>

      <SimpleGrid cols={{ base: 1, xl: 3 }}>
        <Card withBorder padding="sm">
          <Title order={6} mb="xs">
            FBS: сигналы по площадкам
          </Title>
          <Table fz="xs" withTableBorder>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Сигнал</Table.Th>
                {fbsPlatforms.map((p) => (
                  <Table.Th key={p} ta="right">{p}</Table.Th>
                ))}
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {signals.map((s) => (
                <Table.Tr key={s}>
                  <Table.Td>
                    <StatusText value={s.slice(3)} color={SIGNAL_COLOR[s]} />
                  </Table.Td>
                  {fbsPlatforms.map((p) => {
                    const v = data.fbs.find((f) => f.platform === p && f.signal === s);
                    return (
                      <Table.Td key={p} ta="right">
                        {v ? (
                          <Anchor size="xs" onClick={() => go("/fbs", { platform: p, signal: s })}>
                            {fmtInt(v.rows)}
                            {v.needs_cover ? ` (подстр. ${fmtInt(v.needs_cover)})` : ""}
                          </Anchor>
                        ) : "—"}
                      </Table.Td>
                    );
                  })}
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Card>
        <Card withBorder padding="sm">
          <Title order={6} mb="xs">
            Центральный склад
          </Title>
          <SimpleGrid cols={2} spacing={4}>
            <Text size="xs" c="dimmed">Свободно</Text>
            <Text size="sm" ta="right" fw={600}>{fmtInt(data.cs.cs_free)}</Text>
            <Text size="xs" c="dimmed">Потребность сети</Text>
            <Text size="sm" ta="right">{fmtInt(data.cs.need_total)}</Text>
            <Text size="xs" c="dimmed">Дефицит</Text>
            <Text size="sm" ta="right" c={Number(data.cs.cs_deficit) > 0 ? "red" : undefined} fw={600}>{fmtInt(data.cs.cs_deficit)}</Text>
            <Text size="xs" c="dimmed">SKU в дефиците</Text>
            <Anchor size="sm" ta="right" onClick={() => go("/cs", { cs_status: "2. ЦС не хватает" })}>{fmtInt(data.cs.skus_deficit)}</Anchor>
            <Text size="xs" c="dimmed">SKU без ЦС при потребности</Text>
            <Anchor size="sm" ta="right" onClick={() => go("/cs", { cs_status: "1. Нет на ЦС" })}>{fmtInt(data.cs.skus_no_cs)}</Anchor>
          </SimpleGrid>
          <Group gap={4} mt="xs">
            {Object.entries(data.cs.by_status).map(([s, n]) => (
              <Badge key={s} size="xs" variant="light" color={CS_STATUS_COLOR[s]} styles={{ label: { textTransform: "none" } }}>
                {s}: {fmtInt(n)}
              </Badge>
            ))}
          </Group>
        </Card>
        <Card withBorder padding="sm">
          <Title order={6} mb="xs">
            Сеть: сток площадка × показатель, шт
          </Title>
          <Table.ScrollContainer minWidth={520}>
          <Table fz="xs" withTableBorder>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Площадка</Table.Th>
                {indicators.map((i) => (
                  <Table.Th key={i} ta="right">{i}</Table.Th>
                ))}
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {netPlatforms.map((p) => (
                <Table.Tr key={p}>
                  <Table.Td fw={600}>{p}</Table.Td>
                  {indicators.map((i) => {
                    const v = data.network.find((n) => n.platform === p && n.indicator === i);
                    return (
                      <Table.Td key={i} ta="right">
                        {v ? <Anchor size="xs" onClick={() => go("/stock", { platform: p, indicator: i })}>{fmtInt(v.qty)}</Anchor> : "—"}
                      </Table.Td>
                    );
                  })}
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
          </Table.ScrollContainer>
        </Card>
      </SimpleGrid>
    </Stack>
  );
}
