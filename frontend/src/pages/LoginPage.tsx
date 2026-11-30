import { Alert, Button, Center, Paper, PasswordInput, Stack, Text, TextInput, Title } from "@mantine/core";
import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { ApiError, post } from "../api/client";
import type { Me } from "../api/types";

export function LoginPage() {
  const qc = useQueryClient();
  const [login, setLogin] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const me = await post<Me>("/auth/login", { login, password });
      qc.setQueryData(["me"], me);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Сервер недоступен");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Center h="100vh" bg="gray.0">
      <Paper withBorder shadow="sm" p="xl" w={360} component="form" onSubmit={submit}>
        <Stack>
          <div>
            <Title order={3}>ECOM Control Tower</Title>
            <Text size="sm" c="dimmed">
              Мониторинг запасов ECOM
            </Text>
          </div>
          <TextInput label="Логин" value={login} onChange={(e) => setLogin(e.currentTarget.value)} autoFocus required />
          <PasswordInput label="Пароль" value={password} onChange={(e) => setPassword(e.currentTarget.value)} required />
          {error && <Alert color="red">{error}</Alert>}
          <Button type="submit" loading={busy}>
            Войти
          </Button>
        </Stack>
      </Paper>
    </Center>
  );
}
