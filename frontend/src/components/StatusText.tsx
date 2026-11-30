import { Group, Text } from "@mantine/core";

/** Статус: цветная точка + полный текст (цвет никогда не единственный носитель смысла, текст не обрезается). */
export function StatusText({ value, color }: { value: string; color?: string }) {
  return (
    <Group gap={6} wrap="nowrap" component="span" style={{ display: "inline-flex" }}>
      <span style={{ width: 8, height: 8, borderRadius: 4, flex: "0 0 8px", background: `var(--mantine-color-${(color ?? "gray").replace(".", "-")}${color?.includes(".") ? "" : "-6"})` }} />
      <Text span size="sm" style={{ whiteSpace: "nowrap" }}>
        {value}
      </Text>
    </Group>
  );
}
