import { Table, Text } from "@mantine/core";

import type { Row } from "../api/types";
import { useDosThresholds } from "../api/queries";
import { cellValue, type Col } from "./DataTable";

/** Небольшая таблица без серверной логики (разделы карточки SKU, «Контроль», решения). */
export function SimpleTable({ rows, columns, empty = "Нет данных", onRowClick }: { rows: Row[]; columns: Col[]; empty?: string; onRowClick?: (r: Row) => void }) {
  const t = useDosThresholds();
  if (rows.length === 0)
    return (
      <Text size="sm" c="dimmed">
        {empty}
      </Text>
    );
  const num = (c: Col) => c.kind === "int" || c.kind === "num" || c.kind === "dos";
  return (
    <Table.ScrollContainer minWidth={400}>
      <Table striped highlightOnHover fz="xs" withTableBorder>
        <Table.Thead>
          <Table.Tr>
            {columns.map((c) => (
              <Table.Th key={c.key} ta={num(c) ? "right" : "left"}>
                {c.title}
              </Table.Th>
            ))}
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {rows.map((r, i) => (
            <Table.Tr key={i} onClick={onRowClick ? () => onRowClick(r) : undefined} style={onRowClick ? { cursor: "pointer" } : undefined}>
              {columns.map((c) => (
                <Table.Td key={c.key} ta={num(c) ? "right" : "left"}>
                  {cellValue(c, r, t, i)}
                </Table.Td>
              ))}
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );
}
