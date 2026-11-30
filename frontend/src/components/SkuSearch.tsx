import { Kbd, Modal, Stack, Text, TextInput, UnstyledButton } from "@mantine/core";
import { useHotkeys } from "@mantine/hooks";
import { useState } from "react";

import { useSkuSearch } from "../api/queries";
import { useUrlState } from "../state/filters";

/** Поиск SKU по артикулу или названию (Ctrl+K) — открывает карточку. */
export function SkuSearch({ opened, setOpened }: { opened: boolean; setOpened: (v: boolean) => void }) {
  const [q, setQ] = useState("");
  const { snapshot, setParam } = useUrlState();
  const { data } = useSkuSearch(q, snapshot);
  useHotkeys([["mod+K", () => setOpened(true)]]);
  const open = (article: string) => {
    setParam("sku", article);
    setOpened(false);
    setQ("");
  };
  return (
    <Modal opened={opened} onClose={() => setOpened(false)} title="Поиск SKU" size="lg">
      <TextInput
        autoFocus
        placeholder="Артикул или часть названия"
        value={q}
        onChange={(e) => setQ(e.currentTarget.value)}
        onKeyDown={(e) => e.key === "Enter" && data?.[0] && open(String(data[0].article))}
        rightSection={<Kbd size="xs">Enter</Kbd>}
      />
      <Stack gap={2} mt="sm">
        {(data ?? []).map((r) => (
          <UnstyledButton key={String(r.article)} onClick={() => open(String(r.article))} p={6} style={{ borderRadius: 4 }}>
            <Text size="sm" fw={600}>
              {String(r.article)}
            </Text>
            <Text size="xs" c="dimmed" lineClamp={1}>
              {String(r.name ?? "Нет в справочнике")} · {String(r.status_1c ?? "")}
            </Text>
          </UnstyledButton>
        ))}
        {q.trim().length >= 2 && data?.length === 0 && (
          <Text size="sm" c="dimmed">
            Ничего не найдено
          </Text>
        )}
      </Stack>
    </Modal>
  );
}
