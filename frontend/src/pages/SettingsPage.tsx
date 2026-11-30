import {
  ActionIcon,
  Alert,
  Badge,
  Button,
  Checkbox,
  FileButton,
  Group,
  NumberInput,
  PasswordInput,
  Select,
  Stack,
  Switch,
  Table,
  Tabs,
  Text,
  TextInput,
  Textarea,
  Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useEffect, useState } from "react";

import { ApiError, api, download } from "../api/client";
import { useInvalidateAll, usePlanVersions, useRefRows, useRefs, useSettings, useUsers } from "../api/queries";
import type { Row, SettingItem } from "../api/types";
import { fmtDateTime } from "../lib/format";
import { useAuth } from "../state/auth";

function notifyError(title: string, e: unknown) {
  notifications.show({ color: "red", title, message: e instanceof ApiError ? e.message : String(e), autoClose: 10000 });
}

function recalcMessage(r: { recalc_snapshot_id: number | null; message: string | null }) {
  notifications.show({
    color: "teal",
    title: "Сохранено",
    message: r.message ?? (r.recalc_snapshot_id ? `Пересчёт запущен: снапшот ${r.recalc_snapshot_id}` : "Изменения записаны в журнал"),
  });
}

function ParamInput({ s, value, onChange, disabled }: { s: SettingItem; value: unknown; onChange: (v: unknown) => void; disabled: boolean }) {
  switch (s.kind) {
    case "bool":
      return <Switch checked={value === true} onChange={(e) => onChange(e.currentTarget.checked)} disabled={disabled} label={value ? "Да" : "Нет"} />;
    case "float":
    case "int":
      return <NumberInput size="xs" w={140} value={typeof value === "number" ? value : ""} onChange={(v) => onChange(v)} disabled={disabled} decimalSeparator="," allowDecimal={s.kind === "float"} />;
    case "dict":
      return (
        <Textarea
          size="xs"
          autosize
          minRows={2}
          maxRows={10}
          w={420}
          ff="monospace"
          disabled={disabled}
          defaultValue={JSON.stringify(value, null, 1)}
          onBlur={(e) => {
            try {
              onChange(JSON.parse(e.currentTarget.value));
            } catch {
              notifications.show({ color: "red", title: s.label, message: "Неверный JSON" });
            }
          }}
        />
      );
    default:
      return <TextInput size="xs" w={200} value={String(value ?? "")} onChange={(e) => onChange(e.currentTarget.value)} disabled={disabled} />;
  }
}

function ParamsTab() {
  const { data } = useSettings();
  const { can } = useAuth();
  const invalidate = useInvalidateAll();
  const [changes, setChanges] = useState<Record<string, unknown>>({});
  const [recalc, setRecalc] = useState(true);
  async function save() {
    try {
      const r = await api<{ recalc_snapshot_id: number | null; message: string | null }>("PUT", "/settings", { body: { values: changes, recalc } });
      setChanges({});
      recalcMessage(r);
      await invalidate();
    } catch (e) {
      notifyError("Не сохранено", e);
    }
  }
  return (
    <Stack gap="xs">
      <Table striped fz="sm" withTableBorder>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Параметр</Table.Th>
            <Table.Th>Значение</Table.Th>
            <Table.Th>Пояснение</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {(data ?? []).map((s) => (
            <Table.Tr key={s.key}>
              <Table.Td>
                <Text size="sm">{s.label}</Text>
                {!s.in_workbook && (
                  <Badge size="xs" variant="outline">
                    нет в книге
                  </Badge>
                )}
                {s.role === "admin" && (
                  <Badge size="xs" variant="outline" color="grape" ml={4}>
                    admin
                  </Badge>
                )}
              </Table.Td>
              <Table.Td>
                <ParamInput s={s} value={s.key in changes ? changes[s.key] : s.value} onChange={(v) => setChanges((c) => ({ ...c, [s.key]: v }))} disabled={!can(s.role === "admin" ? "admin" : "planner")} />
              </Table.Td>
              <Table.Td>
                <Text size="xs" c="dimmed">
                  {s.comment}
                </Text>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
      {can("planner") && (
        <Group>
          <Button onClick={save} disabled={Object.keys(changes).length === 0}>
            Сохранить{recalc ? " и пересчитать" : ""}
          </Button>
          <Checkbox label="Пересчитать снапшот на тех же данных" checked={recalc} onChange={(e) => setRecalc(e.currentTarget.checked)} />
        </Group>
      )}
    </Stack>
  );
}

function RefsTab() {
  const { data: refs } = useRefs();
  const [name, setName] = useState<string | null>("norm");
  const { data: rows } = useRefRows(name ?? undefined);
  const { can } = useAuth();
  const invalidate = useInvalidateAll();
  const [edit, setEdit] = useState<Row[]>([]);
  const [recalc, setRecalc] = useState(true);
  useEffect(() => setEdit(rows ?? []), [rows]);
  const info = refs?.find((r) => r.name === name);
  const cols = info ? Object.entries(info.columns) : [];
  const dirty = JSON.stringify(edit) !== JSON.stringify(rows ?? []);
  async function save() {
    try {
      const r = await api<{ recalc_snapshot_id: number | null; message: string | null }>("PUT", `/refs/${name}`, { body: { rows: edit, recalc } });
      recalcMessage(r);
      await invalidate();
    } catch (e) {
      notifyError("Справочник не сохранён", e);
    }
  }
  async function importFile(file: File | null) {
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    form.append("recalc", String(recalc));
    try {
      recalcMessage(await api("POST", "/refs/import", { form }));
      await invalidate();
    } catch (e) {
      notifyError("Импорт не выполнен", e);
    }
  }
  const set = (i: number, k: string, v: unknown) => setEdit((e) => e.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  return (
    <Stack gap="xs">
      <Group justify="space-between">
        <Select data={(refs ?? []).map((r) => ({ value: r.name, label: `${r.title} (${r.rows})` }))} value={name} onChange={setName} w={320} />
        <Group gap="xs">
          <Button size="xs" variant="default" onClick={() => download("/refs/export/xlsx")}>
            Экспорт всех в xlsx
          </Button>
          {can("planner") && (
            <FileButton onChange={importFile} accept=".xlsx">
              {(p) => (
                <Button {...p} size="xs" variant="default">
                  Импорт из xlsx
                </Button>
              )}
            </FileButton>
          )}
        </Group>
      </Group>
      <Table fz="xs" withTableBorder>
        <Table.Thead>
          <Table.Tr>
            {cols.map(([k, label]) => (
              <Table.Th key={k}>{label}</Table.Th>
            ))}
            <Table.Th />
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {edit.map((r, i) => (
            <Table.Tr key={i}>
              {cols.map(([k]) => (
                <Table.Td key={k}>
                  {k === "served" || k === "counted" ? (
                    <Switch size="xs" checked={r[k] === true} onChange={(e) => set(i, k, e.currentTarget.checked)} disabled={!can("planner")} />
                  ) : (
                    <TextInput size="xs" value={r[k] == null ? "" : String(r[k])} onChange={(e) => set(i, k, e.currentTarget.value)} disabled={!can("planner")} />
                  )}
                </Table.Td>
              ))}
              <Table.Td>
                {can("planner") && (
                  <ActionIcon size="sm" variant="subtle" color="red" aria-label="Удалить строку" onClick={() => setEdit((e) => e.filter((_, j) => j !== i))}>
                    ×
                  </ActionIcon>
                )}
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
      {can("planner") && (
        <Group>
          <Button size="xs" variant="default" onClick={() => setEdit((e) => [...e, Object.fromEntries(cols.map(([k]) => [k, k === "served" || k === "counted" ? true : ""]))])}>
            Добавить строку
          </Button>
          <Button size="xs" onClick={save} disabled={!dirty}>
            Сохранить{recalc ? " и пересчитать" : ""}
          </Button>
          <Checkbox size="xs" label="Пересчитать" checked={recalc} onChange={(e) => setRecalc(e.currentTarget.checked)} />
        </Group>
      )}
    </Stack>
  );
}

function PlanTab() {
  const { data } = usePlanVersions();
  const { can } = useAuth();
  const invalidate = useInvalidateAll();
  const [name, setName] = useState("");
  const [activate, setActivate] = useState(false);
  async function upload(file: File | null) {
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    if (name) form.append("name", name);
    form.append("activate", String(activate));
    try {
      const r = await api<{ id: number; rows: number; months: string[]; skipped_rows: number }>("POST", "/plan/upload", { form });
      notifications.show({ color: "teal", title: `Версия плана ${r.id}`, message: `Строк ${r.rows}, месяцы ${r.months.join(", ")}${r.skipped_rows ? `; пропущено ${r.skipped_rows}` : ""}` });
      await invalidate();
    } catch (e) {
      notifyError("План не загружен", e);
    }
  }
  async function act(id: number) {
    try {
      recalcMessage(await api("POST", `/plan/${id}/activate`, { params: { recalc: true } }));
      await invalidate();
    } catch (e) {
      notifyError("Не активировано", e);
    }
  }
  return (
    <Stack gap="xs">
      {can("planner") && (
        <Group align="end">
          <TextInput size="xs" label="Название версии" value={name} onChange={(e) => setName(e.currentTarget.value)} w={260} />
          <Checkbox size="xs" label="Сразу сделать активной" checked={activate} onChange={(e) => setActivate(e.currentTarget.checked)} />
          <FileButton onChange={upload} accept=".xlsx">
            {(p) => (
              <Button {...p} size="xs">
                Загрузить план (xlsx)
              </Button>
            )}
          </FileButton>
        </Group>
      )}
      <Text size="xs" c="dimmed">
        Формат — как лист «Спрос»: Маркетплейс, Артикул, Наименование, месяцы ГГГГ-ММ. Расчёт берёт месяц из параметра «Месяц плана».
      </Text>
      <Table fz="sm" withTableBorder striped>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>№</Table.Th>
            <Table.Th>Название</Table.Th>
            <Table.Th>Месяцы</Table.Th>
            <Table.Th>Загрузил</Table.Th>
            <Table.Th>Когда</Table.Th>
            <Table.Th />
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {(data ?? []).map((v) => (
            <Table.Tr key={v.id}>
              <Table.Td>{v.id}</Table.Td>
              <Table.Td>
                {v.name} {v.is_active && <Badge color="teal">активная</Badge>}
              </Table.Td>
              <Table.Td>{v.months.join(", ")}</Table.Td>
              <Table.Td>{v.uploaded_by}</Table.Td>
              <Table.Td>{fmtDateTime(v.uploaded_at)}</Table.Td>
              <Table.Td>
                {can("planner") && !v.is_active && (
                  <Button size="compact-xs" variant="light" onClick={() => act(v.id)}>
                    Сделать активной и пересчитать
                  </Button>
                )}
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Stack>
  );
}

function UsersTab() {
  const { can, me } = useAuth();
  const { data } = useUsers(can("admin"));
  const invalidate = useInvalidateAll();
  const [form, setForm] = useState({ login: "", name: "", role: "viewer", password: "" });
  if (!can("admin")) return <Alert color="gray">Пользователями управляет администратор.</Alert>;
  async function create() {
    try {
      await api("POST", "/users", { body: form });
      setForm({ login: "", name: "", role: "viewer", password: "" });
      await invalidate();
    } catch (e) {
      notifyError("Пользователь не создан", e);
    }
  }
  async function patch(id: number, body: Record<string, unknown>) {
    try {
      await api("PATCH", `/users/${id}`, { body });
      await invalidate();
    } catch (e) {
      notifyError("Не изменено", e);
    }
  }
  return (
    <Stack gap="xs">
      <Table fz="sm" withTableBorder striped>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Логин</Table.Th>
            <Table.Th>Имя</Table.Th>
            <Table.Th>Роль</Table.Th>
            <Table.Th>Активен</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {(data ?? []).map((u) => (
            <Table.Tr key={u.id}>
              <Table.Td>{u.login}</Table.Td>
              <Table.Td>{u.name}</Table.Td>
              <Table.Td>
                <Select size="xs" w={120} data={["viewer", "planner", "admin"]} value={u.role} onChange={(v) => v && patch(u.id, { role: v })} disabled={u.id === me.id} />
              </Table.Td>
              <Table.Td>
                <Switch checked={u.active} onChange={(e) => patch(u.id, { active: e.currentTarget.checked })} disabled={u.id === me.id} />
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
      <Title order={6}>Новый пользователь</Title>
      <Group align="end">
        <TextInput size="xs" label="Логин" value={form.login} onChange={(e) => setForm({ ...form, login: e.currentTarget.value })} />
        <TextInput size="xs" label="Имя" value={form.name} onChange={(e) => setForm({ ...form, name: e.currentTarget.value })} />
        <Select size="xs" label="Роль" w={120} data={["viewer", "planner", "admin"]} value={form.role} onChange={(v) => setForm({ ...form, role: v ?? "viewer" })} />
        <PasswordInput size="xs" label="Пароль (от 10 символов)" value={form.password} onChange={(e) => setForm({ ...form, password: e.currentTarget.value })} />
        <Button size="xs" onClick={create} disabled={!form.login || form.password.length < 10}>
          Создать
        </Button>
      </Group>
    </Stack>
  );
}

export function SettingsPage() {
  return (
    <Stack gap="xs">
      <Title order={4}>Настройки</Title>
      <Tabs defaultValue="params" keepMounted={false}>
        <Tabs.List>
          <Tabs.Tab value="params">Параметры</Tabs.Tab>
          <Tabs.Tab value="refs">Справочники</Tabs.Tab>
          <Tabs.Tab value="plan">План продаж</Tabs.Tab>
          <Tabs.Tab value="users">Пользователи</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="params" pt="sm">
          <ParamsTab />
        </Tabs.Panel>
        <Tabs.Panel value="refs" pt="sm">
          <RefsTab />
        </Tabs.Panel>
        <Tabs.Panel value="plan" pt="sm">
          <PlanTab />
        </Tabs.Panel>
        <Tabs.Panel value="users" pt="sm">
          <UsersTab />
        </Tabs.Panel>
      </Tabs>
    </Stack>
  );
}
